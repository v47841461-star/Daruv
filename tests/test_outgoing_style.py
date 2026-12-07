"""Exercise the actual outgoing editor against Telegram stubs, never a live chat."""
import ast
import copy
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import daruv_preferences as prefs

ROOT = Path(__file__).resolve().parents[1]
NAME = "apply_outgoing_message_style"


class FakeMessage(SimpleNamespace):
    def model_copy(self, *, update):
        return FakeMessage(**{**vars(self), **update})


class TelegramRejection(Exception):
    pass


class OutgoingStyleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        prefs.ensure(self.conn)
        self.conn.commit()
        self.bot = SimpleNamespace(edit_message_text=AsyncMock(return_value=True))
        tree = ast.parse((ROOT / "bot.py").read_text())
        node = copy.deepcopy(next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == NAME))
        env = dict(prefs=prefs, time=time, db=SimpleNamespace(conn=self.conn), Bot=object, Message=FakeMessage)
        for error in ("TelegramBadRequest", "TelegramForbiddenError", "TelegramNetworkError",
                      "TelegramRetryAfter", "TelegramServerError"):
            env[error] = TelegramRejection
        exec(compile(ast.Module(body=[node],type_ignores=[]), "bot.py", "exec"), env)
        self.apply = env[NAME]

    def message(self, **updates):
        fields = dict(from_user=SimpleNamespace(id=12,is_bot=False), text="Привет, спасибо!",
                      business_connection_id="syn-business", chat=SimpleNamespace(type="private",id=50),
                      sender_business_bot=None, entities=None, forward_origin=None, via_bot=None,
                      reply_markup=None, has_protected_content=False,
                      date=datetime.now(timezone.utc), message_id=4)
        return FakeMessage(**{**fields, **updates})

    async def test_old_preview_is_not_consent_and_real_setting_edits_in_place(self):
        prefs.save(self.conn, 12, "style", "funny")
        msg = self.message()
        self.assertIs(await self.apply(self.bot,msg,12),msg)
        self.bot.edit_message_text.assert_not_called()
        prefs.save(self.conn,12,"outgoing_style","funny")
        expected = prefs.stylize(msg.text,"funny")
        self.assertNotEqual(msg.text,expected)
        self.assertEqual((await self.apply(self.bot,msg,12)).text,expected)
        self.bot.edit_message_text.assert_awaited_once_with(business_connection_id="syn-business",
            chat_id=50,message_id=4,text=expected,parse_mode=None)
        prefs.save(self.conn,12,"outgoing_style","natural")
        self.assertIs(await self.apply(self.bot,msg,12),msg)
        self.assertEqual(self.bot.edit_message_text.await_count,1)

    async def test_raw_style_requires_separate_opt_in(self):
        msg = self.message(text="Бро, это имба!")
        prefs.save(self.conn, 12, "outgoing_style", "bold")
        plain = (await self.apply(self.bot, msg, 12)).text
        content=plain.casefold()
        for mark in prefs.INLINE["bold"]:
            content=content.replace(" "+mark+" "," ")
        self.assertIn(msg.text.casefold(), content)
        self.assertNotRegex(plain.casefold(), r"бля[дт]?")
        prefs.save(self.conn, 12, "outgoing_style", "bold_raw")
        raw = (await self.apply(self.bot, msg, 12)).text
        self.assertTrue(raw.endswith(msg.text))
        self.assertRegex(raw, r"^Бля(?:дь|ть)?, ")

    async def test_no_bot_messages_commands_forwarded_formatted_or_foreign_messages(self):
        prefs.save(self.conn,12,"outgoing_style","funny")
        for update in ({"text":None},{"text":" .time "},{"text":"/start"},{"text":"!command"},
                       {"entities":[object()]},{"forward_origin":object()},{"sender_business_bot":object()},
                       {"via_bot":object()},{"reply_markup":object()},{"has_protected_content":True},
                       {"from_user":SimpleNamespace(id=13,is_bot=False)},
                       {"chat":SimpleNamespace(id=56,type="group")},
                       {"chat":SimpleNamespace(id=12,type="private")},
                       {"date":datetime.fromtimestamp(time.time()-60, timezone.utc)}):
            msg = self.message(**update)
            self.assertIs(await self.apply(self.bot,msg,12),msg,update)
        self.bot.edit_message_text.assert_not_called()

    async def test_read_only_chat_keeps_original_without_resend(self):
        prefs.save(self.conn,12,"outgoing_style","funny")
        self.bot.edit_message_text.side_effect=TelegramRejection()
        msg=self.message()
        self.assertIs(await self.apply(self.bot,msg,12),msg)
        self.assertEqual(self.bot.edit_message_text.await_count,1)

    async def test_words_stay_the_same_in_plain_outgoing_text(self):
        prefs.save(self.conn, 12, "outgoing_style", "funny")
        msg = self.message(text="Смешное")
        result = await self.apply(self.bot, msg, 12)
        self.assertIn("смЕшНоЕ", result.text)
        self.bot.edit_message_text.assert_awaited_once()
