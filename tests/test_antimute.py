"""Exercise the real anti-mute functions without importing or starting the live bot."""

import ast
import asyncio
import copy
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


BOT_PATH = Path(__file__).resolve().parents[1] / "bot.py"
TREE = ast.parse(BOT_PATH.read_text())
OWNER = 101
CHAT = 202
CONNECTION = "business-connection-1"
ORIGINAL = 41
RESTORED = 901
SEND_METHODS = (
    "send_message", "send_photo", "send_voice", "send_video", "send_video_note",
    "send_audio", "send_document", "send_animation", "send_sticker",
)


def make_message(message_id=ORIGINAL, *, sender=OWNER, text="Исходное сообщение", **changes):
    values = dict(
        message_id=message_id, business_connection_id=CONNECTION,
        from_user=SimpleNamespace(id=sender, username="owner", full_name="Owner"),
        sender_business_bot=None, chat=SimpleNamespace(id=CHAT), date=None,
        reply_to_message=None,
        text=text, entities=None, caption=None, caption_entities=None,
        photo=[], video=None, voice=None, video_note=None, audio=None,
        document=None, sticker=None, animation=None,
    )
    values.update(changes)
    return SimpleNamespace(**values)


class State:
    """Only state queried by the extracted handlers; no SQLite or network access."""

    def __init__(self):
        self.connections = {CONNECTION: {"user_id": OWNER, "is_connected": 1}}
        self.plus_users = {OWNER}
        self.enabled = {(OWNER, CHAT)}
        self.muted = set()
        self.mark_chat_deleted = Mock()
        self.mark_chat_edited = Mock()
        self.pop_cached_message = Mock(return_value=None)

    def get_user_by_connection(self, bc_id):
        return self.connections.get(bc_id)

    def has_plus(self, owner_id):
        return owner_id in self.plus_users

    def is_antimute_enabled(self, owner_id, chat_id):
        return (owner_id, chat_id) in self.enabled

    def toggle_antimute(self, owner_id, chat_id):
        key = (owner_id, chat_id)
        if key in self.enabled:
            self.enabled.remove(key)
            return False
        self.enabled.add(key)
        return True

    def get_mute(self, owner_id, chat_id):
        return {"active": True} if (owner_id, chat_id) in self.muted else None


def make_fixture(*extra):
    names = {
        "ANTIMUTE_CACHE", "ANTIMUTE_HANDLED_IDS", "ANTIMUTE_SESSIONS",
        "ANTIMUTE_WINDOW_SEC", "ANTIMUTE_HANDLED_TTL", "extract_message_payload",
        "partner_muted_owner", "_prune_antimute_cache", "_reset_antimute_session",
        "_antimute_is_current", "_cache_antimute_message", "_update_antimute_message",
        "_take_antimute_message", "_antimute_redeliver", "on_deleted_business_messages",
        "on_edited_business_message",
    } | set(extra)
    nodes, found = [], set()
    for original in TREE.body:
        if isinstance(original, (ast.FunctionDef, ast.AsyncFunctionDef)) and original.name in names:
            node = copy.deepcopy(original)
            node.decorator_list = []
            nodes.append(node)
            found.add(node.name)
        elif isinstance(original, ast.AnnAssign) and isinstance(original.target, ast.Name) and original.target.id in names:
            node = copy.deepcopy(original)
            nodes.append(node)
            found.add(node.target.id)
        elif isinstance(original, ast.Assign):
            assigned = {t.id for t in original.targets if isinstance(t, ast.Name)} & names
            if assigned:
                nodes.append(copy.deepcopy(original))
                found.update(assigned)
    if found != names:
        raise AssertionError(f"Missing anti-mute declarations: {sorted(names - found)}")
    clock = SimpleNamespace(now=1_000.0)
    db = State()
    tasks = []

    def create_task(coro):
        task = asyncio.create_task(coro)
        tasks.append(task)
        return task

    async_api = SimpleNamespace(sleep=AsyncMock(), create_task=create_task)
    namespace = {
        "ADMIN_ID": 999,
        "time": SimpleNamespace(time=lambda: clock.now),
        "asyncio": async_api, "db": db, "logger": Mock(), "suppress": suppress, "re": re,
        "is_self_deleted": lambda *args: False,
    }
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    module = ast.fix_missing_locations(ast.Module(body=[future] + nodes, type_ignores=[]))
    exec(compile(module, str(BOT_PATH), "exec"), namespace)
    bot = SimpleNamespace(**{
        name: AsyncMock(return_value=make_message(RESTORED)) for name in SEND_METHODS
    })
    return SimpleNamespace(ns=namespace, db=db, clock=clock, async_api=async_api, bot=bot, tasks=tasks)


class AntiMuteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f = make_fixture()

    async def asyncTearDown(self):
        for task in self.f.tasks:
            if not task.done():
                task.cancel()
        if self.f.tasks:
            await asyncio.gather(*self.f.tasks, return_exceptions=True)

    def cache(self, message=None, *, connection=CONNECTION, chat=CHAT):
        self.f.ns["_cache_antimute_message"](message or make_message(), OWNER, connection, chat)

    def take(self, message=None):
        self.cache(message)
        item = self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER)
        self.assertIsNotNone(item)
        return item

    def assert_no_send(self):
        for name in SEND_METHODS:
            getattr(self.f.bot, name).assert_not_awaited()

    def test_only_original_owner_messages_are_cached(self):
        for message in (
            make_message(sender=CHAT),
            make_message(from_user=None),
            make_message(sender_business_bot=SimpleNamespace(id=999)),
            make_message(text=None),
        ):
            with self.subTest(message=message):
                self.cache(message)
                self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})

    def test_same_message_id_in_other_chat_or_connection_is_independent(self):
        other_chat, other_connection = CHAT + 1, CONNECTION + "-other"
        self.f.db.enabled.add((OWNER, other_chat))
        self.f.db.connections[other_connection] = {"user_id": OWNER, "is_connected": 1}
        for connection, chat in ((CONNECTION, CHAT), (CONNECTION, other_chat), (other_connection, CHAT)):
            self.cache(make_message(text=f"{connection}/{chat}"), connection=connection, chat=chat)
        for connection, chat in ((CONNECTION, CHAT), (CONNECTION, other_chat), (other_connection, CHAT)):
            item = self.f.ns["_take_antimute_message"](connection, chat, ORIGINAL, OWNER)
            self.assertEqual(item["text"], f"{connection}/{chat}")
        self.assertEqual(len(self.f.ns["ANTIMUTE_HANDLED_IDS"]), 3)

    def test_duplicate_delivery_cannot_extend_or_reopen_original_window(self):
        self.cache()
        key = (CONNECTION, CHAT, ORIGINAL)
        original_ts = self.f.ns["ANTIMUTE_CACHE"][key]["ts"]
        self.f.clock.now += 10
        self.cache(make_message(text="Повтор события"))
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"][key]["ts"], original_ts)
        self.f.clock.now += 6
        self.cache()
        self.assertNotIn(key, self.f.ns["ANTIMUTE_CACHE"])
        self.assertIsNone(self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER))

    def test_delayed_update_stays_expired_after_memory_was_cleared(self):
        message = make_message(date=datetime.fromtimestamp(self.f.clock.now - 16, timezone.utc))
        self.f.ns["ANTIMUTE_CACHE"].clear()
        self.f.ns["ANTIMUTE_HANDLED_IDS"].clear()
        self.cache(message)
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
        self.assertIsNone(self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER))

    async def test_duplicate_deletion_events_and_deleted_restore_send_only_once(self):
        self.cache()
        event = SimpleNamespace(business_connection_id=CONNECTION, chat=SimpleNamespace(id=CHAT),
                                message_ids=[ORIGINAL, ORIGINAL])
        await self.f.ns["on_deleted_business_messages"](event, self.f.bot)
        await self.f.ns["on_deleted_business_messages"](event, self.f.bot)
        self.assertEqual(len(self.f.tasks), 1)
        await asyncio.gather(*self.f.tasks)
        self.f.bot.send_message.assert_awaited_once()
        self.assertIn((CONNECTION, CHAT, ORIGINAL), self.f.ns["ANTIMUTE_HANDLED_IDS"])
        self.assertIn((CONNECTION, CHAT, RESTORED), self.f.ns["ANTIMUTE_HANDLED_IDS"])
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
        event.message_ids = [RESTORED]
        await self.f.ns["on_deleted_business_messages"](event, self.f.bot)
        self.assertEqual(len(self.f.tasks), 1)
        self.f.bot.send_message.assert_awaited_once()

    async def test_business_bot_echo_before_api_response_never_starts_restore_chain(self):
        item = self.take()

        async def send_with_early_echo(**kwargs):
            self.cache(make_message(RESTORED, sender_business_bot=SimpleNamespace(id=999)))
            self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
            return make_message(RESTORED)

        self.f.bot.send_message.side_effect = send_with_early_echo
        await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
        # A late duplicate is rejected by ID even if its bot attribution is absent.
        self.cache(make_message(RESTORED))
        self.cache(make_message())
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
        self.assertIsNone(self.f.ns["_take_antimute_message"](CONNECTION, CHAT, RESTORED, OWNER))
        self.f.bot.send_message.assert_awaited_once()

    async def test_concurrent_redeliver_of_same_item_claims_before_first_await(self):
        item = self.take()
        sleeping, release = asyncio.Event(), asyncio.Event()

        async def pause(seconds):
            self.assertEqual(seconds, 0.2)
            sleeping.set()
            await release.wait()

        self.f.async_api.sleep.side_effect = pause
        task = self.f.async_api.create_task(self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item))
        await sleeping.wait()
        await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
        self.assert_no_send()
        release.set()
        await task
        self.f.bot.send_message.assert_awaited_once()
        self.f.async_api.sleep.assert_awaited_once_with(0.2)

    async def test_disable_then_reenable_invalidates_already_pending_item(self):
        item = self.take()

        async def toggle_during_wait(seconds):
            self.f.db.enabled.remove((OWNER, CHAT))
            self.f.ns["_reset_antimute_session"](OWNER, CHAT)
            self.f.db.enabled.add((OWNER, CHAT))
            self.f.ns["_reset_antimute_session"](OWNER, CHAT)

        self.f.async_api.sleep.side_effect = toggle_during_wait
        await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
        self.assert_no_send()
        self.assertFalse(self.f.ns["_antimute_is_current"](CONNECTION, item))
        self.cache(make_message(ORIGINAL + 1, text="Новое сообщение после включения"))
        self.assertIn((CONNECTION, CHAT, ORIGINAL + 1), self.f.ns["ANTIMUTE_CACHE"])

    async def test_disable_command_cancels_pending_restore_before_command_deletion_finishes(self):
        self.f = make_fixture(
            "on_business_message", "FREE_EFFECT_ALIASES", "PACK_ALIASES",
            "KNOWN_OWNER_CMDS", "FREE_ALIASES", "_KNOWN_CMD_SET", "DL_ALIASES",
            "_CORE_PLUS_CMDS", "normalize_dot_command", "split_owner_command", "is_plus_command",
        )
        self.f.ns.update(mark_self_deleted=Mock(), send_temp_business_notice=AsyncMock())
        item = self.take()
        sleeping, release_restore = asyncio.Event(), asyncio.Event()
        deleting_command, release_delete = asyncio.Event(), asyncio.Event()

        async def hold_restore(seconds):
            sleeping.set()
            await release_restore.wait()

        async def hold_command_deletion(**kwargs):
            deleting_command.set()
            await release_delete.wait()

        self.f.async_api.sleep.side_effect = hold_restore
        self.f.bot.delete_business_messages = AsyncMock(side_effect=hold_command_deletion)
        restore_task = self.f.async_api.create_task(
            self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
        )
        await asyncio.wait_for(sleeping.wait(), timeout=1)
        command = make_message(ORIGINAL + 1, text=".antimute")
        command_task = self.f.async_api.create_task(self.f.ns["on_business_message"](command, self.f.bot))
        await asyncio.wait_for(deleting_command.wait(), timeout=1)
        # The delete API is deliberately still blocked: local disable must already apply.
        self.assertFalse(self.f.db.is_antimute_enabled(OWNER, CHAT))
        self.assertNotEqual(item["session"], self.f.ns["ANTIMUTE_SESSIONS"][(OWNER, CHAT)])
        release_restore.set()
        await restore_task
        self.assertFalse(command_task.done())
        self.assert_no_send()
        release_delete.set()
        await command_task
        await asyncio.gather(*self.f.tasks)
        self.assert_no_send()

    async def test_every_authorization_and_age_guard_is_rechecked_after_wait(self):
        def db_unavailable(*args):
            raise RuntimeError("synthetic database failure")

        changes = {
            "disabled": lambda f: f.db.enabled.clear(),
            "plus_expired": lambda f: f.db.plus_users.clear(),
            "connection_disconnected": lambda f: f.db.connections.clear(),
            "connection_changed_owner": lambda f: f.db.connections.update({CONNECTION: {"user_id": OWNER + 1}}),
            "partner_mute": lambda f: f.db.muted.add((CHAT, OWNER)),
            "window_expired": lambda f: setattr(f.clock, "now", f.clock.now + 16),
            "database_unavailable": lambda f: setattr(f.db, "get_user_by_connection", db_unavailable),
            "mute_status_unavailable": lambda f: setattr(f.db, "get_mute", db_unavailable),
        }
        for name, change in changes.items():
            with self.subTest(change=name):
                self.f = make_fixture()
                item = self.take()

                async def change_during_wait(seconds):
                    change(self.f)

                self.f.async_api.sleep.side_effect = change_during_wait
                await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
                self.f.async_api.sleep.assert_awaited_once_with(0.2)
                self.assert_no_send()

    async def test_text_and_utf16_entities_are_preserved_exactly(self):
        text = "😀 <b>& текст\n𐐷 конец"
        entity = SimpleNamespace(type="bold", offset=3, length=4)
        for entities in ([entity], None):
            with self.subTest(formatted=bool(entities)):
                self.f = make_fixture()
                item = self.take(make_message(text=text, entities=entities))
                await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
                sent = self.f.bot.send_message.await_args.kwargs
                self.assertEqual(sent["text"], text)
                self.assertEqual(sent["parse_mode"], None)
                self.assertEqual(sent["entities"], entities)
                self.assertEqual(sent["chat_id"], CHAT)
                self.assertEqual(sent["business_connection_id"], CONNECTION)
                if entities:
                    self.assertIs(sent["entities"][0], entity)
                    self.assertEqual((entity.offset, entity.length), (3, 4))

    async def test_media_reuses_original_file_and_caption_entities_without_extra_messages(self):
        caption = "📷 <raw> & подпись"
        entity = SimpleNamespace(type="italic", offset=3, length=5)
        for media in ("photo", "voice", "video", "audio", "document", "animation", "video_note", "sticker"):
            with self.subTest(media=media):
                self.f = make_fixture()
                file = SimpleNamespace(file_id=f"telegram-file-{media}", emoji="🙂")
                fields = {media: [file] if media == "photo" else file}
                item = self.take(make_message(text=None, caption=caption, caption_entities=[entity], **fields))
                await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
                method = getattr(self.f.bot, f"send_{media}")
                method.assert_awaited_once()
                sent = method.await_args.kwargs
                self.assertEqual(sent[media], file.file_id)
                if media not in ("sticker", "video_note"):
                    self.assertEqual(sent["caption"], caption)
                    self.assertEqual(sent["parse_mode"], None)
                    self.assertEqual(sent["caption_entities"], [entity])
                    self.assertIs(sent["caption_entities"][0], entity)
                else:
                    self.assertNotIn("caption", sent)
                self.assertEqual(sum(getattr(self.f.bot, n).await_count for n in SEND_METHODS), 1)
                self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})

    async def test_edit_handler_restores_latest_body_without_extending_window(self):
        self.cache()
        key = (CONNECTION, CHAT, ORIGINAL)
        old_ts = self.f.ns["ANTIMUTE_CACHE"][key]["ts"]
        old_session = self.f.ns["ANTIMUTE_CACHE"][key]["session"]
        self.f.clock.now += 7
        entity = SimpleNamespace(type="bold", offset=0, length=5)
        edited = make_message(text="Новый текст & <буквально>", entities=[entity])
        await self.f.ns["on_edited_business_message"](edited, self.f.bot)
        item = self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER)
        self.assertEqual((item["ts"], item["session"]), (old_ts, old_session))
        await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
        self.assertEqual(self.f.bot.send_message.await_args.kwargs["text"], edited.text)
        self.assertEqual(self.f.bot.send_message.await_args.kwargs["entities"], [entity])
        await self.f.ns["on_edited_business_message"](edited, self.f.bot)
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})

    async def test_edit_replaces_media_file_but_cannot_revive_expired_original(self):
        self.cache(make_message(text=None, photo=[SimpleNamespace(file_id="old-photo")], caption="Старая подпись"))
        self.f.clock.now += 5
        edited = make_message(text=None, photo=[SimpleNamespace(file_id="new-photo")], caption="Новая подпись")
        await self.f.ns["on_edited_business_message"](edited, self.f.bot)
        item = self.f.ns["ANTIMUTE_CACHE"][(CONNECTION, CHAT, ORIGINAL)]
        self.assertEqual((item["file_id"], item["text"], item["ts"]), ("new-photo", "Новая подпись", 1_000.0))
        self.f.clock.now += 11
        await self.f.ns["on_edited_business_message"](edited, self.f.bot)
        self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
        self.assertIsNone(self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER))

    async def test_timeout_forbidden_retry_after_and_other_send_errors_never_retry(self):
        class TelegramForbiddenError(Exception):
            pass

        class TelegramRetryAfter(Exception):
            retry_after = 60

        for error in (TimeoutError("response lost"), ConnectionError("connection lost"),
                      TelegramForbiddenError("forbidden"), TelegramRetryAfter("flood limit"),
                      RuntimeError("send failed")):
            with self.subTest(error=type(error).__name__):
                self.f = make_fixture()
                item = self.take()
                self.f.bot.send_message.side_effect = error
                await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
                await self.f.ns["_antimute_redeliver"](self.f.bot, CONNECTION, item)
                self.f.bot.send_message.assert_awaited_once()
                self.f.async_api.sleep.assert_awaited_once_with(0.2)
                self.assertEqual(self.f.ns["ANTIMUTE_CACHE"], {})
                self.assertIsNone(self.f.ns["_take_antimute_message"](CONNECTION, CHAT, ORIGINAL, OWNER))


if __name__ == "__main__":
    unittest.main()
