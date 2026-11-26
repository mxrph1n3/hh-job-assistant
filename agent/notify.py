"""Durable local notifications, plus optional private Telegram delivery."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import aiohttp
from config import ROOT_DIR
from agent.tls import telegram_ssl_context

async def notify(text, photo=None, photos=None):
    print(text, flush=True)
    path = Path(ROOT_DIR) / 'notifications.jsonl'
    with path.open('a') as f:
        path.chmod(0o600)
        f.write(json.dumps({'at': datetime.now(timezone.utc).isoformat(), 'text': text}, ensure_ascii=False) + '\n')
    # Routine events remain in the local audit log, not in Telegram.
    if os.getenv('QUIET_TELEGRAM', 'true').lower() in ('true', '1', 'yes'):
        if not photo and not photos and not any(word in text.lower() for word in ('капч', 'вход в аккаунт', 'авторизац')):
            return
    token, chat = os.getenv('TELEGRAM_BOT_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if token and chat:
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=telegram_ssl_context())) as session:
                async with session.post(f'https://api.telegram.org/bot{token}/sendMessage',
                    json={'chat_id': chat, 'text': text[:4000]}, timeout=aiohttp.ClientTimeout(total=15)) as response:
                    if response.status != 200:
                        print(f'Telegram: уведомление не доставлено ({response.status}); сохранено локально')
                for shot in ([photo] if photo else []) + list(photos or []):
                    if not Path(shot).is_file():
                        continue
                    delivered = False
                    for method, field in (('sendPhoto', 'photo'), ('sendDocument', 'document')):
                        with Path(shot).open('rb') as image:
                            data = aiohttp.FormData()
                            data.add_field('chat_id', chat)
                            data.add_field(field, image, filename=Path(shot).name, content_type='image/png')
                            data.add_field('caption', 'Скриншот: ' + Path(shot).name)
                            async with session.post(f'https://api.telegram.org/bot{token}/{method}',
                                data=data, timeout=aiohttp.ClientTimeout(total=30)) as response:
                                payload = await response.json()
                                if response.status == 200 and payload.get('ok'):
                                    delivered = True
                                    print('Telegram: скриншот доставлен — ' + Path(shot).name)
                                    break
                    if not delivered:
                        print('Telegram: снимок не доставлен; он сохранён на Mac')
        except Exception:
            print('Telegram недоступен; уведомление сохранено локально')
