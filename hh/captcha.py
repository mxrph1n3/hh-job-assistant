"""Persist HH pauses. Background jobs never wait for console input."""
import json
import os
from pathlib import Path
from config import ROOT_DIR

PAUSE_FILE = Path(ROOT_DIR) / 'hh_pause.json'

class HHNeedsAttention(Exception):
    def __init__(self, reason, page=None):
        super().__init__(reason)
        self.page = page

async def has_captcha(page):
    if any(word in page.url.lower() for word in ('/captcha', '/account/verify')):
        return True
    selectors = 'iframe[src*="captcha"], .smart-captcha, [data-qa*="captcha"], input[name="captcha"]'
    elements = page.locator(selectors)
    for i in range(await elements.count()):
        if await elements.nth(i).is_visible():
            return True
    return await page.get_by_text('Подтвердите, что вы не робот', exact=False).count() > 0

async def pause_hh(page, reason):
    from agent.notify import notify
    new = not PAUSE_FILE.exists()
    data = {'url': page.url, 'reason': reason}
    tmp = PAUSE_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.chmod(0o600)
    tmp.replace(PAUSE_FILE)
    photo = None
    try:
        photo = Path(ROOT_DIR) / 'captcha.png'
        await page.screenshot(path=str(photo))
        photo.chmod(0o600)
    except Exception:
        photo = None
    if new and reason == 'требуется капча' and os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID'):
        from agent.control import ACTIVE
        if ACTIVE is not None:
            from agent.telegram_captcha import relay_live
            try:
                if await relay_live(page, ACTIVE.stop_event):
                    return
            except Exception as error:
                await notify(f'Не удалось подготовить ввод капчи: {type(error).__name__}. Снимок приложен; поиск на паузе.', photo=photo)
        else:
            await notify('HH на паузе: капча. Снимок приложен; обработчик ответов сейчас не подключён.', photo=photo)
    elif new:
        await notify(f'HH приостановлен: {reason}.\nОткройте общий экран Mac с агентом. В папке проекта выполните:\npython3 scripts/macos_service.py stop\npython3 main.py --resolve\nРешите проверку и нажмите Enter в терминале. Затем:\npython3 scripts/macos_service.py start\nНезавершённые отклики автоматически повторяться не будут.', photo=photo)
    raise HHNeedsAttention(reason, page)

async def guard_hh(page):
    if await has_captcha(page):
        await pause_hh(page, 'требуется капча')
    if '/account/login' in page.url:
        await pause_hh(page, 'требуется вход')
    from hh.limits import check
    await check(page)

async def solve_captcha(page, title, notify):
    await guard_hh(page)
    # Missing description is not proof of a CAPTCHA.
    print(f'Описание не загрузилось: {title}; повторим позже')
    return False
