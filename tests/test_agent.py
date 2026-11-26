import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

from ai import analyzer
from storage import db
from hh.apply import Applicant
from hh import captcha
from forms import runner
from scripts.macos_service import build_plist


class LogicTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Tests must not depend on a real candidate profile or resume.
        for target, value in [('ai.profile.MY_RESUME_SUMMARY', 'Тестовый кандидат. Опыт CRM.'), ('ai.profile.RESUME_FILE', '')]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    def draft(self, proposal='Предлагаю начать с аудита CRM и сегментации базы.'):
        return {'fact_ids':['CASE1'], 'proposal':proposal, 'code_word':'', 'code_word_source':'', 'missing_answers':[]}

    async def test_letter_uses_full_vacancy_and_resume(self):
        ask=AsyncMock(side_effect=[json.dumps(self.draft()),json.dumps({'supported':True,'answers_complete':True,'issues':[]})])
        with patch.object(analyzer,'_ask_ollama',ask),patch('ai.letters.fact_catalog',return_value={'CASE1':'Вёл CRM и триггерные цепочки.'}):
            result=await analyzer.generate_cover_letter('CRM','Начало '+'x'*5000+' В конце: напишите план')
        self.assertIn('Вёл CRM',ask.call_args_list[0].args[0])
        self.assertIn('В конце: напишите план',ask.call_args_list[0].args[0])
        self.assertIn('Вёл CRM и триггерные цепочки.',result)
        self.assertEqual(ask.await_count,2)

    async def test_audit_blocks_invented_experience(self):
        draft=json.dumps(self.draft('Предлагаю применить мой международный опыт к вашим задачам.'))
        audit=json.dumps({'supported':False,'answers_complete':True,'issues':['Опыт не подтверждён']})
        with patch.object(analyzer,'_ask_ollama',AsyncMock(side_effect=[draft,audit,draft,audit])),patch('ai.letters.fact_catalog',return_value={'CASE1':'Вёл CRM и триггерные цепочки.'}):
            with self.assertRaises(ValueError):
                await analyzer.generate_cover_letter('CRM','Нужен маркетолог')

    def test_literal_word_only_when_requested(self):
        from ai.letters import render_draft
        draft={**self.draft(),'code_word':'ДОСЛОВНО','code_word_source':'Напишите слово «ДОСЛОВНО»'}
        facts={'CASE1':'Вёл CRM и триггерные цепочки.'}
        with self.assertRaises(ValueError):
            render_draft(draft,facts,'CRM','Ищем CRM маркетолога')
        text=render_draft(draft,facts,'CRM','Напишите слово «ДОСЛОВНО»')
        self.assertTrue(text.startswith('ДОСЛОВНО\n'))

    def test_fake_evidence_blocks_letter(self):
        from ai.letters import render_draft
        draft={**self.draft(),'fact_ids':['INVENTED']}
        with self.assertRaises(ValueError):
            render_draft(draft,{'CASE1':'Реальный опыт'},'CRM','CRM')

    def test_fact_text_is_never_rewritten(self):
        from ai.letters import render_draft
        fact='Результаты: CPL −38%; доля повторных продаж с 22% до 48%.'
        text=render_draft(self.draft(),{'CASE1':fact},'CRM','Вакансия')
        self.assertIn(fact,text)
        with self.assertRaises(ValueError):
            render_draft(self.draft('Я работал в международном SaaS и знаю регулирование.'),{'CASE1':fact},'CRM','Вакансия')

    async def test_ollama_failure_never_returns_template(self):
        with patch.object(analyzer,'_ask_ollama',side_effect=ConnectionError):
            with self.assertRaises(ConnectionError):
                await analyzer.generate_cover_letter('CRM','Нужен опыт CRM')

    async def test_empty_generation_fails_closed(self):
        with patch.object(analyzer,'_ask_ollama',AsyncMock(return_value='')):
            with self.assertRaises(ValueError):
                await analyzer.generate_cover_letter('CRM','Нужен опыт CRM')

    async def test_pause_persists_and_notifies_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(captcha, 'PAUSE_FILE', Path(tmp) / 'pause.json'), patch('agent.notify.notify', new_callable=AsyncMock) as notify:
            page = AsyncMock()
            page.url = 'https://hh.ru/captcha'
            for _ in range(2):
                with self.assertRaises(captcha.HHNeedsAttention):
                    await captcha.pause_hh(page, 'капча')
            self.assertEqual(notify.await_count, 1)
            self.assertEqual(json.loads(captcha.PAUSE_FILE.read_text())['url'], page.url)

    def test_migration_preserves_history_and_counts_only_attempts(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, 'DB_PATH', str(Path(tmp) / 'db')):
            import sqlite3
            with sqlite3.connect(db.DB_PATH) as conn:
                conn.execute('CREATE TABLE applied_jobs (id TEXT PRIMARY KEY, title TEXT, url TEXT, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)')
                conn.execute("INSERT INTO applied_jobs(id) VALUES ('old')")
            conn.close()
            db.init_db()
            db.init_db()
            self.assertTrue(db.is_job_applied('old'))
            db.add_applied_job('reject', '', '', 'rejected')
            db.add_applied_job('new', '', '', 'submitting', 'letter')
            db.add_applied_job('new', '', '', 'applied')
            self.assertEqual(db.daily_applied_count(), 1)
            with db._connect() as conn:
                self.assertEqual(conn.execute("SELECT letter FROM applied_jobs WHERE id='new'").fetchone()[0], 'letter')

    def test_service_is_headless_and_bounded(self):
        data = build_plist('/python', '/ollama', 20)
        self.assertEqual(data['StartInterval'], 1200)
        self.assertEqual(data['EnvironmentVariables']['HEADLESS'], 'true')
        self.assertNotIn('KeepAlive', data)


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, 'DB_PATH', str(Path(self.temp.name) / 'db'))
        self.db_patch.start()
        self.shot_patch = patch.object(runner, 'FORMS_SHOTS_DIR', self.temp.name)
        self.shot_patch.start()
        db.init_db()
        self.pw = await async_playwright().start()
        self.addAsyncCleanup(self.pw.stop)
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.shot_patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.browser = await self.pw.chromium.launch(headless=True)
        self.page = await self.browser.new_page()
        self.addAsyncCleanup(self.browser.close)

    async def fixture(self, html):
        # Every request is fulfilled locally: no accounts, no real submissions.
        await self.page.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html; charset=utf-8'))
        form_id = db.add_form('https://fixture.test/form', 'test', '', '', 'CRM', 'Test', '', '')
        return db.get_form(form_id)

    async def test_missing_button_is_not_success(self):
        await self.page.set_content('<p>Загрузка…</p>')
        self.assertFalse(await Applicant()._already_applied(self.page))

    async def test_captcha_detected_without_console(self):
        await self.page.set_content('<input name="captcha">')
        self.assertTrue(await captcha.has_captcha(self.page))

    async def test_form_submitted_only_on_confirmation(self):
        form = await self.fixture('''<form><label for="n">Имя</label><input id="n" required>
        <button type="button" onclick="document.body.innerHTML='<p>Ваш ответ записан</p>'">Отправить</button></form>''')
        with patch.object(runner, 'answer_fields', AsyncMock(return_value={'f0': 'Денис'})):
            res = await runner.run_form(self.page, form, auto_submit=True)
        self.assertEqual(res['status'], 'submitted')
        self.assertEqual(res['answers'][0]['value'], 'Денис')
        # Intent was committed before browser click.
        self.assertEqual(db.get_form(form['id'])['status'], 'submitting')

    async def test_missing_required_does_not_click_submit(self):
        form = await self.fixture('''<form><label for="n">Неизвестный факт</label><input id="n" required>
        <button type="button" onclick="window.sent=true">Отправить</button></form>''')
        with patch.object(runner, 'answer_fields', AsyncMock(return_value={'f0': None})):
            res = await runner.run_form(self.page, form, auto_submit=True)
        self.assertEqual(res['status'], 'needs_input')
        self.assertFalse(await self.page.evaluate('!!window.sent'))

    async def test_inline_questions_and_letter(self):
        html = """<button data-qa="vacancy-response-link-top" onclick="document.querySelector('#dialog').hidden=false;this.remove()">Откликнуться</button>
        <div id="dialog" role="dialog" hidden><form>
        <label for="letter">Сопроводительное письмо</label><textarea id="letter" data-qa="letter" required></textarea>
        <label for="answer">Ваш подход</label><input id="answer" required>
        <button type="button" data-qa="vacancy-response-submit-popup" onclick="window.sentLetter=document.querySelector('#letter').value;window.sentAnswer=document.querySelector('#answer').value;document.body.innerHTML='<p>Отклик отправлен</p>'">Отправить отклик</button>
        </form></div>"""
        await self.fixture(html)
        await self.page.goto('https://fixture.test/vacancy/123')
        with patch('hh.apply.generate_cover_letter', AsyncMock(return_value='Письмо для конкретной вакансии')), patch('ai.form_answers.answer_fields', AsyncMock(return_value={'f1': 'Начну с аудита'})):
            ok = await Applicant().apply(self.page, 'CRM', 'https://fixture.test/vacancy/123', '123', 'Описание', AsyncMock())
        self.assertTrue(ok)
        self.assertEqual(await self.page.evaluate('window.sentLetter'), 'Письмо для конкретной вакансии')
        self.assertEqual(await self.page.evaluate('window.sentAnswer'), 'Начну с аудита')
        self.assertEqual(db.daily_applied_count(), 1)

    async def test_inline_optional_letter_is_skipped(self):
        html = """<button data-qa="vacancy-response-link-top" onclick="document.querySelector('#dialog').hidden=false;this.remove()">Откликнуться</button>
        <div id="dialog" role="dialog" hidden><form>
        <label for="letter">Сопроводительное письмо</label><textarea id="letter" data-qa="letter"></textarea>
        <label for="answer">Ваш подход</label><input id="answer" required>
        <button type="button" data-qa="vacancy-response-submit-popup" onclick="window.sentLetter=document.querySelector('#letter').value;window.sentAnswer=document.querySelector('#answer').value;document.body.innerHTML='<p>Отклик отправлен</p>'">Отправить отклик</button>
        </form></div>"""
        await self.fixture(html)
        await self.page.goto('https://fixture.test/vacancy/123')
        with patch('hh.apply.generate_cover_letter', AsyncMock(return_value='Письмо для конкретной вакансии')), patch('ai.form_answers.answer_fields', AsyncMock(return_value={'f1': 'Начну с аудита'})):
            ok = await Applicant().apply(self.page, 'CRM', 'https://fixture.test/vacancy/123', '123', 'Описание', AsyncMock())
        self.assertTrue(ok)
        self.assertEqual(await self.page.evaluate('window.sentLetter'), '')
        self.assertEqual(db.get_letter_status('123'), 'not_requested')
        self.assertEqual(await self.page.evaluate('window.sentAnswer'), 'Начну с аудита')
        self.assertEqual(db.daily_applied_count(), 1)

    async def test_oneclick_response_attaches_letter(self):
        html = """<button data-qa="vacancy-response-link-top" onclick="this.remove();document.querySelector('#response').hidden=false">Откликнуться</button>
        <div id="response" hidden><p>Вы откликнулись</p><button data-qa="responded-success-attach-cover-letter-text" onclick="document.querySelector('#letterform').hidden=false">Приложить сопроводительное</button></div>
        <div id="letterform" hidden><textarea data-qa="vacancy-response-popup-form-letter-input"></textarea>
        <button data-qa="vacancy-response-letter-submit" onclick="window.saved=document.querySelector('textarea').value;window.sent=(window.sent||0)+1;document.body.innerHTML='<p>Сопроводительное письмо отправлено</p>'">Отправить</button></div>"""
        await self.fixture(html)
        await self.page.goto('https://fixture.test/vacancy/124')
        with patch('hh.apply.generate_cover_letter', AsyncMock(return_value='Проверенное письмо именно для этой вакансии')):
            ok = await Applicant().apply(self.page,'CRM','https://fixture.test/vacancy/124','124','Пришлите сопроводительное письмо',AsyncMock())
        self.assertTrue(ok)
        self.assertEqual(db.get_letter_status('124'), 'sent')
        self.assertEqual(await self.page.evaluate('window.saved'), 'Проверенное письмо именно для этой вакансии')
        self.assertEqual(await self.page.evaluate('window.sent'), 1)
        # Restart/retry must not click again.
        self.assertTrue(await Applicant().attach_letter(self.page, '124', 'другой текст', AsyncMock()))
        self.assertEqual(await self.page.evaluate('window.sent'), 1)

    async def test_oneclick_already_opens_letter_editor(self):
        html = """<button data-qa="vacancy-response-link-top" onclick="this.remove();document.querySelector('#dialog').hidden=false">Откликнуться</button>
        <div id="dialog" hidden><p>Вы откликнулись</p><textarea data-qa="vacancy-response-popup-form-letter-input"></textarea>
        <button data-qa="vacancy-response-letter-submit" onclick="window.sent=document.querySelector('textarea').value;document.body.innerHTML='<p>Сопроводительное письмо отправлено</p>'">Отправить</button></div>"""
        await self.fixture(html)
        await self.page.goto('https://fixture.test/vacancy/125')
        with patch('hh.apply.generate_cover_letter',AsyncMock(return_value='Проверенное письмо')):
            ok=await Applicant().apply(self.page,'CRM','https://fixture.test/vacancy/125','125','Пришлите сопроводительное письмо',AsyncMock())
        self.assertTrue(ok)
        self.assertEqual(await self.page.evaluate('window.sent'),'Проверенное письмо')
        self.assertEqual(db.get_letter_status('125'),'sent')

    async def test_success_overlay_reopens_vacancy_not_response(self):
        html="""<button data-qa="responded-success-attach-cover-letter-text" onclick="document.querySelector('#editor').hidden=false">Приложить</button>
        <div id="editor" hidden><textarea data-qa="vacancy-response-popup-form-letter-input"></textarea><button data-qa="vacancy-response-letter-submit" onclick="window.sent=1;document.body.innerHTML='<p>Сопроводительное письмо отправлено</p>'">Отправить</button></div>"""
        await self.fixture(html)
        await self.page.set_content('<div data-qa="modal-overlay">Резюме доставлено</div>')
        db.add_applied_job('126','CRM','https://hh.ru/vacancy/126','applied','Письмо')
        ok=await Applicant().attach_letter(self.page,'126','Письмо',AsyncMock())
        self.assertTrue(ok)
        self.assertEqual(self.page.url,'https://hh.ru/vacancy/126')
        self.assertEqual(await self.page.evaluate('window.sent'),1)

    async def test_unconfirmed_submit_never_retries(self):
        form = await self.fixture('''<form><label for="n">Имя</label><input id="n" required>
        <button type="button" onclick="window.clicks=(window.clicks||0)+1">Отправить</button></form>''')
        with patch.object(runner, 'answer_fields', AsyncMock(return_value={'f0': 'Денис'})):
            res = await runner.run_form(self.page, form, auto_submit=True)
        self.assertEqual(res['status'], 'uncertain')
        self.assertEqual(await self.page.evaluate('window.clicks'), 1)

if __name__ == '__main__':
    unittest.main()
