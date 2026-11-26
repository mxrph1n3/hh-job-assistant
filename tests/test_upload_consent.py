import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from playwright.async_api import async_playwright
from forms.extract import extract_form, fill_field

class UploadConsentTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_and_custom_checkbox_verified(self):
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            try:
                page=await browser.new_page()
                await page.set_content('''<form>
                <div data-autotest-id="careerportaljob-response-resumefile-file-box"><input type="file"></div>
                <label data-autotest-id="checkbox-careerportaljob-response-is-agree-label" onclick="event.preventDefault();this.querySelector('div').classList.toggle('checked')"><input type="checkbox" checked><div></div><span>Согласие на обработку персональных данных</span></label>
                </form>''')
                fields=(await extract_form(page))['fields']
                file=next(f for f in fields if f['type']=='file')
                consent=next(f for f in fields if f['type']=='checkbox')
                self.assertTrue(file['required'])
                self.assertEqual(file['label'],'Файл резюме')
                self.assertIsNone(await fill_field(page,consent,consent['options']))
                self.assertEqual(await page.locator('label div.checked').count(),1)
                self.assertIsNone(await fill_field(page,consent,consent['options']))
                self.assertEqual(await page.locator('label div.checked').count(),1)
                with tempfile.TemporaryDirectory() as tmp:
                    pdf=Path(tmp)/'resume.pdf';pdf.write_bytes(b'%PDF-1.4 test')
                    with patch.dict(os.environ,{'RESUME_UPLOAD_FILE':str(pdf)}):
                        self.assertIsNone(await fill_field(page,file,str(pdf)))
                        self.assertEqual(await page.locator('input[type=file]').evaluate('(e)=>e.files[0].name'),'resume.pdf')
                        self.assertIsNotNone(await fill_field(page,file,str(Path(tmp)/'other.pdf')))
            finally:await browser.close()

    async def test_captcha_modal_without_form(self):
        from agent.telegram_captcha import text_challenge
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            try:
                page=await browser.new_page()
                await page.set_content('<div><h2>Пройдите капчу</h2><img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="><input placeholder="Текст с картинки"><button type="button">Отправить</button></div>')
                challenge=await text_challenge(page)
                self.assertIsNotNone(challenge)
                self.assertEqual(await challenge[1].inner_text(),'Отправить')
            finally:await browser.close()

    async def test_current_hh_captcha_with_sibling_footer(self):
        from agent.telegram_captcha import text_challenge
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content('''<form><button type="submit">Откликнуться</button>
                  <div role="dialog"><div><img alt="challenge">
                    <button type="button">English</button>
                    <input name="captchaText" data-qa="account-captcha-input">
                    <span>Текст с картинки</span></div>
                    <footer><button type="submit">Отправить</button></footer>
                  </div></form>''')
                challenge = await text_challenge(page)
                self.assertIsNotNone(challenge)
                self.assertEqual(await challenge[0].get_attribute('name'), 'captchaText')
                self.assertEqual(await challenge[1].inner_text(), 'Отправить')
                self.assertEqual(await challenge[2].get_attribute('role'), 'dialog')
            finally:
                await browser.close()
