import asyncio
from config import SEARCH_QUERIES, HH_SEARCH_EXTRA, SEARCH_CONFIGS, DAILY_APPLY_LIMIT
from storage.db import daily_applied_count
from hh.captcha import guard_hh
from hh.browser import BrowserSession
from hh.auth import ensure_logged_in
from hh.search import build_search_url, collect_vacancy_links, has_next_page, go_next_page
from hh.vacancy import process_vacancy
from hh.chats import check_new_messages
from forms.runner import process_forms


class HHAgent:
    """Оркестратор: поиск → фильтр → отклик."""

    def __init__(self):
        self.session = BrowserSession()

    async def start(self):
        await self.session.start()

    async def stop(self):
        await self.session.stop()

    async def login(self) -> bool:
        return await ensure_logged_in(self.session)

    async def run_search_cycle(self, notify):
        print("Начинаем поиск вакансий...")
        page = self.session.page

        for query in SEARCH_QUERIES:
            print(f"\n{'=' * 38}\n🔍 {query}\n{'=' * 38}")

            for cfg in SEARCH_CONFIGS:
                print(f"📍 {cfg['name']}")
                url = build_search_url(query, HH_SEARCH_EXTRA, cfg["params"])
                print(f"🔗 {url}")
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)

                await guard_hh(page)
                page_num = 1
                while True:
                    await guard_hh(page)
                    print(f"📄 Страница {page_num}...")
                    links = await collect_vacancy_links(page)
                    print(f"   Найдено: {len(links)}")

                    if not links and page_num == 1:
                        await asyncio.sleep(3)
                        links = await collect_vacancy_links(page)
                        print(f"   Повтор: {len(links)}")
                        if not links:
                            await page.screenshot(path="search_empty.png")
                            print("   Скрин: search_empty.png")

                    for title, href in links:
                        # Continue forms answered in Telegram between vacancies.
                        from storage.db import get_forms_by_status
                        from forms.runner import _handle
                        for ready in get_forms_by_status('ready', 10):
                            if ready['kind'] != 'hh_response':
                                await _handle(self.session, ready, notify)
                            else:
                                await process_vacancy(self.session, ready['vacancy_title'], ready['url'], notify)
                        count = daily_applied_count()
                        if DAILY_APPLY_LIMIT > 0 and count >= DAILY_APPLY_LIMIT:
                            return
                        await process_vacancy(self.session, title, href, notify)

                    if await has_next_page(page):
                        print("➡️ Следующая страница...")
                        await go_next_page(page)
                        page_num += 1
                    else:
                        print("🛑 Конец выдачи.")
                        break

    async def check_chats(self, notify):
        await check_new_messages(self.session, notify)

    async def process_forms(self, notify):
        await process_forms(self.session, notify)
