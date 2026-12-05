"""Exercise production mute handlers and SQLite state without a bot token or Telegram calls."""

import ast
import asyncio
import base64
from contextlib import suppress
import copy
import logging
from pathlib import Path
import secrets
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from unittest.mock import AsyncMock

import daruv_storage as storage
from test_command_catalog import load_definitions


ROOT = Path(__file__).resolve().parents[1]
TREE = ast.parse((ROOT / "bot.py").read_text())
NOW = 1_800_000_000


class BadRequest(Exception):
    pass


class Forbidden(Exception):
    pass


class NetworkError(Exception):
    pass


class ServerError(Exception):
    pass


class EntityTooLarge(NetworkError):
    pass


class RetryAfter(Exception):
    def __init__(self, seconds):
        self.retry_after = seconds


def load_mute_code(paths, clock):
    namespace = load_definitions(
        "mark_self_deleted", "is_self_deleted", "parse_duration", "send_mute_card", "_mute_is_hard",
        "cancel_mute_operations", "_mute_revision_is_current", "_delete_for_active_mute",
        "hard_delete_business_message", "check_delete_rights", "_mute_owner_notice", "_discard_mute_notice",
        "on_business_message", "on_edited_business_message", "cb_inline_unmute", "cmd_emergency_unmuteall",
        "MUTE_DELETE_ATTEMPTS", "MUTE_RETRY_WAIT_LIMIT", "MUTE_DELETE_RECENT_TTL", "MUTE_DELETE_TASKS",
        "MUTE_DELETE_RECENT", "MUTE_COMMANDS", "SELF_DELETED_IDS",
    )
    namespace.update(
        STORAGE=paths, ALLOW_NEW_DATABASE=True, connect_database=storage.connect_database,
        mark_database_ready=storage.mark_database_ready,
        time=SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0]),
        sqlite3=sqlite3, secrets=secrets, base64=base64, suppress=suppress,
        ADMIN_ID=8716189150, logger=logging.getLogger("mute-test"),
        TelegramBadRequest=BadRequest, TelegramForbiddenError=Forbidden,
        TelegramRetryAfter=RetryAfter, TelegramNetworkError=NetworkError, TelegramServerError=ServerError,
        TelegramEntityTooLarge=EntityTooLarge,
        InlineKeyboardMarkup=lambda **kw: kw, styled_btn=lambda text, **kw: {"text": text, **kw},
        BufferedInputFile=lambda data, filename: SimpleNamespace(data=data, filename=filename),
        MUTE_CARD_JPG_B64=base64.b64encode(b"offline-test-image").decode(), _MUTE_CARD_FILE_ID=None,
        extract_message_payload=lambda m: ("text", m.text or "", None),
    )
    database = copy.deepcopy(next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "Database"))
    module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), database],
                        type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(ROOT / "bot.py"), "exec"), namespace)
    return namespace


class MuteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = storage.resolve_storage_paths(project_dir=ROOT, environ={"DATA_DIR": self.temp.name})
        storage.prepare_storage(self.paths, allow_create=True)
        self.clock = [NOW]
        self.ns = load_mute_code(self.paths, self.clock)
        self.db = self.ns["Database"]()
        self.ns["db"] = self.db
        self.addCleanup(self.db.conn.close)
        self.db.upsert_user(10, "owner", "Owner")
        self.db.set_connection(10, "business-10", True)
        self.bot = SimpleNamespace(
            delete_business_messages=AsyncMock(return_value=True), send_message=AsyncMock(),
            send_photo=AsyncMock(return_value=SimpleNamespace(message_id=99, photo=[])),
            get_business_connection=AsyncMock(return_value=SimpleNamespace(
                id="business-10", user=SimpleNamespace(id=10), is_enabled=True,
                rights=SimpleNamespace(can_delete_all_messages=True))),
        )

    async def asyncTearDown(self):
        tasks = list(self.ns["MUTE_DELETE_TASKS"].values())
        self.ns["cancel_mute_operations"]()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def set_sleep(self, implementation=None):
        sleep = AsyncMock(side_effect=implementation)
        self.ns["asyncio"] = SimpleNamespace(
            sleep=sleep, create_task=asyncio.create_task, shield=asyncio.shield,
            CancelledError=asyncio.CancelledError, TimeoutError=asyncio.TimeoutError,
        )
        return sleep

    def activate(self, until=0, notice=99):
        return self.db.set_mute(10, 20, until, notice, hard=1)

    async def delete(self, message_id=7):
        return await self.ns["hard_delete_business_message"](
            self.bot, "business-10", message_id, hard=True, owner_id=10, chat_id=20)

    def message(self, text=".mute 10m", message_id=1, sender=10):
        return SimpleNamespace(
            business_connection_id="business-10", from_user=SimpleNamespace(id=sender),
            chat=SimpleNamespace(id=20), message_id=message_id, text=text,
            reply_to_message=None,
        )

    async def command(self, text, message_id=1):
        return await self.ns["on_business_message"](self.message(text, message_id), self.bot)

    def callback(self, revision, **changes):
        values = {
            "data": f"unmute:10:20:{revision}", "from_user": SimpleNamespace(id=10),
            "message": SimpleNamespace(chat=SimpleNamespace(id=20), business_connection_id="business-10", message_id=99),
            "answer": AsyncMock(),
        }
        values.update(changes)
        return SimpleNamespace(**values)

    async def test_delete_rights_require_enabled_matching_connection_and_all_message_right(self):
        check = self.ns["check_delete_rights"]
        self.assertTrue(await check(self.bot, "business-10", 10))
        for connection in (
            SimpleNamespace(id="business-10", user=SimpleNamespace(id=10), is_enabled=False,
                            rights=SimpleNamespace(can_delete_all_messages=True)),
            SimpleNamespace(id="business-10", user=SimpleNamespace(id=30), is_enabled=True,
                            rights=SimpleNamespace(can_delete_all_messages=True)),
            SimpleNamespace(id="another-connection", user=SimpleNamespace(id=10), is_enabled=True,
                            rights=SimpleNamespace(can_delete_all_messages=True)),
            SimpleNamespace(id="business-10", user=SimpleNamespace(id=10), is_enabled=True,
                            rights=SimpleNamespace(can_delete_all_messages=False, can_delete_sent_messages=True)),
        ):
            self.bot.get_business_connection.return_value = connection
            self.assertFalse(await check(self.bot, "business-10", 10))
        self.bot.get_business_connection.side_effect = TimeoutError()
        self.assertIsNone(await check(self.bot, "business-10", 10))

    async def test_permanent_rejection_is_not_success_or_retried(self):
        sleep = self.set_sleep()
        for error in (Forbidden(), BadRequest("Bad Request: message to delete can't be deleted"),
                      BadRequest("Bad Request: not enough rights to delete messages"),
                      BadRequest("Bad Request: MESSAGE_ID_INVALID"), EntityTooLarge("Request Entity Too Large")):
            self.activate()
            self.bot.delete_business_messages.reset_mock()
            self.bot.delete_business_messages.side_effect = error
            self.assertFalse(await self.delete())
            self.assertFalse(await self.delete())  # Repeat delivery of the same event.
            self.assertEqual(self.bot.delete_business_messages.await_count, 1)
            self.assertFalse(self.ns["is_self_deleted"]("business-10", 7))
        sleep.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()

    async def test_explicit_missing_message_is_success(self):
        self.activate()
        self.bot.delete_business_messages.side_effect = BadRequest("Bad Request: message to delete not found")
        self.assertTrue(await self.delete())
        self.assertEqual(self.bot.delete_business_messages.await_count, 1)

    async def test_transient_failures_are_bounded_to_three_without_sweeper(self):
        self.activate()
        sleep = self.set_sleep()
        self.bot.delete_business_messages.side_effect = NetworkError("timeout")
        self.assertFalse(await self.delete())
        self.assertEqual(self.bot.delete_business_messages.await_count, 3)
        self.assertEqual([c.args[0] for c in sleep.await_args_list], [0.4, 0.8])
        self.assertFalse(self.ns["MUTE_DELETE_TASKS"])
        self.assertFalse(await self.delete())
        self.assertEqual(self.bot.delete_business_messages.await_count, 3)
        self.assertNotIn("_hard_delete_sweeper", {n.name for n in TREE.body if isinstance(n, ast.AsyncFunctionDef)})

    async def test_retry_after_is_respected_in_full_or_stopped(self):
        self.activate()
        sleep = self.set_sleep()
        self.bot.delete_business_messages.side_effect = [RetryAfter(12), True]
        self.assertTrue(await self.delete())
        sleep.assert_awaited_once_with(12.2)
        self.activate()
        sleep.reset_mock()
        self.bot.delete_business_messages.reset_mock()
        self.bot.delete_business_messages.side_effect = RetryAfter(60)
        self.assertFalse(await self.delete())
        self.assertEqual(self.bot.delete_business_messages.await_count, 1)
        sleep.assert_not_awaited()

    async def test_concurrent_duplicate_updates_share_one_request(self):
        self.activate()
        entered, release = asyncio.Event(), asyncio.Event()
        async def pending(**kwargs):
            entered.set()
            await release.wait()
            return True
        self.bot.delete_business_messages.side_effect = pending
        first = asyncio.create_task(self.delete())
        await entered.wait()
        second = asyncio.create_task(self.delete())
        await asyncio.sleep(0)
        release.set()
        self.assertEqual(await asyncio.gather(first, second), [True, True])
        self.assertTrue(await self.delete())
        self.assertEqual(self.bot.delete_business_messages.await_count, 1)

    async def test_expiry_unmute_or_disconnect_during_wait_prevents_next_delete(self):
        for change in ("expire", "unmute", "disconnect", "new_mute"):
            with self.subTest(change=change):
                self.clock[0] = NOW
                self.db.set_connection(10, "business-10", True)
                self.activate(until=NOW + 1)
                self.bot.delete_business_messages.reset_mock()
                self.bot.delete_business_messages.side_effect = [NetworkError(), True]
                async def changed(_delay):
                    if change == "expire": self.clock[0] += 2
                    elif change == "unmute": self.db.remove_mute(10, 20)
                    elif change == "disconnect": self.db.set_connection(10, None, False)
                    else: self.activate()
                self.set_sleep(changed)
                self.assertFalse(await self.delete())
                self.assertEqual(self.bot.delete_business_messages.await_count, 1)

    async def test_manual_unmute_cancels_waiting_delete_job(self):
        self.activate()
        waiting, release = asyncio.Event(), asyncio.Event()
        async def sleep(_delay):
            waiting.set()
            await release.wait()
        self.set_sleep(sleep)
        self.bot.delete_business_messages.side_effect = NetworkError()
        task = asyncio.create_task(self.delete())
        await waiting.wait()
        self.ns["cancel_mute_operations"](10, 20)
        self.db.remove_mute(10, 20)
        self.assertFalse(await task)
        self.assertEqual(self.bot.delete_business_messages.await_count, 1)

    async def test_card_completion_does_not_resurrect_unmuted_chat(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def pending_card(*args):
            entered.set()
            await release.wait()
            return SimpleNamespace(message_id=99)
        self.ns["send_mute_card"] = pending_card
        mute_task = asyncio.create_task(self.command(".mute 10m"))
        await entered.wait()
        self.assertIsNotNone(self.db.get_mute(10, 20))
        await self.command(".unmute", 2)
        release.set()
        await mute_task
        self.assertIsNone(self.db.get_mute(10, 20))
        self.assertIn(99, [mid for call in self.bot.delete_business_messages.await_args_list for mid in call.kwargs["message_ids"]])
        self.assertTrue(all(call.kwargs["chat_id"] == 10 for call in self.bot.send_message.await_args_list))

    async def test_unmute_cancels_activation_while_rights_check_is_pending(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def rights(*args):
            entered.set()
            await release.wait()
            return True
        self.ns["check_delete_rights"] = rights
        self.ns["send_mute_card"] = AsyncMock(return_value=SimpleNamespace(message_id=99))
        task = asyncio.create_task(self.command(".mute 10m"))
        await entered.wait()
        await self.command(".unmute", 2)
        release.set()
        await task
        self.assertIsNone(self.db.get_mute(10, 20))
        self.ns["send_mute_card"].assert_not_awaited()

    async def test_invalid_duration_does_not_turn_into_permanent_mute(self):
        old_revision = self.activate(until=NOW + 600)
        for text in (".mute tomorrow", ".mute 0m", ".mute 1000000000000000d"):
            await self.command(text)
            self.assertEqual(self.db.get_mute(10, 20)["revision"], old_revision)
        self.bot.send_photo.assert_not_awaited()
        self.assertTrue(all(call.kwargs["chat_id"] == 10 for call in self.bot.send_message.await_args_list))

    async def test_failed_rights_check_has_only_private_feedback_and_no_mute_card(self):
        self.bot.get_business_connection.side_effect = TimeoutError()
        await self.command(".mute 10m")
        self.assertIsNone(self.db.get_mute(10, 20))
        self.bot.send_photo.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.kwargs["chat_id"], 10)

    async def test_callback_requires_owner_and_current_card_in_matching_chat(self):
        revision = self.activate()
        invalid = [
            {"from_user": SimpleNamespace(id=20)},
            {"from_user": SimpleNamespace(id=self.ns["ADMIN_ID"])},
            {"data": "unmute:10:20:stale-revision"},
            {"data": "unmute:bad:data"},
            {"message": SimpleNamespace(chat=SimpleNamespace(id=30), business_connection_id="business-10", message_id=99)},
            {"message": SimpleNamespace(chat=SimpleNamespace(id=20), business_connection_id="other", message_id=99)},
            {"message": SimpleNamespace(chat=SimpleNamespace(id=20), business_connection_id="business-10", message_id=98)},
        ]
        for changes in invalid:
            callback = self.callback(revision, **changes)
            await self.ns["cb_inline_unmute"](callback, self.bot)
            self.assertEqual(self.db.get_mute(10, 20)["revision"], revision)
        self.bot.delete_business_messages.assert_not_awaited()
        await self.ns["cb_inline_unmute"](self.callback(revision), self.bot)
        self.assertIsNone(self.db.get_mute(10, 20))

    async def test_legacy_callback_still_works_for_exact_active_notice(self):
        revision = self.activate()
        callback = self.callback(revision, data="unmute:10:20")
        await self.ns["cb_inline_unmute"](callback, self.bot)
        self.assertIsNone(self.db.get_mute(10, 20))
        callback.answer.assert_awaited_once_with("Мут снят.")

    async def test_incoming_and_edited_failure_does_not_spam_owner_or_chat(self):
        self.activate()
        self.bot.delete_business_messages.side_effect = Forbidden()
        message = self.message("hello", message_id=7, sender=20)
        await self.ns["on_business_message"](message, self.bot)
        await self.ns["on_edited_business_message"](message, self.bot)
        self.assertEqual(self.bot.delete_business_messages.await_count, 1)
        self.bot.send_message.assert_not_awaited()

    async def test_card_timeout_does_not_send_fallback_duplicates(self):
        self.bot.send_photo.side_effect = TimeoutError("response lost after acceptance")
        with self.assertRaises(TimeoutError):
            await self.ns["send_mute_card"](self.bot, "business-10", 20, "caption", {})
        self.bot.send_photo.assert_awaited_once()
        self.bot.send_message.assert_not_awaited()

    async def test_self_deletion_marker_expires_and_is_idempotent_for_duplicate_event(self):
        self.ns["mark_self_deleted"]("business-10", 7)
        self.assertTrue(self.ns["is_self_deleted"]("business-10", 7))
        self.assertTrue(self.ns["is_self_deleted"]("business-10", 7))
        self.clock[0] += 121
        self.assertFalse(self.ns["is_self_deleted"]("business-10", 7))

    async def test_notice_update_cannot_recreate_or_overwrite_a_different_mute(self):
        revision = self.activate()
        self.db.remove_mute(10, 20)
        self.assertFalse(self.db.update_mute_notice(10, 20, revision, 100))
        new_revision = self.activate(notice=101)
        self.assertFalse(self.db.update_mute_notice(10, 20, revision, 100))
        self.assertEqual(self.db.get_mute(10, 20)["notice_msg_id"], 101)
        self.assertTrue(self.db.update_mute_notice(10, 20, new_revision, 102))

    async def test_migration_preserves_existing_mute_and_notice(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE users(user_id INTEGER PRIMARY KEY);
            CREATE TABLE mutes(owner_id INTEGER,chat_id INTEGER,until_ts INTEGER,notice_msg_id INTEGER,hard INTEGER);
            INSERT INTO mutes VALUES(10,20,1800000600,99,1);
        """)
        legacy = self.ns["Database"].__new__(self.ns["Database"])
        legacy.conn = conn
        legacy._migrate_tables()
        row = legacy.get_mute(10, 20)
        self.assertEqual((row["until_ts"], row["notice_msg_id"], row["hard"], row["revision"]), (NOW + 600, 99, 1, ""))


if __name__ == "__main__":
    unittest.main()
