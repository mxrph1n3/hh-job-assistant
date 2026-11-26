import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from hh.browser import BrowserSession


class ProfileTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_survives_restart_without_reimporting_old_cookies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'state.json'
            state.write_text(json.dumps({'cookies': [{'name': 'auth_test', 'value': 'old',
                'domain': 'hh.ru', 'path': '/', 'expires': 2000000000,
                'httpOnly': True, 'secure': True, 'sameSite': 'Lax'}], 'origins': []}))
            with patch('hh.browser.STATE_FILE', str(state)):
                for index in range(2):
                    session = BrowserSession(headless=True, profile_dir=root / 'profile')
                    try:
                        await session.start()
                        await session.context.route('**/*', lambda route: route.fulfill(
                            status=200, content_type='text/html', body='<html>Local fixture</html>'))
                        cookies = await session.context.cookies('https://hh.ru')
                        self.assertEqual(next(x['value'] for x in cookies if x['name']=='auth_test'),
                                         'old' if index == 0 else 'new')
                        await session.page.goto('https://fixture.test/')
                        if index == 0:
                            await session.page.evaluate("localStorage.setItem('saved', 'yes')")
                            await session.context.add_cookies([{'name': 'auth_test', 'value': 'new',
                                'domain': 'hh.ru', 'path': '/', 'expires': 2000000000,
                                'httpOnly': True, 'secure': True, 'sameSite': 'Lax'}])
                        else:
                            self.assertEqual(await session.page.evaluate("localStorage.getItem('saved')"), 'yes')
                    finally:
                        await session.stop()
