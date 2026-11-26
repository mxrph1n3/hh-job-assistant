import asyncio
from playwright.async_api import Page
from config import ENABLE_AI_FILTER, DAILY_APPLY_LIMIT
from ai.analyzer import is_vacancy_suitable
from filters.title import content_smm_reason, title_passes, reject_reason
from hh.apply import Applicant
from hh.limits import HHResponseLimit, active as response_limit_active
from hh.captcha import solve_captcha, HHNeedsAttention, guard_hh
from storage.db import is_job_applied, add_applied_job


async def process_vacancy(
    session,
    title: str,
    href: str,
    notify,
) -> None:
    """Открывает вакансию, фильтрует, откликается."""
    job_id = href.split("vacancy/")[1].split("?")[0] if "vacancy/" in href else None
    from storage.db import daily_applied_count
    if response_limit_active() or (DAILY_APPLY_LIMIT > 0 and daily_applied_count() >= DAILY_APPLY_LIMIT):
        return
    if not job_id or is_job_applied(job_id):
        return

    from storage.db import _connect
    with _connect() as conn:
        pending = conn.execute("SELECT status FROM forms WHERE url=? AND kind='hh_response'", (href.split('?')[0],)).fetchone()
    if pending and pending['status'] not in ('new', 'ready'):
        return

    if reason := reject_reason(title):
        print(f"⏩ Мусор [{reason}]: {title}")
        add_applied_job(job_id, title, href, "rejected")
        return
    if not title_passes(title):
        print(f"⏩ Не маркетинг: {title}")
        add_applied_job(job_id, title, href, "rejected")
        return

    print(f"👁️ {title}")
    page = await session.new_page()
    applicant = Applicant()

    try:
        await page.goto(href, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2)
        await guard_hh(page)

        desc_loc = page.locator('div[data-qa="vacancy-description"]').first
        while not await desc_loc.is_visible():
            print(f"⚠️ Капча или нет описания: {title}")
            if not await solve_captcha(page, title, notify):
                break

        if not await desc_loc.is_visible():
            return

        description = await desc_loc.inner_text()
        from storage.db import save_vacancy
        save_vacancy(job_id, description)
        if reason := content_smm_reason(f"{title}\n{description}"):
            print(f"⏩ Контент/SMM [{reason}]: {title}")
            add_applied_job(job_id, title, href, "rejected")
            return

        suitable = True
        if ENABLE_AI_FILTER:
            suitable = await is_vacancy_suitable(title, description)
        else:
            print(f"   ИИ-фильтр выключен (ENABLE_AI_FILTER=false)")

        if suitable:
            print(f"✨ Подходит: {title}")
            await applicant.apply(page, title, href, job_id, description, notify)
        else:
            print(f"❌ ИИ отклонил: {title}")
            add_applied_job(job_id, title, href, "rejected_ai")
    except HHNeedsAttention:
        # Preserve the live modal: reloading the vacancy loses the challenge.
        session.attention_page = page
        raise
    except HHResponseLimit:
        raise
    except Exception as e:
        print(f"Ошибка [{title}]: {e}")
    finally:
        if getattr(session, 'attention_page', None) is not page:
            await page.close()
