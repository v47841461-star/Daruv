"""One disposable DB for the aiogram router and the signed local Mini App API.

No Telegram or external payments. We age recorded visits directly so the checks
exercise the real clock, offer window and invoice handlers without any sleeps.
"""
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.types import Update

if __package__:
    from .test_backend_http import ADMIN, ROOT, TOKEN, launch
else:
    from test_backend_http import ADMIN, ROOT, TOKEN, launch

DAY = 86400


class ReturnRoutes(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve()

        def load(name):
            # Also isolate the default path used to look for a legacy database.
            path = shutil.copyfile(ROOT / (name + ".py"), root / (name + ".py"))
            spec = importlib.util.spec_from_file_location("_return_test_" + name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            cls.addClassCleanup(sys.modules.pop, spec.name)
            spec.loader.exec_module(module)
            assert module.STORAGE.db_path == root / "daruv.db"
            return module

        with patch.dict(os.environ, {
            "DARUV_DATA_DIR": str(root), "DB_PATH": "daruv.db", "BACKUP_DIR": "backups",
            "DARUV_ALLOW_NEW_DATABASE": "1", "DARUV_REQUIRE_EXISTING_DB": "0", "LEGACY_DB_PATH": "",
            "DARUV_AUTO_INSTALL": "0", "BOT_TOKEN": TOKEN, "BOT_USERNAME": "test_only_bot",
            "MINIAPP_URL": "https://test.invalid", "DARUV_ADMIN_ID": str(ADMIN), "PORT": "0",
        }):
            cls.app = load("bot")
            cls.db = cls.app.db
            cls.conn = cls.db.conn
            cls.addClassCleanup(cls.conn.close)
            cls.api = load("daruv_miniapp_server")

        block = patch.object(cls.api, "urlopen", side_effect=AssertionError("Unexpected upstream request"))
        cls.block = block.start()
        cls.addClassCleanup(block.stop)
        cls.server = cls.api.start_background_server("127.0.0.1", 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.dp = cls.app.Dispatcher()
        cls.dp.include_router(cls.app.router)
        cls.ids = count(7000)
        cls.seq = count(1)

    def setUp(self):
        self.uid = next(self.ids)
        self.block.reset_mock()
        self.addCleanup(self.block.assert_not_called)
        self.sent = sent = []

        class FakeTelegram(self.app.Bot):
            async def __call__(self, method, request_timeout=None):
                sent.append(method)
                return SimpleNamespace(message_id=len(sent) + 10)

        self.bot = FakeTelegram("12345:OFFLINE")
        self.addAsyncCleanup(self.bot.session.close)
        self.addAsyncCleanup(self.dp.storage.close)
        with self.conn:
            self.conn.execute("DELETE FROM settings")

    @staticmethod
    def actor(uid):
        return {"id": uid, "is_bot": False, "first_name": "Алекс"}

    async def feed(self, text=None, *, tap=None, uid=None, chat=None, payment=None, **fields):
        self.sent.clear()
        number = next(self.seq)
        uid = uid or self.uid
        chat = chat or uid
        actor = self.actor(uid)
        msg = {
            "message_id": number, "from": actor, "date": int(time.time()),
            "chat": {"id": chat, "type": "private" if chat > 0 else "group"},
            "text": text or "Меню",
        }
        if tap:
            account = self.db.get_user(uid)
            if account and account["last_menu_msg_id"]:
                msg["message_id"] = account["last_menu_msg_id"]
            fields["callback_query"] = {
                "message": msg, "data": tap, "id": str(number), "chat_instance": "test", "from": actor,
            }
        elif payment:
            msg.pop("text")
            fields["message"] = {**msg, "successful_payment": payment}
        elif text:
            fields["message"] = msg
        update = Update.model_validate({"update_id": number, **fields}, context={"bot": self.bot})
        await self.dp.feed_update(self.bot, update)
        return "\n".join(getattr(call, "text", "") or "" for call in self.sent)

    def buttons(self):
        return {
            btn.callback_data: btn.text
            for call in self.sent if getattr(call, "reply_markup", None)
            for row in call.reply_markup.inline_keyboard for btn in row if btn.callback_data
        }

    def quote(self, method):
        return next(key for key in self.buttons() if key.startswith("pay:" + method + ":30d:"))

    def request(self, uid=None, body=None, *, signed=True):
        headers = {"X-Init": launch(uid or self.uid)} if signed else {}
        args = ("GET", "/api/me", None)
        if body is not None:
            headers["Content-Type"] = "application/json"
            args = ("POST", "/api/invoice", json.dumps(body))
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request(*args, headers=headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def state(self, uid=None):
        return self.conn.execute(
            "SELECT * FROM daruv_return_offer WHERE user_id=?", (uid or self.uid,),
        ).fetchone()

    def idle(self, uid=None, hours=73):
        with self.conn:
            result = self.conn.execute(
                "UPDATE daruv_return_offer SET last_seen=? WHERE user_id=?",
                (int(time.time()) - hours * 3600, uid or self.uid),
            )
            self.assertEqual(result.rowcount, 1)

    async def approve(self, payload, amount, *, uid=None):
        await self.feed(pre_checkout_query={
            "id": f"check-{next(self.seq)}", "from": self.actor(uid or self.uid),
            "currency": "XTR", "total_amount": amount, "invoice_payload": payload,
        })
        self.assertEqual(len(self.sent), 1)
        return self.sent[0].ok

    async def test_reminder_requires_explicit_private_choice_and_can_be_revoked(self):
        await self.feed("/start chat")
        await self.feed(tap="hello:reason:later")
        self.assertIn("hello:reminder", self.buttons())
        await self.feed(tap="hello:reminder")
        self.assertIn("hello:on", self.buttons())
        self.assertFalse(self.state()["notify"])
        for chat in (-177, next(self.ids)):
            await self.feed(tap="hello:on", chat=chat)
            self.assertFalse(self.state()["notify"])
        await self.feed(tap="hello:on")
        self.assertTrue(self.state()["notify"])
        await self.feed("/privacy")
        self.assertIn("hello:off", self.buttons())
        self.db.set_setting("maintenance_mode", "1")
        await self.feed(tap="hello:off")
        self.assertFalse(self.state()["notify"])
        self.db.set_setting("maintenance_mode", "0")
        self.idle()
        self.sent.clear()
        await self.app.offer_reminders(self.bot)
        self.assertEqual(self.sent, [])
        self.assertFalse(self.state()["issued"])
        text = await self.feed("/start chat")
        self.assertIn("40 ★", text)
        self.assertIn("/plus", text)
        self.assertIn("МСК", text)
        self.assertEqual(set(self.buttons()), {"hello:pick:cute", "hello:pick:funny", "hello:more"})
        self.assertFalse(self.state()["noticed"])

    async def test_only_requested_idle_reminder_sent_silently_once(self):
        active, paid, regular = next(self.ids), next(self.ids), next(self.ids)
        for uid in (self.uid, active, paid, regular):
            await self.feed("/start", uid=uid)
            if uid != regular:
                await self.feed(tap="hello:on", uid=uid)
            self.idle(uid, hours=71 if uid == active else 75)
        self.db.grant_plus(paid, 7)
        self.db.set_setting("maintenance_mode", "1")
        self.sent.clear()
        await self.app.offer_reminders(self.bot)
        self.assertEqual(self.sent, [])
        self.db.set_setting("maintenance_mode", "0")
        await self.app.offer_reminders(self.bot)
        await self.app.offer_reminders(self.bot)
        self.assertEqual(len(self.sent), 1)
        notice = self.sent[0]
        self.assertEqual(notice.chat_id, self.uid)
        self.assertTrue(notice.disable_notification)
        self.assertIn("40 ★", notice.text)
        self.assertIn("plan:30d", self.buttons())
        self.assertIn("hello:write", self.buttons())
        self.assertFalse(self.state()["notify"])
        self.assertTrue(self.state()["noticed"])
        for uid in (active, paid, regular):
            self.assertFalse(self.state(uid)["issued"])
            await self.feed(tap="hello:off", uid=uid)
        first = self.state()["issued"]
        self.assertEqual(self.request()[1]["return_offer"]["issued"], first)
        await self.feed(tap="hello:on")
        self.assertNotIn("hello:on", self.buttons())
        self.assertFalse(self.state()["notify"])

    async def test_telegram_rate_limit_pauses_batch_and_never_resends_claimed_notice(self):
        other = next(self.ids)
        for uid, hours in ((self.uid, 80), (other, 76)):
            await self.feed("/start", uid=uid)
            await self.feed(tap="hello:on", uid=uid)
            self.idle(uid, hours=hours)
        delivery = AsyncMock(side_effect=[
            self.app.TelegramRetryAfter(method=None, message="test", retry_after=60), None,
        ])
        bot = SimpleNamespace(send_message=delivery)
        await self.app.offer_reminders(bot)
        await self.app.offer_reminders(bot)
        delivery.assert_awaited_once()
        self.assertEqual(delivery.await_args.args[0], self.uid)
        self.assertGreater(int(self.db.get_setting("return:retry_after")), int(time.time()))
        self.assertFalse(self.state(other)["issued"])
        self.db.set_setting("return:retry_after", "1")
        await self.app.offer_reminders(bot)
        self.assertEqual(delivery.await_count, 2)
        self.assertEqual(delivery.await_args.args[0], other)

    async def test_signed_web_visit_issues_a_personal_price_and_invalidates_old_stars_bill(self):
        other = next(self.ids)
        await self.feed("/start", uid=other)
        await self.feed("/start")
        self.idle()
        self.assertEqual(self.request(signed=False)[0], 401)
        self.assertEqual(self.request(other)[1]["prices"]["30d"], 50)
        self.assertFalse(self.state()["issued"])
        status, profile = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(profile["prices"], {"7d": 20, "30d": 40, "unlimited": 200})
        offer = profile["return_offer"]
        self.assertEqual((offer["base"], offer["price"]), (50, 40))
        self.assertEqual(offer["expires"] - offer["issued"], 2 * DAY)
        self.assertFalse(await self.approve("daruv_plus:30d", 50))
        self.assertTrue(await self.approve("daruv_plus:7d", 20))
        self.assertIn("40 ★", await self.feed(tap="shop"))
        self.assertIn("40 ★", self.buttons()["plan:30d"])
        await self.feed(tap="plan:30d")
        await self.feed(tap=self.quote("stars"))
        invoices = [call for call in self.sent if getattr(call, "payload", None)]
        self.assertEqual(len(invoices), 1)
        invoice = invoices[0]
        self.assertEqual(invoice.prices[0].amount, 40)
        self.assertFalse(await self.approve(invoice.payload, 40, uid=other))
        self.db.set_plan_price("30d", 100)
        self.assertFalse(await self.approve(invoice.payload, 40))
        self.assertEqual(self.request()[1]["prices"]["30d"], 80)
        with patch.object(self.api, "tg_post") as tg:
            stale = self.request(body={"plan": "30d", "expected_price": 40})
            self.assertEqual(stale, (409, {"error": "price_changed"}))
            tg.assert_not_called()

    async def test_miniapp_invoice_paid_in_telegram_blocks_parallel_balance_and_credits_once(self):
        author = next(self.ids)
        self.db.upsert_user(author, "example", "Автор")
        with self.conn:
            source = self.app.partners.link(self.conn, author).split("start=")[1]
        await self.feed("/start " + source)
        self.db.add_balance(self.uid, 100)
        self.idle()
        self.assertIn("40 ★", await self.feed("/start shop"))
        self.assertEqual(self.request()[1]["prices"]["30d"], 40)
        with patch.object(self.api, "tg_post", return_value={"result": "fake-link"}) as tg:
            status, body = self.request(body={"plan": "30d", "price": 1, "expected_price": 40})
            self.assertEqual((status, body), (200, {"link": "fake-link"}))
            method, invoice = tg.call_args.args
            self.assertEqual(method, "createInvoiceLink")
            self.assertEqual(invoice["prices"][0]["amount"], 40)
            self.assertEqual(invoice["currency"], "XTR")
        payload = invoice["payload"]
        self.assertTrue(payload.startswith("daruv_return:"))
        self.assertTrue(await self.approve(payload, 40))
        self.assertFalse(await self.approve(payload, 40))
        await self.feed(tap="plan:30d")
        self.assertIn("Stars", await self.feed(tap=self.quote("bal")))
        self.assertEqual(self.db.get_user(self.uid)["balance"], 100)
        self.assertFalse(self.db.has_plus(self.uid))
        # Delayed receipts still belong to their approved price.
        self.db.set_plan_price("30d", 100)
        payment = {
            "currency": "XTR", "invoice_payload": payload, "total_amount": 40,
            "telegram_payment_charge_id": "test-receipt", "provider_payment_charge_id": "",
        }
        start = int(time.time())
        await self.feed(payment=payment)
        await self.feed(payment=payment)
        payer = self.db.get_user(self.uid)
        self.assertEqual((payer["stars_spent"], payer["balance"]), (40, 100))
        self.assertTrue(start + 30 * DAY <= payer["plus_until"] <= int(time.time()) + 30 * DAY)
        self.assertEqual(len(self.db.recent_payments(self.uid)), 1)
        self.assertTrue(self.state()["redeemed"])
        self.assertIsNone(self.request()[1]["return_offer"])
        self.assertFalse(await self.approve(payload, 40))
        self.assertIn("30 дней", await self.feed("/paysupport"))
        sales = self.app.partners.stats(self.conn, author)[0]
        self.assertEqual((sales["purchases"], sales["buyers"], sales["stars"]), (1, 1, 40))

    async def test_discounted_balance_replaces_stale_quote_and_charges_once(self):
        await self.feed("/start")
        self.db.add_balance(self.uid, 90)
        await self.feed(tap="plan:30d")
        old = self.quote("bal")
        # Their first return can be a tap on the original 50-Star button.
        self.idle()
        self.assertIn("40 ★", await self.feed(tap=old))
        self.assertEqual(self.db.get_user(self.uid)["balance"], 90)
        await self.feed(tap="plan:30d")
        discount = self.quote("bal")
        await self.feed(tap=discount)
        await self.feed(tap=discount)
        row = self.db.get_user(self.uid)
        self.assertEqual((row["balance"], row["stars_spent"]), (50, 40))
        self.assertTrue(self.state()["redeemed"])
        self.assertEqual(self.request()[1]["prices"]["30d"], 50)
        self.assertEqual(len(self.db.recent_payments(self.uid)), 1)


    async def test_unsubscribing_after_a_long_break_cannot_waste_the_discount_window(self):
        await self.feed("/start return")
        self.assertIn("hello:on", self.buttons())
        self.assertFalse(self.state()["notify"])
        await self.feed(tap="hello:on")
        self.idle()
        await self.feed("/privacy")
        self.assertFalse(self.state()["issued"])
        await self.feed(tap="hello:off")
        self.assertFalse(self.state()["notify"])
        self.assertFalse(self.state()["issued"])
        self.assertIn("40 ★", await self.feed(tap="shop"))

    async def test_only_the_owners_command_resets_idle_without_silently_spending_the_window(self):
        await self.feed("/start")
        self.db.set_connection(self.uid, "chat-test", True)
        await self.feed(tap="hello:on")
        self.idle()
        old_visit = self.state()["last_seen"]
        peer = next(self.ids)
        msg = {
            "message_id": 41, "date": int(time.time()), "business_connection_id": "chat-test",
            "chat": {"type": "private", "id": peer}, "from": self.actor(peer), "text": ".layout Ghbdtn!",
        }
        await self.feed(business_message=msg)
        self.assertEqual(self.state()["last_seen"], old_visit)
        await self.feed(business_message={**msg, "message_id": 42, "from": self.actor(self.uid)})
        self.assertGreater(self.state()["last_seen"], old_visit)
        self.assertFalse(self.state()["issued"])
        self.sent.clear()
        await self.app.offer_reminders(self.bot)
        self.assertEqual(self.sent, [])
        self.assertIn("40 ★", await self.feed(tap="plan:30d"))
        self.assertFalse(self.state()["notify"])
        self.assertEqual(self.request()[1]["return_offer"]["issued"], self.state()["issued"])

    def usage(self):
        row = self.conn.execute(
            "SELECT real, styled FROM daruv_acquisition WHERE user_id=?", (self.uid,),
        ).fetchone()
        return tuple(row)

    async def test_style_resets_idle_only_after_a_successful_own_edit(self):
        await self.feed("/start chat")
        self.db.set_connection(self.uid, "style-test", True)
        self.app.prefs.save(self.conn, self.uid, "outgoing_style", "cute")
        self.idle()
        before = self.state()["last_seen"]
        peer = next(self.ids)
        msg = {
            "message_id": 60, "date": int(time.time()), "business_connection_id": "style-test",
            "chat": {"type": "private", "id": peer}, "from": self.actor(peer), "text": "Я у двери!",
        }
        await self.feed(business_message=msg)
        self.assertEqual(self.state()["last_seen"], before)
        self.assertEqual(self.usage(), (0, 0))
        mine = {**msg, "from": self.actor(self.uid), "message_id": 61}
        problem = self.app.TelegramBadRequest(method=None, message="Cannot edit")
        with patch.object(self.bot, "edit_message_text", new=AsyncMock(side_effect=problem)):
            await self.feed(business_message=mine)
        self.assertEqual(self.state()["last_seen"], before)
        self.assertEqual(self.usage(), (0, 0))
        await self.feed(business_message={**mine, "message_id": 62})
        self.assertGreater(self.state()["last_seen"], before)
        self.assertEqual(self.usage(), (0, 1))
        self.assertFalse(self.state()["issued"])
        self.assertIn("40 ★", await self.feed(tap="plan:30d"))

    async def test_inline_typing_is_activity_but_only_choosing_counts_as_use(self):
        await self.feed("/start chat")
        self.idle()
        before = self.state()["last_seen"]
        actor = self.actor(self.uid)
        question = {"id": "456", "from": actor, "offset": "", "query": ".split 1500 4"}
        await self.feed(inline_query={**question, "query": ""})
        self.assertEqual(self.state()["last_seen"], before)
        await self.feed(inline_query=question)
        self.assertGreater(self.state()["last_seen"], before)
        self.assertEqual(self.usage(), (0, 0))
        self.assertFalse(self.state()["issued"])
        await self.feed(chosen_inline_result={
            "result_id": self.sent[0].results[0].id, "from": actor, "query": question["query"],
        })
        self.assertEqual(self.usage(), (1, 0))
        self.assertFalse(self.state()["issued"])

    async def test_old_telegram_invoice_as_first_return_must_requote_before_charging(self):
        await self.feed("/start")
        await self.feed(tap="plan:30d")
        await self.feed(tap=self.quote("stars"))
        invoice = next(call for call in self.sent if getattr(call, "payload", None))
        self.assertEqual((invoice.payload, invoice.prices[0].amount), ("daruv_plus:30d", 50))
        self.idle()
        self.assertFalse(await self.approve(invoice.payload, 1))
        self.assertFalse(self.state()["issued"])
        self.assertFalse(await self.approve(invoice.payload, 50))
        self.assertIn("40 ★", self.sent[0].error_message)
        self.assertEqual(self.request()[1]["prices"]["30d"], 40)
        self.assertFalse(self.db.recent_payments(self.uid))
        self.assertFalse(self.db.has_plus(self.uid))

    async def test_dormant_first_connection_starts_free_trial_before_any_return_offer(self):
        await self.feed("/start")
        await self.feed(tap="hello:on")
        self.idle()
        await self.feed(business_connection={
            "id": "first-connection", "user": self.actor(self.uid), "user_chat_id": self.uid,
            "date": int(time.time()), "is_enabled": True,
        })
        profile = self.request()[1]
        self.assertTrue(profile["plus"]["trial"])
        self.assertIsNone(profile["return_offer"])
        self.assertFalse(self.state()["issued"])
        self.idle(hours=120)
        self.sent.clear()
        for hours in (50, 75):
            ended = int(time.time()) - hours * 3600
            with self.conn:
                self.conn.execute(
                    "UPDATE users SET plus_until=?,trial_until=? WHERE user_id=?", (ended, ended, self.uid),
                )
            await self.app.offer_reminders(self.bot)
            self.assertEqual(len(self.sent), int(hours >= 72))
        self.assertEqual(self.sent[0].chat_id, self.uid)
        self.assertIn("40 ★", self.sent[0].text)

    async def test_approval_inside_last_minutes_blocks_full_price_after_expiry(self):
        await self.feed("/start")
        self.db.add_balance(self.uid, 100)
        self.idle()
        self.assertIn("40 ★", await self.feed("/start shop"))
        offer = self.request()[1]["return_offer"]
        payload = self.app.retention.payload(self.uid, offer)
        self.assertTrue(await self.approve(payload, 40))
        with self.conn:
            self.conn.execute(
                "UPDATE daruv_return_offer SET issued=issued-? WHERE user_id=?", (2 * DAY, self.uid),
            )
        self.assertTrue(self.request()[1]["payment_pending"])
        self.assertFalse(await self.approve("daruv_plus:30d", 50))
        self.assertFalse(await self.approve("daruv_plus:7d", 20))
        self.assertEqual(self.request(body={"plan": "30d", "expected_price": 50}),
                         (409, {"error": "payment_pending"}))
        await self.feed(tap="plan:30d")
        key = self.quote("bal")
        self.assertIn("Stars", await self.feed(tap=key))
        self.assertEqual(self.db.get_user(self.uid)["balance"], 100)
        self.assertFalse(self.db.recent_payments(self.uid))

    async def test_unavailable_offer_storage_fails_closed_before_authorizing_any_debit(self):
        await self.feed("/start")
        self.db.add_balance(self.uid, 100)
        await self.feed(tap="plan:30d")
        quote = self.quote("bal")
        self.idle()
        with patch.object(self.app.retention, "touch", side_effect=sqlite3.OperationalError("locked")):
            self.assertFalse(await self.approve("daruv_plus:30d", 50))
            self.assertIn("Не удалось проверить", await self.feed(tap=quote))
        self.assertEqual(self.db.get_user(self.uid)["balance"], 100)
        self.assertFalse(self.db.recent_payments(self.uid))

    async def test_upsell_first_touch_uses_real_price_and_includes_free_option(self):
        await self.feed("/start chat")
        self.assertEqual(set(self.buttons()), {"hello:pick:cute", "hello:pick:funny", "hello:more"})
        await self.feed(tap="hello:more")
        self.assertIn("hello:account", self.buttons())
        await self.feed(tap="hello:account")
        self.assertIn("hello:reminder", self.buttons())
        self.assertFalse(self.state()["notify"])
        self.idle()
        self.sent.clear()
        await self.app.send_upsell(self.bot, self.uid, "feature", "Перевод")
        self.assertIn("40 ★", self.buttons()["plan:30d"])
        self.assertIn("бесплатно", self.buttons()["guide:connect"])

    async def test_retry_after_does_not_consume_customers_window(self):
        await self.feed("/start chat")
        await self.feed(tap="hello:on")
        self.idle()
        notice = AsyncMock(side_effect=self.app.TelegramRetryAfter(method=None, message="test", retry_after=1))
        await self.app.offer_reminders(SimpleNamespace(send_message=notice))
        self.assertFalse(self.state()["notify"])
        self.assertFalse(self.state()["issued"])
        self.assertTrue(self.state()["noticed"])
        self.assertIn("40 ★", await self.feed("/start chat"))
        self.assertTrue(self.state()["issued"])

    async def test_expired_price_never_charges_more_from_an_open_screen(self):
        await self.feed("/start")
        self.idle()
        await self.feed(tap="plan:30d")
        quote = self.quote("stars")
        self.assertIn("40 ★", self.buttons()[quote])
        # Advance only the offer window. Keep authentication and menu IDs live.
        with self.conn:
            self.conn.execute(
                "UPDATE daruv_return_offer SET issued=issued-? WHERE user_id=?", (2 * DAY, self.uid),
            )
        with patch.object(self.api, "tg_post") as tg:
            self.assertEqual(self.request(body={"plan": "30d", "expected_price": 40}),
                             (409, {"error": "price_changed"}))
            tg.assert_not_called()
        self.assertIn("50 ★", await self.feed(tap=quote))
        self.assertTrue(self.sent[0].show_alert)
        self.assertFalse(any(getattr(call, "payload", None) for call in self.sent))
        self.idle()
        profile = self.request()[1]
        self.assertEqual(profile["prices"]["30d"], 50)
        self.assertIsNone(profile["return_offer"])
