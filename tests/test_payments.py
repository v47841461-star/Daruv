"""Offline payment, entitlement and support tests on a disposable SQLite DB."""

import asyncio
import importlib.util
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

UID = 472
FRIEND = 283
DAY = 86400


def callback(data, *, user_id=UID, callback_id="tap", message_id=7):
    return SimpleNamespace(
        id=callback_id, data=data, from_user=SimpleNamespace(id=user_id),
        message=SimpleNamespace(message_id=message_id, chat=SimpleNamespace(id=user_id)),
        answer=AsyncMock(),
    )


class Payments(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Isolate __file__ as well as the DB path. A developer's project root
        # may contain an old daruv.db which must never be auto-migrated here.
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        script = Path(root.name) / "bot.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "bot.py", script)
        spec = importlib.util.spec_from_file_location("_payment_test_bot", script)
        cls.app = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.app
        cls.addClassCleanup(sys.modules.pop, spec.name)
        with patch.dict(os.environ, {
            "DARUV_DATA_DIR": root.name, "DB_PATH": "daruv.db", "BACKUP_DIR": "backups",
            "DARUV_ALLOW_NEW_DATABASE": "1", "DARUV_REQUIRE_EXISTING_DB": "0", "LEGACY_DB_PATH": "",
            "DARUV_AUTO_INSTALL": "0", "BOT_TOKEN": "", "MINIAPP_URL": "", "DARUV_ADMIN_ID": "999",
        }):
            spec.loader.exec_module(cls.app)
        cls.db = cls.app.db
        cls.addClassCleanup(cls.db.conn.close)
        assert cls.app.STORAGE.db_path.parent == Path(root.name).resolve()

    def setUp(self):
        with self.db.conn:
            for table in ("star_payments", "balance_purchases", "users", "settings", "daruv_activity"):
                self.db.conn.execute(f"DELETE FROM {table}")
        self.db.upsert_user(UID, "test", "Алекс")

    def receipt(self, **changes):
        fields = dict(
            charge_id="example-receipt", user_id=UID, payload="daruv_plus:7d",
            currency="XTR", amount=20, provider_charge_id="example-provider",
        )
        return self.db.apply_stars_payment(**(fields | changes))

    def checkout(self, plan="7d", user_id=UID):
        _, keyboard = self.app.build_plan_checkout_screen(user_id, plan)
        return [button.callback_data for row in keyboard.inline_keyboard for button in row]

    def test_referrals_require_connection_and_only_reward_once(self):
        self.db.grant_plus(UID, 1)
        until = self.db.get_user(UID)["plus_until"]
        self.db.upsert_user(FRIEND)
        for invalid in (FRIEND, 0, 1234567890, 2 ** 72):
            self.assertFalse(self.db.set_referrer_if_new(FRIEND, invalid))
        self.assertTrue(self.db.set_referrer_if_new(FRIEND, UID))
        self.assertFalse(self.db.set_referrer_if_new(FRIEND, UID))
        self.assertIsNone(self.db.verify_referral_if_pending(FRIEND))
        self.db.set_connection(FRIEND, "", True)
        self.assertIsNone(self.db.verify_referral_if_pending(FRIEND))
        self.db.set_connection(FRIEND, "connection", True)
        self.assertEqual(self.db.verify_referral_if_pending(FRIEND), UID)
        self.assertIsNone(self.db.verify_referral_if_pending(FRIEND))
        self.assertEqual(self.db.get_user(UID)["plus_until"], until + DAY)
        self.assertEqual(self.db.count_verified_referrals(UID), 1)
        self.receipt(user_id=FRIEND)
        self.assertEqual(self.db.get_user(UID)["balance"], 0)
        self.assertEqual(self.db.get_user(UID)["plus_until"], until + DAY)

    def test_balance_adjustments_cannot_create_negative_debits(self):
        self.db.add_balance(UID, 25)
        for amount in (0, -1, True, None, 1.1, 26, 2 ** 64):
            self.assertFalse(self.db.spend_balance(UID, amount))
        self.assertEqual(self.db.get_user(UID)["balance"], 25)
        self.assertTrue(self.db.spend_balance(UID, 5))
        self.assertEqual(self.db.get_user(UID)["stars_spent"], 5)
        self.db.add_balance(UID, -300)
        self.assertEqual(self.db.get_user(UID)["balance"], 0)
        self.db.add_balance(UID, self.app.SQLITE_MAX_INT)
        with self.assertRaises(ValueError):
            self.db.add_balance(UID, 1)
        self.assertEqual(self.db.get_user(UID)["balance"], self.app.SQLITE_MAX_INT)

    def test_checkout_owner_price_and_length(self):
        self.db.add_balance(UID, 100)
        first = self.checkout()
        second = self.checkout()
        self.assertNotEqual(first, second)
        self.assertTrue(first[0].startswith("pay:stars:"))
        self.assertTrue(first[1].startswith("pay:bal:"))
        self.assertIsNone(self.app._checkout_details(first[1], FRIEND, "bal"))
        self.assertIsNone(self.app._checkout_details(first[1], UID, "stars"))
        self.assertEqual(self.app._checkout_details(first[1], UID, "bal")[:2], ("7d", 20))
        self.db.set_plan_price("unlimited", 100_000)
        longest_id = self.app.SQLITE_MAX_INT
        self.db.add_balance(longest_id, 100_000)
        self.assertTrue(all(len(data.encode()) <= 64 for data in self.checkout("unlimited", longest_id)))

    def test_stale_price_never_changes_balance_or_entitlement(self):
        self.db.add_balance(UID, 100)
        self.db.set_plan_price("7d", 25)
        result = self.db.purchase_plus_with_balance(UID, "7d", "stale", expected_price=20)
        self.assertEqual(result["reason"], "price")
        self.assertEqual(self.db.get_user(UID)["balance"], 100)
        self.assertEqual(self.db.get_user(UID)["plus_until"], 0)
        self.assertEqual(self.db.recent_payments(UID), [])
        # A completed Telegram receipt must still honour its approved old price.
        self.assertTrue(self.receipt()["applied"])
        self.assertEqual(self.db.get_user(UID)["stars_spent"], 20)

    def test_receipt_retries_are_atomic_and_conflicts_rejected(self):
        self.db.grant_plus(UID, 1)
        until = self.db.get_user(UID)["plus_until"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.receipt(), range(12)))
        self.assertEqual(sum(r["applied"] for r in results), 1)
        self.assertEqual(sum(r["duplicate"] for r in results), 11)
        for change in ({"amount": 21}, {"user_id": FRIEND}, {"provider_charge_id": "different"}):
            with self.assertRaises(ValueError):
                self.receipt(**change)
        self.assertEqual(self.db.get_user(UID)["plus_until"], until + 7 * DAY)
        self.assertEqual(self.db.get_user(UID)["stars_spent"], 20)
        self.assertEqual(len(self.db.recent_payments(UID)), 1)

    def test_invalid_receipts_do_not_create_users_or_credit(self):
        for changes in (
            {"currency": "EUR"}, {"amount": 0}, {"amount": True}, {"amount": 2 ** 63},
            {"payload": "daruv_topup:19"}, {"payload": "daruv_topup:²"}, {"payload": "daruv_plus:unknown"},
            {"payload": "daruv_topup:10001", "amount": 10000}, {"charge_id": ""},
        ):
            with self.subTest(changes), self.assertRaises(ValueError):
                self.receipt(user_id=FRIEND, **changes)
        self.assertIsNone(self.db.get_user(FRIEND))
        self.assertEqual(self.db.recent_payments(FRIEND), [])

    def test_authorized_legacy_receipt_uses_original_topup_limit(self):
        result = self.receipt(payload="daruv_topup:10001", amount=10001)
        self.assertTrue(result["applied"])
        self.assertEqual(self.db.get_user(UID)["balance"], 10001)

    def test_balance_concurrency_no_overdraft(self):
        self.db.add_balance(UID, 40)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda n: self.db.purchase_plus_with_balance(UID, "7d", f"order-{n}", expected_price=20),
                range(12),
            ))
        self.assertEqual(sum(r["applied"] for r in results), 2)
        self.assertEqual(self.db.get_user(UID)["balance"], 0)
        self.assertEqual(self.db.get_user(UID)["stars_spent"], 40)

    def test_rollback_if_receipt_insertion_fails(self):
        self.db.add_balance(UID, 20)
        for table, purchase in (
            ("balance_purchases", lambda: self.db.purchase_plus_with_balance(UID, "7d", "order")),
            ("star_payments", self.receipt),
        ):
            self.db.conn.execute(
                f"CREATE TRIGGER fail BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'error'); END"
            )
            try:
                with self.assertRaises(sqlite3.IntegrityError):
                    purchase()
            finally:
                self.db.conn.execute("DROP TRIGGER fail")
            user = self.db.get_user(UID)
            self.assertEqual((user["balance"], user["stars_spent"], user["plus_until"]), (20, 0, 0))

    def test_lifetime_is_not_downgraded_or_billed(self):
        self.db.add_balance(UID, 100)
        self.db.grant_plus(UID, -1)
        self.db.grant_plus(UID, 30)
        self.db.grant_plus_seconds(UID, 3600)
        self.assertFalse(any(key.startswith("pay:") for key in self.checkout()))
        result = self.db.purchase_plus_with_balance(UID, "7d", "order", expected_price=20)
        self.assertEqual(result["reason"], "forever")
        self.assertEqual(self.db.get_user(UID)["balance"], 100)
        self.assertEqual(self.db.get_user(UID)["plus_until"], -1)
        # A grant between checkout and receipt must be flagged for support.
        self.assertTrue(self.receipt()["needs_review"])
        self.assertEqual(self.db.get_user(UID)["plus_until"], -1)
        self.db.grant_plus(UID, 0)
        self.assertEqual(self.db.get_user(UID)["plus_until"], 0)

    def test_topup_and_history_only_for_payer(self):
        self.receipt(user_id=FRIEND, payload="daruv_topup:333", amount=333)
        self.assertEqual(self.db.get_user(FRIEND)["balance"], 333)
        for i in range(6):
            self.receipt(charge_id=f"r{i}", payload="daruv_topup:25", amount=25)
        self.assertEqual(self.db.get_user(UID)["balance"], 150)
        self.assertEqual(self.db.get_user(UID)["stars_spent"], 0)
        self.assertEqual(self.db.get_user(UID)["plus_until"], 0)
        self.assertEqual(len(self.db.recent_payments(UID)), 5)
        text, _ = self.app.build_payment_history(UID)
        self.assertIn("25 ★", text)
        self.assertNotIn("333", text)
        self.assertNotIn("example-provider", text)

    async def test_double_tap_has_two_telegram_ids_but_one_charge(self):
        self.db.add_balance(UID, 100)
        pay = self.checkout()[1]
        taps = [callback(pay, callback_id=f"tap-{n}") for n in range(2)]
        with (patch.object(self.app, "render_screen", new_callable=AsyncMock) as render,
              patch.object(self.app, "notify_admin_purchase", new_callable=AsyncMock) as notify):
            await asyncio.gather(*(self.app.cb_pay_from_balance(tap, None) for tap in taps))
            render.assert_awaited_once()
            notify.assert_awaited_once()
        self.assertEqual(self.db.get_user(UID)["balance"], 80)
        self.assertEqual(len(self.db.recent_payments(UID)), 1)
        self.assertTrue(all(tap.answer.await_count == 1 for tap in taps))

    async def test_old_or_malformed_keyboards_never_debit(self):
        self.db.add_balance(UID, 100)
        for data in ("pay:bal:7d", "pay:bal:", "pay:bal:7d:20:472:bad", "pay:bal:7d:1:472:123456789012"):
            tap = callback(data)
            await self.app.cb_pay_from_balance(tap, None)
            self.assertTrue(tap.answer.await_args.kwargs["show_alert"])
        self.assertEqual(self.db.get_user(UID)["balance"], 100)

    async def test_precheckout_enforces_currency_amount_and_lifetime(self):
        async def check(payload, amount, ok, currency="XTR"):
            query = SimpleNamespace(
                currency=currency, invoice_payload=payload, total_amount=amount,
                from_user=SimpleNamespace(id=UID), answer=AsyncMock(),
            )
            await self.app.on_pre_checkout(query)
            query.answer.assert_awaited_once()
            self.assertIs(query.answer.await_args.kwargs["ok"], ok)

        await check("daruv_topup:10000", 10000, True)
        await check("daruv_topup:10001", 10001, False)
        await check("daruv_topup:25", 26, False)
        await check("daruv_topup:²", 2, False)
        await check("daruv_plus:7d", 20, False, "USD")
        await check("daruv_plus:7d", 20, True)
        self.db.set_plan_price("7d", 30)
        await check("daruv_plus:7d", 20, False)
        self.db.grant_plus(UID, -1)
        await check("daruv_plus:7d", 30, False)
        await check("daruv_plus:unlimited", 200, False)

    async def test_invoice_dedup_and_retry_after_network_failure(self):
        error = self.app.TelegramNetworkError(method=None, message="offline")
        bot = SimpleNamespace(
            send_invoice=AsyncMock(side_effect=[error, SimpleNamespace(message_id=42)]),
            delete_message=AsyncMock(),
        )
        pay = self.checkout()[0]
        await self.app.cb_buy_plan_stars(callback(pay), bot)
        bot.delete_message.assert_not_awaited()
        await self.app.cb_buy_plan_stars(callback(pay), bot)
        await self.app.cb_buy_plan_stars(callback(pay), bot)
        self.assertEqual(bot.send_invoice.await_count, 2)
        bot.delete_message.assert_awaited_once_with(chat_id=UID, message_id=7)
        self.assertEqual(bot.send_invoice.await_args.kwargs["payload"], "daruv_plus:7d")
        self.assertEqual(bot.send_invoice.await_args.kwargs["prices"][0].amount, 20)
        self.assertEqual(self.db.get_user(UID)["last_menu_msg_id"], 42)

    async def test_inflight_invoice_ignores_double_tap(self):
        started, finish = asyncio.Event(), asyncio.Event()

        async def send(**kwargs):
            started.set()
            await asyncio.wait_for(finish.wait(), 2)
            return SimpleNamespace(message_id=45)

        bot = SimpleNamespace(send_invoice=AsyncMock(side_effect=send), delete_message=AsyncMock())
        pay = self.checkout()[0]
        first = asyncio.create_task(self.app.cb_buy_plan_stars(callback(pay), bot))
        await asyncio.wait_for(started.wait(), 2)
        second = callback(pay, callback_id="another-id")
        await self.app.cb_buy_plan_stars(second, bot)
        finish.set()
        await first
        self.assertIn("уже создаётся", second.answer.await_args.args[0])
        bot.send_invoice.assert_awaited_once()

    async def test_payment_history_not_sent_to_other_chats(self):
        request = callback("payment:history")
        request.message.chat.id = FRIEND
        await self.app.cb_payment_help(request, None, None)
        self.assertIn("/paysupport", request.answer.await_args.args[0])

    async def test_support_failure_does_not_claim_success(self):
        message = SimpleNamespace(
            from_user=SimpleNamespace(id=UID, username="test", full_name="Alex"),
            answer=AsyncMock(),
        )
        state = SimpleNamespace(
            get_state=AsyncMock(return_value=self.app.SupportStates.waiting_payment_issue.state),
            clear=AsyncMock(),
        )
        with patch.object(self.app, "relay_media_message", AsyncMock(side_effect=RuntimeError("offline"))):
            await self.app.on_support_user_message(message, None, state)
        self.assertIn("не доставлено", message.answer.await_args.args[0])
        state.clear.assert_not_awaited()

    async def test_router_payment_support_without_onboarding(self):
        from aiogram.types import Update

        calls = []

        class OfflineBot(self.app.Bot):
            async def __call__(self, method, request_timeout=None):
                calls.append(method)
                return SimpleNamespace(message_id=99)

        bot = OfflineBot("123456:offline")
        dispatcher = self.app.Dispatcher()
        dispatcher.include_router(self.app.router)
        customer = {"id": UID, "first_name": "Алекс", "is_bot": False}

        def message(**fields):
            return {
                "message_id": 7, "date": int(time.time()), "chat": {"id": UID, "type": "private"},
                "from": customer, **fields,
            }

        async def feed(update_id, **fields):
            update = Update.model_validate({"update_id": update_id, **fields}, context={"bot": bot})
            await dispatcher.feed_update(bot, update)

        try:
            await feed(1, message=message(text="/paysupport"))
            self.assertIn("Платежи Daruv", calls[-1].text)
            await feed(2, callback_query={
                "id": "question", "chat_instance": "chat", "message": message(text="Платежи Daruv"),
                "from": customer, "data": "payment:contact",
            })
            self.assertTrue(any("Помощь с оплатой" in (getattr(c, "text", "") or "") for c in calls))

            # An arriving receipt cannot be swallowed as a support message.
            payment = {
                "currency": "XTR", "total_amount": 25, "invoice_payload": "daruv_topup:25",
                "telegram_payment_charge_id": "test", "provider_payment_charge_id": "",
            }
            await feed(3, message=message(successful_payment=payment))
            await feed(4, message=message(successful_payment=payment))
            self.assertEqual(self.db.get_user(UID)["balance"], 25)
            await feed(5, message=message(text="Вопрос про квитанцию"))
            ticket = next(c for c in calls if
                          getattr(c, "chat_id", None) == self.app.ADMIN_ID and "Вопрос про квитанцию" in c.text)
            reply_data = ticket.reply_markup.inline_keyboard[0][0].callback_data
            admin = {"id": self.app.ADMIN_ID, "first_name": "Admin", "is_bot": False}
            admin_chat = {"id": admin["id"], "type": "private"}
            await feed(6, callback_query={
                "id": "reply", "chat_instance": "admin",
                "message": message(chat=admin_chat, text=ticket.text),
                "from": admin, "data": reply_data,
            })
            await feed(7, message=message(chat=admin_chat, text="Проверили платёж", **{"from": admin}))
            answer = next(c for c in calls if getattr(c, "chat_id", None) == UID
                          and "Проверили платёж" in (getattr(c, "text", "") or ""))
            self.assertEqual(answer.reply_markup.inline_keyboard[0][0].callback_data, "payment:contact")
        finally:
            await bot.session.close()
            await dispatcher.storage.close()


if __name__ == "__main__":
    unittest.main()
