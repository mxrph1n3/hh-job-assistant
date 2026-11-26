"""Relay only the account owner's explicit reply to a text CAPTCHA.
No OCR, guessing, third-party solvers, or automatic answer generation.
"""
import asyncio
import io
import json
import os
from urllib.parse import urlparse

import aiohttp
from agent.tls import telegram_ssl_context


def owner_answer(update, chat_id, message_id):
    message = update.get('message', {})
    chat = message.get('chat', {})
    sender = message.get('from', {})
    text = message.get('text', '').strip()
    if (chat.get('type') != 'private' or str(chat.get('id')) != str(chat_id)
            or str(sender.get('id')) != str(chat_id) or sender.get('is_bot')
            or message.get('reply_to_message', {}).get('message_id') != message_id
            or message.get('forward_origin') or not text or len(text) > 64
            or '\n' in text or text.startswith('/')):
        return None
    return text


async def text_challenge(page):
    fields = page.locator('input[name="captchaText"]:visible, input[data-qa="account-captcha-input"]:visible, input[name="captcha"]:visible, input[data-qa="captcha-input"]:visible, input[placeholder="Текст с картинки"]:visible')
    if await fields.count() != 1:
        return None
    field = fields.first
    form = field.locator('xpath=ancestor::*[@role="dialog"][1]')
    if not await form.count():
        form = field.locator('xpath=ancestor::form[1]')
    if not await form.count():
        form = field.locator('xpath=ancestor::*[.//img and .//button][1]')
    if not await form.count():
        return None
    buttons = form.locator('button[type="submit"]:visible, input[type="submit"]:visible')
    if not await buttons.count():
        buttons = form.get_by_role('button', name='Отправить', exact=True)
    if await buttons.count() != 1:
        return None
    return field, buttons.first, form


class Telegram:
    def __init__(self, session, token, chat):
        self.session, self.token, self.chat = session, token, chat

    async def call(self, method, **payload):
        async with self.session.post(f'https://api.telegram.org/bot{self.token}/{method}', json=payload) as response:
            data = await response.json()
            if response.status != 200 or not data.get('ok'):
                raise RuntimeError(f'Telegram {method}: HTTP {response.status}')
            return data['result']

    async def picture(self, picture):
        data = aiohttp.FormData()
        data.add_field('chat_id', self.chat)
        data.add_field('caption', 'Поиск на паузе. Ответьте НА ЭТО ФОТО символами капчи. Старые ответы не принимаются.')
        data.add_field('reply_markup', json.dumps({'force_reply': True, 'selective': True}))
        data.add_field('photo', io.BytesIO(picture), filename='captcha.png', content_type='image/png')
        async with self.session.post(f'https://api.telegram.org/bot{self.token}/sendPhoto', data=data) as response:
            result = await response.json()
            if response.status != 200 or not result.get('ok'):
                raise RuntimeError('Telegram: не удалось доставить капчу')
            print('Telegram: фото текущей капчи доставлено', flush=True)
            return result['result']['message_id']

    async def answer(self, message_id, stop):
        from agent.control import ACTIVE
        if ACTIVE is not None:
            return await ACTIVE.answer(message_id, stop)
        offset = 0
        while not stop.is_set():
            updates = await self.call('getUpdates', offset=offset, timeout=25, allowed_updates=['message'])
            for update in updates:
                offset = max(offset, update['update_id'] + 1)
                answer = owner_answer(update, self.chat, message_id)
                if answer is not None:
                    return answer
        return None


async def recover(session, stop):
    from hh.captcha import PAUSE_FILE, has_captcha
    from hh.auth import ensure_logged_in
    from agent.notify import notify
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return False
    state = json.loads(PAUSE_FILE.read_text())
    if state.get('reason') != 'требуется капча':
        return False
    target = state.get('url', '')
    if urlparse(target).hostname not in ('hh.ru', 'www.hh.ru'):
        return False
    page = getattr(session, 'attention_page', None) or session.page
    if page.is_closed():
        page = session.page
    if not await has_captcha(page):
        await page.goto(target, wait_until='domcontentloaded', timeout=30000)
        await page.wait_for_timeout(1500)
    print('Капча: проверяю текущую вкладку', flush=True)
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=telegram_ssl_context()),
                                    timeout=aiohttp.ClientTimeout(total=40)) as http:
        telegram = Telegram(http, token, chat)
        answered = False
        while await has_captcha(page):
            if stop.is_set():
                return False
            challenge = await text_challenge(page)
            if not challenge:
                from config import ROOT_DIR
                from pathlib import Path
                shot = Path(ROOT_DIR) / 'captcha.png'
                await page.screenshot(path=str(shot), timeout=10000)
                await notify('Поле капчи не распознано. Прикладываю снимок; ответ на него пока не может быть введён автоматически. Поиск на паузе.', photo=shot)
                return False
            field, button, form = challenge
            picture = await form.screenshot(timeout=10000)
            message_id = await telegram.picture(picture)
            answer = await telegram.answer(message_id, stop)
            if answer is None:
                return False
            answered = True
            # Only the human's exact answer is submitted, once per photo.
            await field.fill(answer)
            await button.click()
            await page.wait_for_timeout(2500)
            if await has_captcha(page):
                await telegram.call('sendMessage', chat_id=chat,
                                    text='Проверка пока не пройдена. Пришлю актуальную картинку — ответьте на новое фото.')
        # A disappearing form is insufficient: verify authenticated HH access.
        if not await ensure_logged_in(session):
            return False
        await session.save_session()
        PAUSE_FILE.unlink(missing_ok=True)
        await telegram.call('sendMessage', chat_id=chat,
                            text=('Капча пройдена.' if answered else 'На повторно открытой странице капчи уже нет; доступ к HH подтверждён.') + ' Продолжаю поиск. Незавершённые отклики повторно не отправляю.')
        if getattr(session, 'attention_page', None) is page and page is not session.page:
            await page.close()
            session.attention_page = None
        return True


async def relay_live(page, stop):
    """Handle the human reply before unwinding the operation that opened the modal."""
    from hh.captcha import PAUSE_FILE, has_captcha
    from agent.notify import notify
    from config import ROOT_DIR
    from pathlib import Path
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return False
    print('Капча: отправка из текущего окна, без сохранения/перезагрузки сессии', flush=True)
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=telegram_ssl_context()),
                                    timeout=aiohttp.ClientTimeout(total=40)) as http:
        telegram = Telegram(http, token, chat)
        while await has_captcha(page):
            if stop.is_set():
                return False
            challenge = await text_challenge(page)
            if not challenge:
                shot = Path(ROOT_DIR) / 'captcha.png'
                await page.screenshot(path=str(shot), timeout=10000)
                await notify('Капча: снимок приложен, но поле ответа не распознано. Поиск остановлен; ответ пока не будет введён.', photo=shot)
                print('Капча: поле не распознано', flush=True)
                return False
            field, button, container = challenge
            picture = await container.screenshot(timeout=10000)
            message_id = await telegram.picture(picture)
            print('Капча: ожидаю ответ на фото ' + str(message_id), flush=True)
            answer = await telegram.answer(message_id, stop)
            if answer is None:
                return False
            await field.fill(answer)
            await button.click(timeout=10000)
            await page.wait_for_timeout(2500)
            if await has_captcha(page):
                await telegram.call('sendMessage', chat_id=chat, text='Капча пока не пройдена. Пришлю актуальное фото; ответьте на него.')
        if '/account/login' in page.url:
            return False
        PAUSE_FILE.unlink(missing_ok=True)
        await telegram.call('sendMessage', chat_id=chat, text='Капча пройдена. Продолжаю текущий шаг.')
        return True
