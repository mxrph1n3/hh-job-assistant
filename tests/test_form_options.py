import unittest
from ai.form_answers import match_option

class OptionTests(unittest.TestCase):
    def test_later_option_is_not_discarded(self):
        self.assertEqual(match_option(['Да','Нет','Частично'],'Нет'),'Нет')
        self.assertEqual(match_option(['Да','Нет','Частично'],'частично'),'Частично')
        self.assertIsNone(match_option(['Да','Нет'],'не знаю'))

class ExtractTests(unittest.IsolatedAsyncioTestCase):
    async def test_email_heading_does_not_become_unknown_required_field(self):
        from playwright.async_api import async_playwright
        from forms.extract import extract_form
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(headless=True)
            try:
                page=await browser.new_page()
                await page.set_content('<form><div role="listitem"><div role="heading">Электронная почта *</div><input type="email" aria-label="Ваш адрес эл. почты" required></div></form>')
                fields=(await extract_form(page))['fields']
                self.assertEqual(len(fields),1)
                self.assertEqual(fields[0]['type'],'email')
                self.assertTrue(fields[0]['required'])
            finally:await browser.close()

class ContactTests(unittest.TestCase):
    def test_google_textarea_contacts(self):
        from ai.form_answers import _contact_key
        for label,key in [('Ваши имя и фамилия','full_name'),('Телефон и Telegram для связи','phone_telegram'),('Ссылка на ваше резюме','hh_resume_url')]:
            self.assertEqual(_contact_key({'type':'textarea','label':label}),key)

class UnknownExperienceTests(unittest.TestCase):
    def test_missing_experience_is_not_a_negative_claim(self):
        from ai.form_answers import _grounded, _contact_key
        self.assertFalse(_grounded('У меня нет опыта бустинга.','CRM-маркетолог, английский C1'))
        self.assertEqual(_contact_key({'type':'textarea','label':'Укажи ссылку на свой профиль в соц сетях (VK, Facebook или другое)'}),'linkedin_url')
