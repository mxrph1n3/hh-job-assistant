import asyncio
import re
from playwright.async_api import Page
from config import TARGET_RESUME_NAME
from ai.analyzer import generate_cover_letter
from storage.db import add_applied_job, set_letter_status, get_letter_status


def requests_letter(description):
    for sentence in re.split(r'[.!?\n]+', description):
        if not re.search(r'сопроводительн|cover letter', sentence, re.I):
            continue
        if re.search(r'не (?:нужно|нужен|нужна|требуется|обязательно)|необязател|не требуем|по желанию|optional|not required', sentence, re.I):
            continue
        if re.search(r'напиш|пиш|укаж|расскаж|ответ|прилож|добав|пришл|отправ|жд[её]м|просим|обязател|требуется|без .*не|в сопроводительном|write|include|required', sentence, re.I):
            return True
    return False


class Applicant:
    """Отклик и отдельное подтверждение доставки сопроводительного письма."""

    async def apply(
        self,
        page: Page,
        title: str,
        href: str,
        job_id: str,
        description: str,
        notify,
        prepared_letter=None,
    ) -> bool:
        from ai.form_answers import answer_fields
        from forms.extract import extract_form, fill_field, collect_errors, find_nav_button
        from storage.db import add_form, get_form, update_form, _connect
        from hh.captcha import guard_hh

        if get_letter_status(job_id) in ('sent', 'submitting', 'uncertain'):
            return False
        letter_requested = requests_letter(description)
        cover_letter = None

        async def ensure_letter():
            nonlocal cover_letter
            if cover_letter is None:
                if prepared_letter is None:
                    cover_letter = await generate_cover_letter(title, description)
                else:
                    from ai.letters import verify_saved_letter
                    cover_letter = verify_saved_letter(title, description, prepared_letter)
            return cover_letter

        async def finish_response():
            if letter_requested:
                return await self.attach_letter(page, job_id, await ensure_letter(), notify)
            set_letter_status(job_id, 'not_requested')
            return True

        if letter_requested:
            await ensure_letter()
        apply_btn = page.locator('[data-qa="vacancy-response-link-top"]').first
        if not await apply_btn.count():
            apply_btn = page.get_by_role("button", name=re.compile("^откликнуться$", re.I)).first
        if not await apply_btn.count():
            apply_btn = page.get_by_role("link", name=re.compile("^откликнуться$", re.I)).first
        if not await apply_btn.count():
            if await self._already_applied(page):
                add_applied_job(job_id, title, href, "applied", cover_letter)
                return await finish_response()
            return False

        # An interrupted click may have submitted. Never blindly repeat it.
        add_applied_job(job_id, title, href, "submitting", cover_letter)
        await apply_btn.click()
        await page.wait_for_timeout(2000)
        await guard_hh(page)
        if await self._already_applied(page):
            add_applied_job(job_id, title, href, "applied", cover_letter)
            return await finish_response()
        # Slow modal rendering must not be mistaken for a completed click.
        try:
            await page.locator('textarea:visible, [data-qa*="resume-select"]:visible, [role="dialog"]:visible').first.wait_for(state='visible', timeout=10000)
        except Exception:
            if await self._already_applied(page):
                add_applied_job(job_id, title, href, "applied", cover_letter)
                return await finish_response()
        # We positively saw the response form, so the opening click did not submit.
        if await page.locator('textarea:visible, [data-qa*="resume-select"]:visible, [role="dialog"]:visible').count():
            with _connect() as conn:
                conn.execute("DELETE FROM applied_jobs WHERE id=? AND status='submitting'", (job_id,))
        else:
            add_applied_job(job_id, title, href, "uncertain", cover_letter)
            await notify(f"Неясен результат открытия отклика: {title}. Отклик поставлен на автоматическую перепроверку.")
            return False

        await self._select_resume(page)
        form_id = add_form(href.split('?')[0], "hh_response", "", "", title, "", href, description)
        if form_id is None:
            with _connect() as conn:
                form_id = conn.execute("SELECT id FROM forms WHERE url=?", (href.split('?')[0],)).fetchone()[0]
        form = get_form(form_id)
        saved = {a['key']: a for a in form['answers']}
        answers = []
        previous = None
        letter_filled = False
        for step in range(10):
            await guard_hh(page)
            if await self._already_applied(page):
                add_applied_job(job_id, title, href, "applied", cover_letter)
                update_form(form_id, status="submitted", answers=answers)
                return await finish_response()
            letter_available = await self._has_letter_ui(page)
            if letter_available and letter_requested:
                letter_filled = await self._fill_letter(page, cover_letter)
            info = await extract_form(page)
            fields = []
            for field in info['fields']:
                node = page.locator(f'[data-hhf="{field["id"]}"]')
                qa = await node.get_attribute('data-qa') if await node.count() else ''
                if 'letter' in (qa or '') or re.search('сопроводительн|cover letter', field['label'], re.I):
                    if field['required'] or letter_requested:
                        letter_requested = True
                        if not await fill_field(page, field, await ensure_letter()):
                            letter_filled = True
                    continue
                fields.append(field)
            signature = [(f['type'], f['label']) for f in fields]
            if signature == previous:
                update_form(form_id, status="needs_input", answers=answers, note="Форма не перешла дальше")
                return False
            previous = signature
            generated = await answer_fields(fields, info, {**form, 'vacancy_description': description}) if fields else {}
            missing = []
            for field in fields:
                key = f"{step}|{field['type']}|{field['label']}"
                value = saved[key]['value'] if key in saved else generated.get(field['id'])
                error = await fill_field(page, field, value)
                answers.append({**field, 'key': key, 'page': step, 'value': value, 'error': error})
                if field['required'] and (value in (None, '', []) or error):
                    missing.append(field['label'])
            update_form(form_id, answers=answers)
            if missing:
                update_form(form_id, status="needs_input", note="Нужны ответы: " + '; '.join(missing))
                from agent.form_dialog import ask_missing
                await ask_missing(get_form(form_id))
                return False
            if await collect_errors(page):
                update_form(form_id, status="needs_input", note="Ошибки проверки полей")
                return False
            kind, button = await find_nav_button(page)
            if kind == "next":
                await button.click()
                await page.wait_for_timeout(1500)
                continue
            # Do not silently fall back to a response without the generated letter.
            if letter_requested and not letter_filled:
                update_form(form_id, status="manual", note="Не найдено поле сопроводительного письма")
                await notify(f"Анкета HH #{form_id}: поле письма не найдено, отправка отложена")
                return False
            add_applied_job(job_id, title, href, "submitting", cover_letter)
            update_form(form_id, status="submitting")
            set_letter_status(job_id, 'submitting' if letter_requested else 'not_requested')
            await self._click_submit(page)
            for _ in range(10):
                await page.wait_for_timeout(500)
                await guard_hh(page)
                if await self._already_applied(page):
                    add_applied_job(job_id, title, href, "applied", cover_letter)
                    update_form(form_id, status="submitted")
                    set_letter_status(job_id, 'sent' if letter_requested else 'not_requested')
                    await notify(f"Отклик{' с персональным письмом' if letter_requested else ' без письма'} отправлен: {title}\n{href}")
                    return True
            add_applied_job(job_id, title, href, "uncertain", cover_letter)
            set_letter_status(job_id, 'uncertain' if letter_requested else 'not_requested')
            update_form(form_id, status="uncertain", note="Нет подтверждения отправки; не повторять автоматически")
            await notify(f"Отклик поставлен на автоматическую перепроверку: {title}")
            return False
        update_form(form_id, status="manual", note="Более 10 страниц вопросов")
        return False

    async def attach_letter(self, page, job_id, letter, notify):
        """Complete HH's observed post-response attachment flow; never retry a sent click."""
        from hh.captcha import guard_hh
        if get_letter_status(job_id) in ('sent', 'submitting', 'uncertain'):
            return get_letter_status(job_id) == 'sent'
        set_letter_status(job_id, 'pending')
        area = page.locator('textarea[data-qa="vacancy-response-popup-form-letter-input"]')
        # Some one-click responses immediately open the editor (or another success modal).
        # Do not click the attachment button behind that modal.
        if not await area.is_visible():
            overlays = page.locator('[data-qa="modal-overlay"]:visible')
            if await overlays.count():
                await page.goto(f'https://hh.ru/vacancy/{job_id}', wait_until='domcontentloaded')
                await guard_hh(page)
            button = page.locator('[data-qa="responded-success-attach-cover-letter-text"]').first
            try:
                await button.wait_for(state='visible', timeout=8000)
            except Exception:
                set_letter_status(job_id, 'unavailable')
                await notify(f'Отклик #{job_id} есть, поле приложения письма не найдено. Требуется проверка.')
                return False
            await button.click(timeout=8000)
        await area.wait_for(state='visible', timeout=5000)
        await area.fill(letter)
        if await area.input_value() != letter:
            raise ValueError('Текст в поле письма не совпал с проверенным черновиком')
        submit = page.locator('[data-qa="vacancy-response-letter-submit"]')
        await guard_hh(page)
        set_letter_status(job_id, 'submitting')
        try:
            await submit.click(timeout=5000)
            for _ in range(20):
                await page.wait_for_timeout(500)
                await guard_hh(page)
                marker = page.get_by_text(re.compile(r'сопроводительное письмо (?:успешно )?(?:отправлено|добавлено)', re.I))
                for i in range(await marker.count()):
                    if await marker.nth(i).is_visible():
                        set_letter_status(job_id, 'sent')
                        await notify(f'Письмо к отклику #{job_id} отправлено и подтверждено HH.')
                        return True
        except Exception:
            # A failed wait/click is not evidence that the server did not receive the letter.
            set_letter_status(job_id, 'uncertain')
            raise
        set_letter_status(job_id, 'uncertain')
        await notify(f'Отклик #{job_id}: письмо введено и отправка нажата, но подтверждение не получено. Повтор заблокирован.')
        return False

    async def _already_applied(self, page: Page) -> bool:
        for sel in (
            'text="Вы откликнулись"', 'text="Отклик отправлен"',
            '[data-qa="vacancy-response-link-view-topic"]',

        ):
            loc = page.locator(sel).first
            try:
                if await loc.count() and await loc.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def _select_resume(self, page: Page):
        if not TARGET_RESUME_NAME:
            return
        try:
            dropdown = page.locator(
                '[data-qa*="resume-select"], [data-qa*="resume-selector"], '
                '[data-qa="vacancy-response-resume-selector"]'
            ).first
            if await dropdown.count() and await dropdown.is_visible():
                await dropdown.click()
                await asyncio.sleep(0.8)
                target = page.locator(f'text="{TARGET_RESUME_NAME}"').first
                if await target.count() and await target.is_visible():
                    await target.click()
                    await asyncio.sleep(0.8)
                else:
                    raise RuntimeError("Не найдено выбранное резюме; отклик остановлен")
        except Exception as e:
            raise RuntimeError("Не удалось выбрать нужное резюме") from e

    async def _has_letter_ui(self, page: Page) -> bool:
        for sel in (
            'textarea[data-qa*="letter"]', '[data-qa*="letter"]', 'text="сопроводительное"',
            'text="Написать сопроводительное"', '[data-qa*="letter-toggle"]',
        ):
            loc = page.locator(sel).first
            try:
                if await loc.count() and await loc.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def _fill_letter(self, page: Page, text: str) -> bool:
        for sel in (
            '[data-qa*="letter-toggle"]', 'text="Написать сопроводительное"',
            'text="Добавить сопроводительное"',
        ):
            toggle = page.locator(sel).first
            try:
                if await toggle.count() and await toggle.is_visible():
                    await toggle.click()
                    await asyncio.sleep(0.8)
                    break
            except Exception:
                pass
        for sel in ('textarea[data-qa*="letter"]', 'textarea[placeholder*="опроводитель"]'):
            area = page.locator(sel).first
            try:
                await area.wait_for(state="visible", timeout=1500)
                await area.fill(text)
                return True
            except Exception:
                continue
        return False

    async def _click_submit(self, page: Page) -> bool:
        for sel in (
            'button[data-qa="vacancy-response-submit-popup"]',
            'button[data-qa="vacancy-response-letter-submit"]',
            'button[data-qa*="vacancy-response-submit"]',
            'button:has-text("Отправить отклик")',
            'button:has-text("Откликнуться")',

        ):
            btn = page.locator(sel).first
            try:
                if await btn.count() == 0:
                    continue
                await btn.wait_for(state="visible", timeout=2000)
                await btn.click(timeout=3000)
                await asyncio.sleep(2)
                return True
            except Exception:
                return False
        return False
