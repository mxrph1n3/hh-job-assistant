import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from hh.apply import Applicant, requests_letter

class OptionalLetterTests(unittest.IsolatedAsyncioTestCase):
    def test_explicit_requests(self):
        for text in ['В сопроводительном письме укажите опыт.', 'Просим приложить сопроводительное письмо.', 'Сопроводительное письмо обязательно']:
            self.assertTrue(requests_letter(text), text)
        for text in ['Ищем маркетолога.', 'Сопроводительное письмо не требуется', 'Сопроводительное письмо по желанию']:
            self.assertFalse(requests_letter(text), text)

    async def test_one_click_without_generation_or_attachment(self):
        page=MagicMock()
        button=MagicMock()
        button.count=AsyncMock(return_value=1)
        button.click=AsyncMock()
        page.locator.return_value.first=button
        page.wait_for_timeout=AsyncMock()
        applicant=Applicant()
        applicant._already_applied=AsyncMock(return_value=True)
        applicant.attach_letter=AsyncMock()
        with patch('hh.apply.get_letter_status',return_value='unknown'), patch('hh.apply.add_applied_job'), patch('hh.apply.set_letter_status') as status, patch('hh.apply.generate_cover_letter',new_callable=AsyncMock) as generate, patch('hh.captcha.guard_hh',new_callable=AsyncMock):
            self.assertTrue(await applicant.apply(page,'Маркетолог','https://hh.ru/vacancy/1','1','Ищем маркетолога',AsyncMock()))
            generate.assert_not_awaited()
            applicant.attach_letter.assert_not_awaited()
            status.assert_called_with('1','not_requested')
