import os
import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from playwright_stealth import Stealth
from config import HEADLESS, BROWSER_PROXY

STATE_FILE = os.path.join(os.path.dirname(__file__), "..", "state.json")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)

_PROXY_ENV_KEYS = (
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
)


class BrowserSession:
    """Управление Playwright-браузером и сессией HH."""

    def __init__(self, headless=None, profile_dir=None):
        self.profile_dir = Path(profile_dir or Path(STATE_FILE).resolve().parent / "browser-profile")
        self.headless = HEADLESS if headless is None else headless
        self.playwright = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

    async def start(self):
        self.playwright = await async_playwright().start()

        env = os.environ.copy()
        for key in _PROXY_ENV_KEYS:
            env.pop(key, None)

        launch_kwargs = {
            "headless": self.headless,
            "env": env,
        }
        if BROWSER_PROXY:
            print(f"Браузер: прокси {BROWSER_PROXY}")
            launch_kwargs["proxy"] = {"server": BROWSER_PROXY}
        else:
            # Игнор битого системного прокси (ERR_PROXY_CONNECTION_FAILED)
            launch_kwargs["args"] = ["--no-proxy-server"]
            print("Браузер: без прокси (системный игнорируется)")

        self.profile_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.profile_dir.chmod(0o700)
        self.context = await self.playwright.chromium.launch_persistent_context(
            str(self.profile_dir), **launch_kwargs)
        self.browser = self.context.browser
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        marker = self.profile_dir / '.state-imported'
        if not marker.exists():
            if os.path.exists(STATE_FILE):
                state = json.loads(Path(STATE_FILE).read_text())
                await self.context.add_cookies(state.get('cookies', []))
                for origin in state.get('origins', []):
                    from urllib.parse import urlparse
                    host = urlparse(origin['origin']).hostname or ''
                    if host != 'hh.ru' and not host.endswith('.hh.ru'):
                        continue
                    await self.page.goto(origin['origin'], wait_until='domcontentloaded')
                    if await self.page.evaluate('location.origin') == origin['origin']:
                        await self.page.evaluate(
                            '(items) => items.forEach(x => localStorage.setItem(x.name, x.value))',
                            origin.get('localStorage', []))
            marker.touch(mode=0o600)
        await Stealth().apply_stealth_async(self.page)

    async def new_page(self) -> Page:
        page = await self.context.new_page()
        await Stealth().apply_stealth_async(page)
        return page

    async def save_session(self):
        try:
            await asyncio.wait_for(self.context.storage_state(path=STATE_FILE + ".tmp"), timeout=15)
        except asyncio.TimeoutError:
            print("Сохранение резервной копии сессии превысило 15 секунд; постоянный профиль сохранён браузером", flush=True)
            return
        os.chmod(STATE_FILE + ".tmp", 0o600)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)

    async def stop(self):
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception:
            try:
                if self.browser and self.browser.process:
                    self.browser.process.kill()
            except Exception:
                pass
        self.page = self.context = self.browser = self.playwright = None
