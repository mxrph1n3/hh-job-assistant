"""Read-only reconciliation: never repeat an uncertain submission."""
from storage.db import _connect
from hh.captcha import guard_hh, HHNeedsAttention

async def reconcile(session):
    from hh.apply import Applicant
    with _connect() as c:
        jobs=c.execute("SELECT id,url FROM applied_jobs WHERE status IN ('uncertain','submitting') ORDER BY applied_at DESC LIMIT 30").fetchall()
    if not jobs:return
    page=await session.new_page()
    try:
        for job in jobs:
            try:
                await page.goto(job['url'],wait_until='domcontentloaded',timeout=30000)
                await page.wait_for_timeout(1200)
                await guard_hh(page)
                if await Applicant()._already_applied(page):
                    with _connect() as c:
                        c.execute("UPDATE applied_jobs SET status='applied' WHERE id=?",(job['id'],))
                        c.execute("UPDATE forms SET status='submitted' WHERE kind='hh_response' AND url=? AND status IN ('uncertain','submitting')",(job['url'].split('?')[0],))
                    print('Подтверждён ранее неопределённый отклик:',job['id'],flush=True)
            except HHNeedsAttention:
                session.attention_page=page
                raise
            except Exception as e:
                print('Перепроверка отклика отложена:',job['id'],type(e).__name__,flush=True)
    finally:
        if getattr(session,'attention_page',None) is not page:await page.close()
