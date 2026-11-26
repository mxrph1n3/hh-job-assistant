import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from hh.limits import PATTERN, HHResponseLimit
from agent.runner import run_agent

class PriorityTests(unittest.IsolatedAsyncioTestCase):
    async def scenario(self,error=None,limited=False):
        events=[]
        agent=AsyncMock()
        agent.login.return_value=True
        async def search(*args):
            events.append('search')
            if error:raise error
        async def chats(*args):events.append('chats')
        async def forms(*args):events.append('forms')
        agent.run_search_cycle.side_effect=search
        agent.check_chats.side_effect=chats
        agent.process_forms.side_effect=forms
        with tempfile.TemporaryDirectory() as tmp, \
             patch('agent.runner.HHAgent',return_value=agent), \
             patch('agent.runner.PAUSE_FILE',Path(tmp)/'pause'), \
             patch('agent.runner.response_limit_active',return_value=limited), \
             patch('agent.runner.ENABLE_SEARCH',True),patch('agent.runner.ENABLE_CHATS',True), \
             patch('agent.runner.ENABLE_FORMS',True),patch('agent.runner.notify',AsyncMock()), \
             patch('storage.db.get_forms_by_status',return_value=[]), \
             patch('hh.reconcile.reconcile',AsyncMock()):
            await run_agent(asyncio.Event(),once=True)
        return events

    async def test_search_precedes_messages(self):
        self.assertEqual(await self.scenario(),['search','chats','forms'])

    async def test_limit_switches_to_messages(self):
        self.assertEqual(await self.scenario(HHResponseLimit()),['search','chats','forms'])
        self.assertEqual(await self.scenario(limited=True),['chats','forms'])

    async def test_error_is_not_limit(self):
        self.assertEqual(await self.scenario(TimeoutError()),['search'])

    def test_limit_messages_are_not_generic_errors(self):
        for text in ['Достигнут дневной лимит откликов','Вы уже отправили 200 откликов за день','Лимит откликов исчерпан']:
            self.assertIsNotNone(PATTERN.search(text))
        for text in ['Подтвердите, что вы не робот','Ошибка загрузки','Отклик отправлен']:
            self.assertIsNone(PATTERN.search(text))
