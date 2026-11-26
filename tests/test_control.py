import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from agent.control import Control, owner_callback

class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_singleton_stop_cancels_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp, patch('agent.control.DISABLED',Path(tmp)/'disabled') as disabled:
            finished=asyncio.Event()
            async def worker(stop):
                try: await asyncio.Event().wait()
                finally: finished.set()
            control=Control(AsyncMock(),worker)
            await control.start()
            await asyncio.sleep(0)
            first=control.worker
            await control.start()
            self.assertIs(first,control.worker)
            await control.stop()
            self.assertTrue(finished.is_set())
            self.assertTrue(disabled.exists())
            self.assertIsNone(control.worker)

    def test_foreign_and_group_callbacks_rejected(self):
        q={'from':{'id':123},'message':{'chat':{'id':123,'type':'private'}}}
        self.assertTrue(owner_callback(q,'123'))
        self.assertFalse(owner_callback(q,'456'))
        q['message']['chat']['type']='group'
        self.assertFalse(owner_callback(q,'123'))

    async def test_captcha_reply_shared_with_controller(self):
        telegram=AsyncMock(); telegram.chat='123'
        control=Control(telegram,AsyncMock())
        task=asyncio.create_task(control.answer(50,asyncio.Event()))
        await asyncio.sleep(0)
        await control.dispatch({'message':{'chat':{'id':123,'type':'private'},'from':{'id':123},
                                           'reply_to_message':{'message_id':50},'text':'aB12'}})
        self.assertEqual(await task,'aB12')
        self.assertFalse(control.waiting)
