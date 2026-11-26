"""Interactive Telegram setup. Secrets are entered locally, never logged."""
import asyncio
import getpass
import os
from pathlib import Path
import sys

import aiohttp
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.tls import telegram_ssl_context


async def setup():
    path = ROOT / '.env'
    existing = dotenv_values(path)
    token = existing.get('TELEGRAM_BOT_TOKEN') or getpass.getpass('Токен бота (ввод скрыт): ').strip()
    if not token:
        raise ValueError('Токен не введён')
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=telegram_ssl_context()), timeout=aiohttp.ClientTimeout(total=30)) as session:
        async def call(method, payload):
            async with session.post(f'https://api.telegram.org/bot{token}/{method}', json=payload) as response:
                data = await response.json()
                if response.status != 200 or not data.get('ok'):
                    raise ValueError(f'Telegram отклонил {method} (код {response.status}). Проверьте данные и запуск бота.')
                return data['result']
        bot = await call('getMe', {})
        print(f"Откройте https://t.me/{bot['username']} и нажмите «Запустить».")
        chat = existing.get('TELEGRAM_CHAT_ID') or input('Ваш личный chat_id: ').strip()
        target = await call('getChat', {'chat_id': chat})
        if target.get('type') != 'private':
            raise ValueError('Для снимков капчи нужен личный чат с ботом, не группа.')
        print('Получатель:', target.get('first_name', ''), target.get('username', ''), target['id'])
        if input('Это ваш чат? Введите да: ').strip().lower() != 'да':
            print('Настройка отменена. Данные не сохранены.')
            return
        await call('sendMessage', {'chat_id': chat, 'text': 'HH-агент: Telegram подключён. Сюда будут приходить уведомления и снимки капчи.'})
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(0o600)
        set_key(str(path), 'TELEGRAM_BOT_TOKEN', token)
        set_key(str(path), 'TELEGRAM_CHAT_ID', str(target['id']))
        os.environ['TELEGRAM_BOT_TOKEN'] = token
        os.environ['TELEGRAM_CHAT_ID'] = str(target['id'])
        sys.path.insert(0, str(ROOT))
        from agent.notify import notify
        if (ROOT / 'hh_pause.json').exists():
            await notify('HH сейчас на паузе. Решите текущую капчу через общий экран Mac в браузере агента. Инструкция: TELEGRAM_AND_BROWSER.md',
                         photo=ROOT / 'captcha.png')
        print('Данные сохранены в .env. Перезапустите службу:')
        print('python3 scripts/macos_service.py stop')
        print('python3 scripts/macos_service.py start')


if __name__ == '__main__':
    try:
        asyncio.run(setup())
    except (KeyboardInterrupt, EOFError):
        print('\nНастройка прервана.')
    except ValueError as error:
        print(str(error))
        sys.exit(1)
    except Exception:
        print('Не удалось связаться с Telegram. Проверьте сеть; секретные данные не выводятся.')
        sys.exit(1)
