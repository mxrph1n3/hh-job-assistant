"""One Telegram update consumer for controls and human CAPTCHA replies."""
import asyncio
import json
import os
from pathlib import Path

import aiohttp
from config import ROOT_DIR
from agent.tls import telegram_ssl_context
from agent.telegram_captcha import Telegram, owner_answer

DISABLED = Path(ROOT_DIR) / '.search_disabled'
OFFSET = Path(ROOT_DIR) / '.telegram_offset'
ACTIVE = None
MENU = {'inline_keyboard': [[{'text': '▶️ Запустить поиск', 'callback_data': 'search:start'},
                             {'text': '⏹ Остановить поиск', 'callback_data': 'search:stop'}]]}


def owner_callback(query, chat):
    message = query.get('message', {})
    return (str(query.get('from', {}).get('id')) == str(chat)
            and not query.get('from', {}).get('is_bot')
            and str(message.get('chat', {}).get('id')) == str(chat)
            and message.get('chat', {}).get('type') == 'private')


class Control:
    def __init__(self, telegram, run_agent):
        self.telegram = telegram
        self.run_agent = run_agent
        self.worker = None
        self.waiting = {}
        self.stop_event = asyncio.Event()

    async def start(self):
        if self.worker and not self.worker.done():
            return 'Поиск уже включён.'
        DISABLED.unlink(missing_ok=True)
        self.stop_event = asyncio.Event()
        self.worker = asyncio.create_task(self.run_agent(self.stop_event))
        return 'Поиск включён. Если HH потребует капчу, пришлю запрос.'

    async def stop(self):
        DISABLED.touch(mode=0o600)
        self.stop_event.set()
        if self.worker:
            self.worker.cancel()
            try:
                await self.worker
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            self.worker = None
        return 'Поиск остановлен. Новые отклики не отправляются. Уже отправленный запрос отменить нельзя.'

    async def answer(self, message_id, stop):
        future = asyncio.get_running_loop().create_future()
        self.waiting[message_id] = future
        try:
            return await future
        finally:
            self.waiting.pop(message_id, None)

    async def dispatch(self, update):
        query = update.get('callback_query')
        if query:
            if not owner_callback(query, self.telegram.chat):
                return
            action = query.get('data')
            if action not in ('search:start', 'search:stop'):
                return
            # Acknowledge first, before potentially slow browser shutdown.
            await self.telegram.call('answerCallbackQuery', callback_query_id=query['id'])
            text = await (self.start() if action == 'search:start' else self.stop())
            await self.telegram.call('sendMessage', chat_id=self.telegram.chat, text=text, reply_markup=MENU)
            return
        from agent.form_dialog import handle_reply
        if await handle_reply(self.telegram, update):
            return
        for message_id, future in list(self.waiting.items()):
            answer = owner_answer(update, self.telegram.chat, message_id)
            if answer is not None and not future.done():
                future.set_result(answer)
                await self.telegram.call('sendMessage', chat_id=self.telegram.chat, text='Ответ получен. Проверяю капчу на HH.')
                return
        message = update.get('message', {})
        if (str(message.get('chat', {}).get('id')) == str(self.telegram.chat)
                and str(message.get('from', {}).get('id')) == str(self.telegram.chat)
                and message.get('chat', {}).get('type') == 'private'
                and message.get('text') and message.get('reply_to_message')):
            await self.telegram.call('sendMessage', chat_id=self.telegram.chat, text='Этот ответ не связан с текущей капчей: старое окно уже закрыто или проверка не ожидает ответа. Дождитесь нового фото с просьбой ввести символы.')


async def serve(run_agent):
    global ACTIVE
    token, chat = os.environ['TELEGRAM_BOT_TOKEN'], os.environ['TELEGRAM_CHAT_ID']
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=telegram_ssl_context()),
                                    timeout=aiohttp.ClientTimeout(total=40)) as http:
        telegram = Telegram(http, token, chat)
        control = Control(telegram, run_agent)
        ACTIVE = control
        try:
            hook = await telegram.call('getWebhookInfo')
            if hook.get('url'):
                raise RuntimeError('У бота активен webhook; управление не запущено')
            offset = int(OFFSET.read_text()) if OFFSET.exists() else 0
            if not OFFSET.exists():
                # First activation ignores commands queued before this controller existed.
                updates = await telegram.call('getUpdates', offset=-1, timeout=0)
                if updates:
                    offset = updates[-1]['update_id'] + 1
            await telegram.call('sendMessage', chat_id=chat,
                                text='Управление поиском. Сейчас поиск ' + ('остановлен.' if DISABLED.exists() else 'включён.'),
                                reply_markup=MENU)
            print('Telegram: кнопки управления доставлены; поиск ' + ('остановлен' if DISABLED.exists() else 'включён'), flush=True)
            if not DISABLED.exists():
                await control.start()
            while True:
                try:
                    updates = await telegram.call('getUpdates', offset=offset, timeout=25,
                                                  allowed_updates=['message', 'callback_query'])
                    for update in updates:
                        offset = max(offset, update['update_id'] + 1)
                        tmp = OFFSET.with_suffix('.tmp')
                        tmp.write_text(str(offset)); tmp.chmod(0o600); tmp.replace(OFFSET)
                        await control.dispatch(update)
                    if control.worker and control.worker.done():
                        await control.stop()
                        await telegram.call('sendMessage', chat_id=chat,
                                            text='Поиск завершился или остановился с ошибкой. Для нового запуска нажмите кнопку.', reply_markup=MENU)
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    print(f'Telegram control: {type(error).__name__}; повтор через 10 секунд', flush=True)
                    await asyncio.sleep(10)
        finally:
            ACTIVE = None
            if control.worker:
                control.worker.cancel()
                try:
                    await control.worker
                except (asyncio.CancelledError, Exception):
                    pass
