import unittest
from unittest.mock import AsyncMock, Mock
from agent.telegram_captcha import owner_answer, Telegram

class ReplyTests(unittest.IsolatedAsyncioTestCase):
    def message(self, **changes):
        message = {'chat': {'type': 'private', 'id': 123}, 'from': {'id': 123},
                   'reply_to_message': {'message_id': 50}, 'text': 'aB12'}
        message.update(changes)
        return {'update_id': 1, 'message': message}

    def test_only_owner_reply_to_current_photo(self):
        self.assertEqual(owner_answer(self.message(), '123', 50), 'aB12')
        for update in [self.message(**{'from': {'id': 456}}),
                       self.message(chat={'type':'group','id':123}),
                       self.message(reply_to_message={'message_id':49}),
                       self.message(text='/start'), self.message(forward_origin={'type':'user'}),
                       self.message(text='a\nb'), self.message(text='x'*65)]:
            self.assertIsNone(owner_answer(update, '123', 50))

    async def test_poll_ignores_old_and_foreign_replies(self):
        import asyncio
        client=Telegram(None,'secret','123')
        client.call=AsyncMock(side_effect=[
            [self.message(reply_to_message={'message_id':49})],
            [{**self.message(), 'update_id':2}]])
        self.assertEqual(await client.answer(50, asyncio.Event()), 'aB12')
        self.assertEqual(client.call.call_args_list[1].kwargs['offset'],2)

    async def test_wrong_answer_gets_new_photo_then_verified_success(self):
        import asyncio, tempfile, json
        from pathlib import Path
        from unittest.mock import patch
        from agent.telegram_captcha import recover
        with tempfile.TemporaryDirectory() as tmp:
            pause=Path(tmp)/'pause.json'
            pause.write_text(json.dumps({'reason':'требуется капча','url':'https://hh.ru/captcha'}))
            session=AsyncMock()
            session.attention_page=None
            session.page.is_closed=Mock(return_value=False)
            field,button,form=AsyncMock(),AsyncMock(),AsyncMock()
            form.screenshot.return_value=b'image'
            with patch('hh.captcha.PAUSE_FILE',pause), \
                 patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test','TELEGRAM_CHAT_ID':'123'}), \
                 patch('hh.captcha.has_captcha',AsyncMock(side_effect=[True,True,True,True,False,False])), \
                 patch('hh.auth.ensure_logged_in',AsyncMock(return_value=True)) as auth, \
                 patch('agent.telegram_captcha.text_challenge',AsyncMock(return_value=(field,button,form))), \
                 patch.object(Telegram,'picture',AsyncMock(side_effect=[50,51])) as picture, \
                 patch.object(Telegram,'answer',AsyncMock(side_effect=['wrong','right'])), \
                 patch.object(Telegram,'call',AsyncMock()) as call:
                self.assertTrue(await recover(session,asyncio.Event()))
                self.assertEqual(picture.await_count,2)
                self.assertEqual([c.args[0] for c in field.fill.call_args_list],['wrong','right'])
                self.assertEqual(button.click.await_count,2)
                auth.assert_awaited_once()
                self.assertFalse(pause.exists())
                self.assertIn('Капча пройдена',call.call_args.kwargs['text'])

    async def test_detection_relays_before_leaving_current_page(self):
        import asyncio,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from hh.captcha import pause_hh
        page=AsyncMock();page.url='https://hh.ru/vacancy/123'
        with tempfile.TemporaryDirectory() as tmp, \
             patch('hh.captcha.PAUSE_FILE',Path(tmp)/'pause.json'), \
             patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test','TELEGRAM_CHAT_ID':'123'}), \
             patch('agent.control.ACTIVE',SimpleNamespace(stop_event=asyncio.Event())), \
             patch('agent.telegram_captcha.relay_live',AsyncMock(return_value=True)) as relay, \
             patch('agent.notify.notify',AsyncMock()) as notify:
            await pause_hh(page,'требуется капча')
            relay.assert_awaited_once()
            self.assertIs(relay.call_args.args[0],page)
            notify.assert_not_awaited()
