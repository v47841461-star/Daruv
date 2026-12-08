"""Private admin repeat test; no Telegram API or live database."""
import asyncio
import logging
import unittest
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from test_command_catalog import load_definitions


class PrivateRepeatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ns = load_definitions('_run_private_repeat', 'private_repeat_test')
        self.sleep = AsyncMock()
        self.ns.update(ADMIN_ID=123, ACTIVE_FX_TASKS={},
                       logger=logging.getLogger(__name__),
                       _pk_cooldown=Mock(return_value=True),
                       asyncio=SimpleNamespace(sleep=self.sleep, create_task=asyncio.create_task,
                                               CancelledError=asyncio.CancelledError), suppress=suppress)
        self.bot = SimpleNamespace(send_message=AsyncMock())

    def message(self, text='.spam 10 приветик', user=123, chat=123, kind='private', bc=None):
        return SimpleNamespace(text=text, from_user=SimpleNamespace(id=user),
                               chat=SimpleNamespace(id=chat, type=kind),
                               business_connection_id=bc, answer=AsyncMock())

    async def invoke(self, msg):
        await self.ns['private_repeat_test'](msg, self.bot)

    async def test_exact_count_and_private_destination(self):
        await self.invoke(self.message('.spam 100 приветик'))
        await self.ns['ACTIVE_FX_TASKS'][(123, 123)]
        self.assertEqual(self.bot.send_message.await_count, 100)
        self.assertEqual(self.sleep.await_count, 99)
        self.sleep.assert_awaited_with(2.0)
        for call in self.bot.send_message.await_args_list:
            self.assertEqual(call.kwargs, dict(chat_id=123, text='приветик',
                                              parse_mode=None, disable_notification=True))

    async def test_rejects_all_other_recipients(self):
        for msg in (self.message(user=999), self.message(chat=999),
                    self.message(kind='group'), self.message(bc='business')):
            await self.invoke(msg)
        self.bot.send_message.assert_not_awaited()
        self.assertFalse(self.ns['ACTIVE_FX_TASKS'])

    async def test_invalid_counts_and_empty_text(self):
        for text in ('.spam 101 test', '.spam 0 test', '.spam -1 test', '.spam 10',
                     '.spam 1 ' + 'x'*161):
            msg = self.message(text)
            await self.invoke(msg)
            msg.answer.assert_awaited_once()
        self.bot.send_message.assert_not_awaited()
        self.assertFalse(self.ns['ACTIVE_FX_TASKS'])

    async def test_stops_and_prevents_parallel_runs(self):
        sent = asyncio.Event()
        async def hold(*args, **kwargs):
            sent.set()
            await asyncio.Event().wait()
        self.bot.send_message.side_effect = hold
        await self.invoke(self.message())
        await sent.wait()
        second = self.message()
        await self.invoke(second)
        second.answer.assert_awaited_once()
        await self.invoke(self.message('.stop'))
        self.assertEqual(self.bot.send_message.await_count, 1)
        self.assertFalse(self.ns['ACTIVE_FX_TASKS'])

    async def test_stops_on_api_error(self):
        self.bot.send_message.side_effect = RuntimeError('simulated error')
        await self.invoke(self.message())
        await self.ns['ACTIVE_FX_TASKS'][(123, 123)]
        self.bot.send_message.assert_awaited_once()

    async def test_cooldown(self):
        self.ns['_pk_cooldown'].return_value = False
        msg = self.message()
        await self.invoke(msg)
        msg.answer.assert_awaited_once()
        self.bot.send_message.assert_not_awaited()
        self.assertFalse(self.ns['ACTIVE_FX_TASKS'])
