"""Exercise real aiogram routing against a disposable account and offline Telegram."""
import asyncio
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

import daruv_access
import daruv_auto
import daruv_guest
import daruv_history as history
import daruv_preferences as prefs
import daruv_reminders as reminders

UID, PEER, OTHER = 45, 88, 97
DAY = 86400
NOW = 1800000000
USER = {"id": UID, "first_name": "Саша", "is_bot": False}
FRIEND = {"id": PEER, "first_name": "Ким", "is_bot": False}


def message(text="Привет", ident=1, *, incoming=True, **kw):
    return Message.model_validate({
        "message_id": ident, "date": int(time.time()),
        "chat": {"id": PEER, "type": "private", "first_name": "Ким"},
        "from": FRIEND if incoming else USER, "business_connection_id": "test",
        "text": text, **kw,
    })


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        script = Path(temp.name) / "bot.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "bot.py", script)
        spec = importlib.util.spec_from_file_location("_lifecycle_bot", script)
        cls.app = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.app
        cls.addClassCleanup(sys.modules.pop, spec.name)
        with patch.dict(os.environ, {
            "DARUV_DATA_DIR": temp.name, "DB_PATH": "daruv.db", "BACKUP_DIR": "backups",
            "DARUV_ALLOW_NEW_DATABASE": "1", "DARUV_REQUIRE_EXISTING_DB": "0", "LEGACY_DB_PATH": "",
            "DARUV_AUTO_INSTALL": "0", "BOT_TOKEN": "", "MINIAPP_URL": "", "DARUV_ADMIN_ID": "999",
        }):
            spec.loader.exec_module(cls.app)
        cls.db = cls.app.db
        cls.conn = cls.db.conn
        cls.addClassCleanup(cls.conn.close)
        assert cls.app.STORAGE.db_path.parent == Path(temp.name).resolve()

    def setUp(self):
        with self.conn:
            for table in ("users", "settings", "daruv_paused_history", "chat_log", "chat_peers",
                          "cached_messages", "deleted_messages", "daruv_auto_pending", "daruv_auto_mode",
                          "pk_scheduled", "daruv_delivery", "daruv_activity", "billing_notices",
                          "daruv_acquisition", "daruv_return_offer", "daruv_return_approval"):
                self.conn.execute(f"DELETE FROM {table}")
        self.db.upsert_user(UID, "alex", "Саша")
        self.app.PACK_COOLDOWN.clear()
        self.app.SELF_DELETED_IDS.clear()
        self.app.ANTIMUTE_CACHE.clear()
        self.app._cleanup_requests.clear()
        self.bot = AsyncMock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=99)

    def connect(self, uid=UID):
        self.db.set_connection(uid, "test", True)
        self.db.set_setting(daruv_access.access_key(uid), "1")

    async def _cleanup_prompt(self, arg="2"):
        self.connect()
        self.db.grant_plus(UID, 7)
        for mid in (101, 102, 103):
            history.store(self.conn, UID, message(ident=mid), ("text", "Hello", None))
        await self.app.on_business_message(message(".clear " + arg, 104, incoming=False), self.bot)
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        return markup.inline_keyboard[-1][0].callback_data

    async def _tap_cleanup(self, data, uid=UID):
        cb = SimpleNamespace(data=data, from_user=SimpleNamespace(id=uid),
                             message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock())
        await self.app.confirm_cleanup(cb, self.bot)
        return cb

    async def test_cleanup_confirms_only_snapshot_once_and_privately(self):
        data = await self._cleanup_prompt()
        self.assertIn("clean:yes:", data)
        self.assertEqual(self.bot.send_message.await_args.args[0], UID)
        self.assertEqual(self.bot.delete_business_messages.await_args.kwargs["message_ids"], [104])
        history.store(self.conn, UID, message(ident=106), ("text", "new", None))
        await self._tap_cleanup(data, OTHER)
        self.bot.delete_business_messages.assert_awaited_once()
        await asyncio.gather(self._tap_cleanup(data), self._tap_cleanup(data))
        self.assertEqual(self.bot.delete_business_messages.await_count, 2)
        self.assertEqual(self.bot.delete_business_messages.await_args.kwargs["message_ids"], [103, 102])
        ids = self.conn.execute("SELECT message_id FROM chat_log WHERE deleted=0 ORDER BY message_id")
        self.assertEqual([r[0] for r in ids], [101, 106])

    async def test_cleanup_never_widens_a_stale_request(self):
        data = await self._cleanup_prompt()
        replacement = await self._cleanup_prompt("1")
        self.bot.delete_business_messages.reset_mock()
        await self._tap_cleanup(data)
        await self._tap_cleanup(replacement.replace(":yes:", ":cancel:"))
        await self._tap_cleanup(replacement)
        self.bot.delete_business_messages.assert_not_awaited()
        data = await self._cleanup_prompt()
        self.bot.delete_business_messages.reset_mock()
        token, _, *rest = self.app._cleanup_requests[UID]
        self.app._cleanup_requests[UID] = (token, time.monotonic() - 3, *rest)
        await self._tap_cleanup(data)
        self.bot.delete_business_messages.assert_not_awaited()
        data = await self._cleanup_prompt()
        self.db.set_connection(UID, "other-connection", True)
        self.bot.delete_business_messages.reset_mock()
        await self._tap_cleanup(data)
        self.bot.delete_business_messages.assert_not_awaited()

    async def test_cleanup_cancels_on_privacy_change_or_failure(self):
        data = await self._cleanup_prompt()
        self.bot.delete_business_messages.reset_mock()
        prefs.save(self.conn, UID, "history", False)
        await self._tap_cleanup(data)
        self.bot.delete_business_messages.assert_not_awaited()
        prefs.save(self.conn, UID, "history", True)
        data = await self._cleanup_prompt()
        self.bot.delete_business_messages.side_effect = TimeoutError()
        result = await self._tap_cleanup(data)
        self.assertIn("не подтверждена",result.message.edit_text.await_args.args[0])
        self.assertNotIn(("test", 103), self.app.SELF_DELETED_IDS)
        self.assertEqual(self.conn.execute("SELECT SUM(deleted) FROM chat_log").fetchone()[0],0)

    def test_disconnect_cancels_only_legacy_outbound_messages(self):
        self.connect()
        with self.conn:
            self.conn.executemany("INSERT INTO pk_scheduled(owner_id,chat_id,text,run_at,kind) VALUES(?,?,?,1,?)",
                                  [(UID,PEER,"out","later"),(UID,UID,"my","remind"),(OTHER,PEER,"other","later")])
            self.conn.execute("INSERT INTO daruv_delivery(job_id,attempts,retry_at) SELECT id,1,1 FROM pk_scheduled")
        self.assertFalse(self.db.set_connection(UID, "test", True))
        self.assertEqual(self.count("pk_scheduled"),3)
        self.db.set_connection(UID, "test", False)
        self.assertEqual(self.count("pk_scheduled"),2)
        self.assertEqual(self.count("daruv_delivery"),2)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT text FROM pk_scheduled ORDER BY id")],["my","other"])

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    async def test_week_starts_once_only_after_connection(self):
        with patch("time.time", return_value=NOW):
            self.assertFalse(self.db.try_use_trial(UID))
            self.connect()
            await asyncio.gather(*(self.app.maybe_activate_trial(self.bot, UID) for _ in range(10)))
            row = self.db.get_user(UID)
            self.assertEqual(row["plus_until"], NOW + 7*DAY)
            self.assertEqual(row["plus_until"], row["trial_until"])
            self.assertTrue(self.db.has_plus(UID))
            self.assertIn("Пробный Plus", self.app.trial_card(UID))
            self.assertEqual(self.count("daruv_activity"), 1)
        with patch("time.time", return_value=NOW+7*DAY):
            self.assertFalse(self.db.has_plus(UID))
            self.assertFalse(self.db.try_use_trial(UID))
            self.assertEqual(self.app.trial_card(UID), "")
            self.assertFalse(self.app.is_plus_command(".split"))
            self.assertTrue(self.app.is_plus_command(".stt"))

    async def test_gift_before_connection_is_added_to_trial_once(self):
        for kind in ("discovery", "friend"):
            with self.subTest(kind=kind), patch("time.time", return_value=NOW):
                self.setUp()
                if kind == "discovery":
                    self.assertEqual(self.app.prefs.redeem_discovery_day(self.conn, UID, NOW), "granted")
                else:
                    self.db.upsert_user(OTHER)
                    self.assertTrue(self.db.set_referrer_if_new(OTHER, UID))
                    self.db.set_connection(OTHER, "other", True)
                    self.assertEqual(self.db.verify_referral_if_pending(OTHER), UID)
                self.assertEqual(self.db.get_user(UID)["plus_until"], NOW + DAY)
                self.assertFalse(self.db.try_use_trial(UID))
                self.connect()
                await self.app.maybe_activate_trial(self.bot, UID)
                self.assertFalse(self.db.try_use_trial(UID))
                self.assertEqual(self.db.get_user(UID)["plus_until"], NOW + 8*DAY)
                self.assertEqual(self.db.get_user(UID)["trial_until"], NOW + 7*DAY)

    async def test_shop_shows_free_week_before_prices_and_no_lifetime_upsell(self):
        def shop():
            text, markup = self.app.build_shop_screen(UID)
            return text, [b.callback_data for row in markup.inline_keyboard for b in row]
        before, actions = shop()
        self.assertIn("7 дней бесплатно", before)
        self.assertIn("Автопродления нет", before)
        self.assertEqual(actions[0], "guide:connect")
        self.assertEqual(actions[1:4], ["plan:7d", "plan:30d", "plan:unlimited"])
        self.assertIn("42%", before)
        self.db.set_plan_price("7d", 5)
        self.assertNotIn("дешевле", shop()[0])
        self.connect()
        await self.app.maybe_activate_trial(self.bot, UID)
        active, actions = shop()
        self.assertIn("Пробный Plus", active)
        self.assertNotIn("guide:connect", actions)
        self.db.grant_plus(UID, -1)
        forever, actions = shop()
        self.assertIn("бессрочный доступ", forever)
        self.assertFalse(any(x.startswith("plan:") for x in actions))
        self.assertIn("payment:history", actions)

    async def test_admin_paid_lifetime_existing_trial_not_replaced(self):
        for uid, until, used, paid in ((999, 0, 0, 0), (91, 0, 0, 17),
                                       (92, -1, 0, 0), (93, NOW+3600, 1, 0)):
            self.db.upsert_user(uid)
            with self.conn:
                self.conn.execute("UPDATE users SET is_connected=1,business_connection_id=?,"
                                  "plus_until=?, trial_used=?, stars_spent=? WHERE user_id=?",
                                  (str(uid), until, used, paid, uid))
            await self.app.maybe_activate_trial(self.bot, uid)
            self.assertEqual(self.db.get_user(uid)["plus_until"], until)

    async def test_duplicate_connection_stale_disconnect_and_renewal(self):
        event = SimpleNamespace(user=message(incoming=False).from_user, id="old", is_enabled=True)
        with patch.object(self.app, "render_screen", AsyncMock()) as render:
            await self.app.on_business_connection(event, self.bot)
            await self.app.on_business_connection(event, self.bot)
            self.assertEqual(render.await_count, 1)
            trial_until = self.db.get_user(UID)["trial_until"]
            daruv_auto.auto_queue(self.conn, UID, PEER, "old")
            event.id = "new"
            await self.app.on_business_connection(event, self.bot)
            self.assertEqual(self.count("daruv_auto_pending"), 0)
            event.id, event.is_enabled = "old", False
            await self.app.on_business_connection(event, self.bot)
            self.assertEqual(self.db.get_user(UID)["business_connection_id"], "new")
            self.assertEqual(self.db.get_user(UID)["trial_until"], trial_until)
            event.id = "new"
            await self.app.on_business_connection(event, self.bot)
            self.assertFalse(self.db.get_user(UID)["is_connected"])
            self.assertEqual(render.await_count, 3)

    async def test_no_advertising_gate_or_broken_old_keyboard(self):
        self.db.set_setting("awards:n_1604:access:45", "1")
        self.db.set_setting("awards:n_1604:access:97:notice", "1")
        daruv_access.migrate_access(self.conn)
        self.assertTrue(self.app.has_onboarding_access(UID))
        self.assertFalse(self.app.has_onboarding_access(OTHER))
        self.db.set_setting("sub_channel_id", "@example_channel")
        gate = self.app.build_sub_gate_screen(self.app.get_required_resources())
        labels = [b.text for row in gate[1].inline_keyboard for b in row]
        self.assertIn("Подписаться на канал", labels)
        self.assertIn("Попробовать на примере", labels)
        for text, kb, *_ in (gate, self.app.build_onboarding_screen(UID),
                             self.app.build_main_menu(UID), self.app.guide_screen(UID, "privacy"),
                             self.app.demo_screen("split"), self.app.build_commands_hub()):
            combined = (text + kb.model_dump_json()).lower()
            self.assertNotRegex(combined, "vpn|впн|голосова(ние|ть)|awards:|newcomers:vote")
            for row in kb.inline_keyboard:
                for button in row:
                    self.assertLessEqual(len((button.callback_data or "").encode()), 64)

    async def test_setup_changes_no_avatar(self):
        with patch.dict(os.environ, {"DARUV_PROFILE_TEXT":"1", "DARUV_GUEST":"1", "DARUV_INLINE":"1"}):
            await self.app.setup_telegram(self.bot, SimpleNamespace(can_connect_to_business=True))
        self.bot.set_my_description.assert_awaited_once()
        self.assertLessEqual(len(self.bot.set_my_short_description.await_args.kwargs["short_description"]),120)
        self.bot.set_my_profile_photo.assert_not_called()
        self.bot.remove_my_profile_photo.assert_not_called()
        self.bot.set_my_settings.assert_any_await(supports_guest_queries=True)

    async def test_paused_history_suppresses_capture_and_edits_but_keeps_auto_and_commands(self):
        self.connect()
        self.db.grant_plus(UID, 7)
        daruv_auto.save_delayed_reply(self.conn, UID, "Вечером", 5)
        await self.app.on_business_message(message(), self.bot)
        prefs.save(self.conn, UID, "history", False)
        with patch.object(self.app, "_capture_business_media_early", AsyncMock()) as capture, \
                patch.object(self.app, "auto_save_replied_media", AsyncMock()) as replies:
            await self.app.on_business_message(message("Личное", 2), self.bot)
            await self.app.on_business_message(message(None, 3, photo=[dict(file_id="p", file_unique_id="s", width=8, height=9)],
                                                       caption="Разрешаю сохранить в Daruv"), self.bot)
            self.assertEqual(self.count("daruv_auto_pending"), 1)
            await self.app.on_business_message(message("Отвечаю", 4, incoming=False, reply_to_message=message()), self.bot)
            self.assertEqual(self.count("daruv_auto_pending"), 0)
            await self.app.on_edited_business_message(message("Не записывать"), self.bot)
            await self.app.on_deleted_business_messages(SimpleNamespace(business_connection_id="test", chat=message().chat, message_ids=[1]),self.bot)
            await asyncio.sleep(0)
            capture.assert_not_awaited()
            replies.assert_not_awaited()
            self.bot.send_message.assert_not_awaited()
            await self.app.on_business_message(message(".calc 2+2", 5, incoming=False), self.bot)
            self.assertIn("<b>4</b>", self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.count("chat_log"), 1)
        self.assertEqual(self.count("deleted_messages"), 0)
        self.assertEqual(tuple(self.conn.execute("SELECT text_content,deleted,edited FROM chat_log").fetchone()), ("Привет",0,0))
        self.assertEqual(self.conn.execute("SELECT text_content FROM cached_messages").fetchone()[0],"Привет")
        prefs.save(self.conn, UID, "history", True)
        await self.app.on_business_message(message("Снова пишем",6), self.bot)
        self.assertEqual(self.count("chat_log"), 2)

    async def test_protected_messages_outgoing_and_incoming_never_saved(self):
        self.connect()
        for incoming in (True,False):
            await self.app.on_business_message(message("Защищено", 1, incoming=incoming, has_protected_content=True), self.bot)
        for table in ("cached_messages", "chat_log", "chat_peers"):
            self.assertFalse(self.count(table))

    async def test_consent_removal_and_duplicate_deletion(self):
        self.connect()
        self.db.grant_plus(UID, 7)
        photo = [dict(file_id="p", file_unique_id="s", width=8, height=9)]
        first = message(None, 1, photo=photo,caption="Разрешаю сохранить в Daruv")
        await self.app.on_business_message(first, self.bot)
        await self.app.on_business_message(first, self.bot)
        await asyncio.sleep(0)
        self.assertEqual(self.bot.send_photo.await_count, 1)
        self.bot.download.assert_not_called()
        await self.app.on_edited_business_message(message(None, 1, photo=photo,caption="Уже нет"), self.bot)
        await self.app.on_business_message(message("Старое", 2), self.bot)
        await self.app.on_edited_business_message(message("Новое", 2), self.bot)
        await self.app.on_business_message(message("Старое", 2), self.bot)
        deleted = SimpleNamespace(business_connection_id="test", chat=first.chat, message_ids=[1,2,2])
        await self.app.on_deleted_business_messages(deleted, self.bot)
        await self.app.on_deleted_business_messages(deleted, self.bot)
        self.assertEqual(self.count("deleted_messages"), 2)
        self.assertEqual(self.count("cached_messages"), 0)
        self.assertEqual([tuple(x) for x in self.conn.execute("SELECT text_content,file_id FROM deleted_messages ORDER BY id")],
                         [("Уже нет", None), ("Новое", None)])
        self.assertEqual(self.bot.send_message.await_count, 2)

    async def test_clear_confirm_is_private_single_use_owner_scoped(self):
        self.connect()
        self.db.grant_plus(UID, 7)
        history.store(self.conn, UID, message(), ("text","Один",None))
        history.store(self.conn, OTHER, message(ident=2), ("text","Два",None))
        self.db.set_setting("other", "OK")
        cb = SimpleNamespace(from_user=SimpleNamespace(id=UID), answer=AsyncMock(), data="data:clear")
        with patch.object(self.app, "render_screen", AsyncMock()) as render:
            await self.app.privacy_controls(cb, self.bot, AsyncMock())
            cb.data = render.await_args.args[3].inline_keyboard[1][0].callback_data
            self.assertEqual(self.count("chat_log"), 2)
            cb.from_user.id = OTHER
            await self.app.privacy_controls(cb, self.bot, AsyncMock())
            self.assertEqual(self.count("chat_log"), 2)
            cb.from_user.id = UID
            await self.app.privacy_controls(cb, self.bot, AsyncMock())
            self.assertFalse(prefs.history_enabled(self.conn, UID))
            self.assertTrue(self.db.has_plus(UID))
            self.assertEqual(self.db.get_setting("other"), "OK")
            self.assertEqual([row[0] for row in self.conn.execute("SELECT owner_id FROM chat_log")], [OTHER])
            prefs.save(self.conn, UID, "history", True)
            await self.app.privacy_controls(cb, self.bot, AsyncMock())
            self.assertTrue(prefs.history_enabled(self.conn, UID))
            self.assertIn("устарело", cb.answer.await_args.args[0])

    def test_retention_independent_of_traffic(self):
        for n, days in enumerate((1, 16, 65),1):
            history.store(self.conn, UID, message(ident=n), ("text","test",None), NOW-days*DAY)
        history.prune(self.conn,NOW)
        self.assertEqual(self.count("chat_log"),2)
        self.assertEqual(self.count("cached_messages"),1)
        history.prune(self.conn,NOW+61*DAY)
        self.assertEqual(self.count("chat_peers"),0)
        self.assertEqual(self.count("chat_log"),0)

    async def test_billing_batch_resumes_after_two_hundred_and_avoids_repeats(self):
        with self.conn:
            self.conn.executemany("INSERT INTO users(user_id,plus_until,trial_until) VALUES(?,?,?)",
                                  [(uid,NOW+10,NOW+10) for uid in range(1000,1241)])
        with patch("time.time",return_value=NOW):
            await self.app.billing_reminders(self.bot)
            self.bot.send_message.assert_not_called()
        with patch("time.time",return_value=NOW+11):
            for _ in range(12):
                await self.app.billing_reminders(self.bot)
        calls = self.bot.send_message.await_args_list
        self.assertEqual(len(calls),241)
        self.assertEqual(len({c.args[0] for c in calls}),241)
        for call in calls:
            self.assertIn("Пробный", call.args[1])
            self.assertIn("Ничего не списано", call.args[1])
            self.assertTrue(call.kwargs["disable_notification"])
            buttons = call.kwargs["reply_markup"].inline_keyboard
            self.assertEqual(buttons[0][0].callback_data, "cmds:base")

    async def test_retry_after_and_concurrent_renewal(self):
        with self.conn:
            self.conn.execute("UPDATE users SET plus_until=?", (NOW-1,))
        self.bot.send_message.side_effect = TelegramRetryAfter(method=SendMessage(chat_id=UID,text="x"),message="limit",retry_after=60)
        with patch("time.time",return_value=NOW):
            await self.app.billing_reminders(self.bot)
            await self.app.billing_reminders(self.bot)
            self.assertEqual(self.bot.send_message.await_count,1)
            self.assertEqual(self.count("billing_notices"),0)
        self.bot.send_message.side_effect = None
        with patch("time.time",return_value=NOW+62):
            await self.app.billing_reminders(self.bot)
            self.assertEqual(self.bot.send_message.await_count,2)
            self.assertEqual(self.count("billing_notices"),1)
            self.db.grant_plus(UID,30)
            await self.app.billing_reminders(self.bot)
            self.assertEqual(self.bot.send_message.await_count,2)

    def test_reminders_moscow_midnight_duplicate_and_per_owner_limits(self):
        from datetime import datetime
        late = int(datetime(2026,12,31,23,59,50,tzinfo=reminders.MSK).timestamp())
        at, body = reminders.parse("00:00 С Новым годом!",late)
        self.assertEqual(at, late+10)
        self.assertEqual(reminders.label(at),"01.01.2027 в 00:00 МСК")
        self.assertEqual(body,"С Новым годом!")
        for raw in ("-1h a", "0m a", "367d b", "30m", "25:00 странно", "1д " + "a"*401):
            with self.assertRaises(ValueError):
                reminders.create(self.conn, UID, raw,late)
        job, due, created = reminders.create(self.conn, UID, "30м Ок",late)
        self.assertTrue(created)
        self.assertEqual(due, late+1800)
        self.assertEqual(reminders.create(self.conn, UID, "30m Ок",late+1), (job,due,False))
        self.assertFalse(reminders.cancel(self.conn,OTHER,job))
        for i in range(1,reminders.MAX_ACTIVE):
            reminders.create(self.conn,UID,f"5m запись {i}",late)
        with self.assertRaises(ValueError):
            reminders.create(self.conn,UID,"5m переполнение",late)
        self.assertTrue(reminders.cancel(self.conn,UID,job))
        self.assertFalse(reminders.cancel(self.conn,UID,job))

    async def test_delayed_job_lease_retry_and_restart(self):
        job, due, _ = reminders.create(self.conn, UID, "1м <важно>", NOW)
        self.assertIsNone(reminders.claim_due(self.conn,due-1))
        lease = reminders.claim_due(self.conn,due)
        self.assertEqual(lease["id"],job)
        self.assertIsNone(reminders.claim_due(self.conn,due+1))
        self.bot.send_message.side_effect = TelegramRetryAfter(
            method=SendMessage(chat_id=UID,text="x"),message="limit",retry_after=60)
        await self.app.deliver_scheduled(self.bot,due+121)
        self.assertEqual(self.bot.send_message.await_count,1)
        self.bot.send_message.side_effect = None
        await self.app.deliver_scheduled(self.bot,due+181)
        self.assertEqual(self.bot.send_message.await_count,1)
        await self.app.deliver_scheduled(self.bot,due+182)
        self.assertEqual(self.bot.send_message.await_count,2)
        self.assertEqual(self.bot.send_message.await_args.args[0],UID)
        self.assertIn("&lt;важно&gt;",self.bot.send_message.await_args.args[1])
        self.assertFalse(reminders.upcoming(self.conn,UID))
        self.assertEqual(self.count("daruv_delivery"),0)

    async def test_widget_is_static_small_has_plain_text_fallback(self):
        widget = self.app.miniappdaruv.SPLIT_WIDGET_HTML.encode()
        self.assertLessEqual(len(widget),32768)
        self.assertLessEqual(len(zlib.compress(widget,9)),4096)
        self.assertNotIn(b"fetch(",widget)
        self.bot.send_widget.side_effect = TelegramBadRequest(
            method=SendMessage(chat_id=UID,text="x"),message="unsupported")
        await self.app.send_split_widget(self.bot,UID)
        self.assertIn("412,50",self.bot.send_message.await_args.args[1])
        self.assertNotIn("widget:split",self.bot.send_message.await_args.kwargs["reply_markup"].model_dump_json())

    def test_guest_uses_only_explicit_local_input(self):
        def render(raw, allowed=True):
            result = daruv_guest.answer(raw,"Daruv_Bot",can_use=allowed)
            return result.input_message_content.message_text
        self.assertIn("412,50",render("@daruv_bot .split 1500 4 10"))
        self.assertIn("Привет",render(".раскладка Ghbdtn"))
        self.assertIn("проверку", render(".quiz", False))
        for cmd in (".tr", ".stt",".pass",".save",".dl",".debt", ".stop", ".spam", ".photo"):
            self.assertNotIn("secret",render(cmd+" secret"))
        self.assertIn(".split 1500 4 10", render(".split").casefold())

    async def test_dispatcher_real_telegram_routes(self):
        calls = []

        class OfflineBot(self.app.Bot):
            async def __call__(self, method, request_timeout=None):
                calls.append(method)
                return SimpleNamespace(message_id=123)

        bot = OfflineBot("12345:OFFLINE")
        dp = self.app.Dispatcher()
        dp.include_router(self.app.router)
        self.addAsyncCleanup(bot.session.close)
        self.addAsyncCleanup(dp.storage.close)
        self.assertTrue({"guest_message","inline_query","pre_checkout_query",
                         "business_connection","business_message","deleted_business_messages"}
                        <= set(dp.resolve_used_update_types()))

        def event(text,chat=UID):
            return {"message_id":50,"date":int(time.time()),"text":text,"from":USER,
                    "chat":{"id":chat,"type":"private" if chat>0 else "group"}}

        async def feed(**fields):
            calls.clear()
            update=Update.model_validate({"update_id":8,**fields},context={"bot":bot})
            await dp.feed_update(bot,update)
            return "\n".join(str(getattr(method,"text", "") or "") for method in calls)

        async def click(data,chat=UID):
            return await feed(callback_query={"message":event("menu",chat),"data":data,"id":"k","chat_instance":"x","from":USER})

        self.assertIn("412,50", await feed(message=event(".split 1500 4 10")))
        self.assertIn("Ты где?", await feed(message=event("/start")))
        self.assertIn("Сообщение видишь только ты", await click("hello:pick:cute"))
        self.assertIn("Какую фразу",await click("hello:write"))
        self.assertIn("разных стилях",await feed(message=event("Привет, я у входа")))
        self.assertIn("за рулём",await click("hello:pick:auto"))
        self.assertIn("Какую фразу",await click("hello:write"))
        self.assertIn("412,50",await feed(message=event(".split 1500 4 10")))
        self.assertIn(".split", await feed(message=event("Как разделить счёт с друзьями?")))
        self.assertEqual(calls[-1].reply_markup.inline_keyboard[0][0].copy_text.text, ".split 1500 4 10")
        self.assertEqual("", await feed(message=event("Как разделить счёт с друзьями?")))
        self.assertIn(".split", await feed(message=event("/commands ужин")))
        self.assertIn(".split", await feed(message=event("/commands e;by")))
        self.assertIn(".clear", await feed(message=event("/commands удалить сообщения")))
        self.assertIn("В подключённом чате", await feed(message=event("/commands .clear")))
        self.assertEqual(calls[-1].reply_markup.inline_keyboard[1][0].callback_data, "guide:connect")
        self.assertIn(".dl ссылка", await feed(message=event("/commands .dl")))
        self.assertEqual(calls[-1].reply_markup.inline_keyboard[0][0].copy_text.text, ".dl")
        self.assertIn(".teams", await feed(message=event("/start try_teams")))
        self.assertIn(".обнять", await feed(message=event("/start try_hug")))
        self.assertIn("Ты где?", await feed(message=event("/start try_invalid")))
        self.assertIn(".split",await click("tools:tools:0"))
        self.assertIn(".долги", await click("tools:tools:1"))
        self.assertIn("Запись включена",await feed(message=event("/privacy")))
        self.assertIn("на паузе",await click("data:pause"))
        self.assertEqual("",await click("data:resume",-500))
        self.assertIn("личном чате",await click("profile",-500))
        self.assertFalse(prefs.history_enabled(self.conn,UID))
        await click("data:resume")
        self.assertTrue(prefs.history_enabled(self.conn,UID))
        self.assertIn("Напомню",await feed(message=event(".напомни 1ч сосиска")))
        self.assertIn("сосиска",await feed(message=event("/reminders")))
        self.assertIn("Выбери",await click("prefs:reply"))
        self.assertIn("Автоответ",await feed(message=event("Уехал до завтра")))
        self.assertEqual(daruv_auto.auto_mode(self.conn,UID)["text"],"Уехал до завтра")
        self.assertIn(".split",await feed(message=event(".spli")))
        self.assertIn("переписке",await feed(message=event(".mute")))
        self.assertIn("без подключения",await feed(message=event("Привет")))
        for phrase, target in (("Какое время в Токио?", ".time"), ("Случайный выбор", ".pick"), ("Скинуться на ужин", ".split")):
            self.app.PACK_COOLDOWN.clear()
            self.assertIn(target, await feed(message=event(phrase)))
        await feed(message=event("/split"))
        self.assertEqual(calls[-1].__api_method__, "sendWidget")
        await feed(inline_query={"id":"i","query":".quiz","offset":"","from":USER})
        self.assertEqual(calls[-1].__api_method__,"answerInlineQuery")
        self.assertTrue(calls[-1].is_personal)
        await feed(guest_message={**event("@daruv_bot .calc 7+8",-123),"guest_query_id":"g"})
        self.assertEqual(calls[-1].__api_method__,"answerGuestQuery")
        self.assertIn("15", calls[-1].result.input_message_content.message_text)
        self.db.set_setting("sub_channel_id", "@example_channel")
        self.db.set_setting(daruv_access.access_key(UID),None)
        with patch.object(self.app,"check_user_subscriptions", AsyncMock(return_value=(False,self.app.get_required_resources()))):
            self.assertIn("Ты где?",await feed(message=event("/start")))
            self.assertIn("мило",await click("hello:pick:cute"))
            self.assertIn("Какую фразу",await click("hello:write"))
            self.assertIn("Твоя фраза",await feed(message=event("Всё отлично, я дома")))
            self.assertFalse(self.app.has_onboarding_access(UID))
            self.assertIn("Доступ к",await feed(message=event(".split 1500 4 10")))
            self.assertIn("412,50",await click("demo:split"))
            self.assertIn("Доступ к",await click("newcomers:vote"))
            self.assertIn("Доступ к",await click("awards:any"))
            self.assertIn("Запись включена",await feed(message=event("/privacy")))
        with patch.object(self.app,"check_user_subscriptions", AsyncMock(return_value=(True,[]))):
            self.assertIn("412,50",await feed(message=event(".split 1500 4 10")))
