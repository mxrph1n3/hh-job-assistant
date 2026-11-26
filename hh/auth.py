from hh.captcha import guard_hh, pause_hh

async def ensure_logged_in(session):
    page = session.page
    await page.goto('https://hh.ru/applicant/resumes', wait_until='domcontentloaded', timeout=60000)
    await page.wait_for_timeout(2000)
    await guard_hh(page)
    # Require a positive applicant marker; do not infer login from missing buttons.
    marker = page.locator('[data-qa="mainmenu_applicantProfile"], [data-qa="resume-title"], [data-qa="mainmenu_myResumes"]')
    if not await marker.count():
        await pause_hh(page, 'не удалось подтвердить вход в аккаунт')
    await session.save_session()
    return True
