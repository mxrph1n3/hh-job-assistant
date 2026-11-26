"""Background run, single cycle, or explicit interactive recovery."""
import argparse
import asyncio
import fcntl
import json
from pathlib import Path
from config import ROOT_DIR

async def resolve():
    from hh.browser import BrowserSession
    from hh.auth import ensure_logged_in
    from hh.captcha import PAUSE_FILE, guard_hh
    session = BrowserSession(headless=False)
    try:
        await session.start()
        target = json.loads(PAUSE_FILE.read_text()).get('url') if PAUSE_FILE.exists() else 'https://hh.ru/applicant/resumes'
        from urllib.parse import urlparse
        if urlparse(target).hostname not in ('hh.ru', 'www.hh.ru'):
            target = 'https://hh.ru/applicant/resumes'
        await session.page.goto(target, wait_until='domcontentloaded')
        await asyncio.to_thread(input, 'Войдите / решите капчу в браузере. Затем нажмите Enter: ')
        await guard_hh(session.page)
        await ensure_logged_in(session)
        await session.save_session()
        PAUSE_FILE.unlink(missing_ok=True)
        print('Доступ проверен. Фоновая работа продолжится при следующем запуске.')
    finally:
        await session.stop()

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='один цикл для планировщика')
    parser.add_argument('--resolve', action='store_true', help='ручной вход/капча через общий экран')
    args = parser.parse_args()
    with (Path(ROOT_DIR) / '.agent.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Агент уже работает. Для --resolve сначала остановите службу.')
        try:
            if args.resolve:
                asyncio.run(resolve())
            else:
                from agent.runner import main
                asyncio.run(main(once=args.once))
        except KeyboardInterrupt:
            pass
