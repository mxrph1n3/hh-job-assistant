import unittest
from ai.voice import check_masculine
class VoiceTests(unittest.TestCase):
    def test_masculine_allowed(self):
        self.assertEqual(check_masculine('Работал, занимался CRM, готов обсудить.'),'Работал, занимался CRM, готов обсудить.')
    def test_feminine_blocked(self):
        for text in ['Я работала с CRM.','В компании занималась аналитикой.','Готова к работе.','Сама вела проект.']:
            with self.assertRaises(ValueError):check_masculine(text)
