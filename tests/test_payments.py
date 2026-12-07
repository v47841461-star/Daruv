"""Execute real payment SQL/handlers with synthetic receipts and Telegram stubs."""
import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import copy
import html
import logging
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import daruv_storage as storage

ROOT = Path(__file__).resolve().parents[1]
TREE = ast.parse((ROOT / "bot.py").read_text())
import daruv_preferences as prefs

NOW = 1_800_000_000


def load_payment_code(paths):
    selected = []
    for node in TREE.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in {"SHOP_PLANS", "REFERRAL_PERCENT"}:
            selected.append(copy.deepcopy(node))
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
            "Database", "on_pre_checkout", "on_successful_payment", "notify_referrer_payment", "cb_pay_from_balance",
        }:
            item = copy.deepcopy(node)
            item.decorator_list = []
            selected.append(item)
    module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), *selected], type_ignores=[])
    namespace = {
        "prefs":prefs, "STORAGE": paths, "ALLOW_NEW_DATABASE": True,
        "connect_database": storage.connect_database, "mark_database_ready": storage.mark_database_ready,
        "time": SimpleNamespace(time=lambda: NOW), "sqlite3": sqlite3,
        "ADMIN_ID": 8716189150, "logger": logging.getLogger("payment-test"), "html": html,
        "suppress": suppress,
        "TelegramBadRequest": type("TelegramBadRequest", (Exception,), {}),
        "TelegramForbiddenError": type("TelegramForbiddenError", (Exception,), {}),
        "notify_admin_purchase": AsyncMock(), "render_screen": AsyncMock(),
        "InlineKeyboardMarkup": lambda **kw: kw, "styled_btn": lambda text, **kw: {"text": text, **kw},
        "format_plus_status": lambda row: str(row["plus_until"]), "CELEBRATION_EFFECT_ID": "test-effect",
    }
    exec(compile(ast.fix_missing_locations(module), str(ROOT / "bot.py"), "exec"), namespace)
    return namespace


class PaymentsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.paths = storage.resolve_storage_paths(project_dir=ROOT, environ={"DATA_DIR": self.temporary.name})
        storage.prepare_storage(self.paths, allow_create=True)
        self.ns = load_payment_code(self.paths)
        self.db = self.ns["Database"]()
        self.addCleanup(self.db.conn.close)
        prefs.ensure(self.db.conn)
        self.ns["db"] = self.db
        self.db.upsert_user(10, "buyer", "Example Buyer")
        self.db.upsert_user(20, "referrer", "Example Referrer")
        self.db.conn.execute("UPDATE users SET referrer_id=20,ref_verified=1 WHERE user_id=10")
        self.db.conn.commit()
        self.bot = SimpleNamespace(send_message=AsyncMock())

    def receipt(self, **overrides):
        values = {"charge_id": "telegram-charge-one", "user_id": 10,
                  "payload": "daruv_plus:30d", "currency": "XTR", "amount": 50}
        values.update(overrides)
        return values

    def message(self, **overrides):
        receipt = self.receipt(**overrides)
        return SimpleNamespace(
            successful_payment=SimpleNamespace(
                telegram_payment_charge_id=receipt["charge_id"], provider_payment_charge_id="",
                invoice_payload=receipt["payload"], currency=receipt["currency"], total_amount=receipt["amount"],
            ),
            from_user=SimpleNamespace(id=receipt["user_id"], username="buyer", full_name="Example Buyer"),
            answer=AsyncMock(),
        )

    def count_receipts(self, table="star_payments"):
        return self.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_same_charge_is_credited_once_even_after_new_database_connection(self):
        first = self.db.apply_stars_payment(**self.receipt())
        reloaded = self.ns["Database"]()
        self.addCleanup(reloaded.conn.close)
        again = reloaded.apply_stars_payment(**self.receipt())
        self.assertTrue(first["applied"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.db.get_user(10)["plus_until"], NOW + 30 * 86400)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 50)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.assertEqual(self.db.get_user(20)["ref_earned"], 0)
        self.assertEqual(self.count_receipts(), 1)

    def test_charge_identity_conflict_cannot_credit_another_user_or_product(self):
        self.db.apply_stars_payment(**self.receipt())
        for change in ({"user_id": 99}, {"payload": "daruv_plus:7d"}, {"amount": 51}, {"currency": "USD"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.db.apply_stars_payment(**self.receipt(**change))
        self.assertIsNone(self.db.get_user(99))
        self.assertEqual(self.count_receipts(), 1)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 50)

    def test_distinct_telegram_charges_with_empty_provider_ids_are_distinct(self):
        for charge in ("one", "two"):
            self.db.apply_stars_payment(**self.receipt(charge_id=charge, payload="daruv_topup:100", amount=100))
        self.assertEqual(self.db.get_user(10)["balance"], 200)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 0)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.assertEqual(self.count_receipts(), 2)

    def test_invalid_receipts_do_not_create_users_or_change_balances(self):
        invalid = [
            {"charge_id": ""}, {"user_id": 0}, {"user_id": True}, {"currency": "USD"},
            {"amount": 0}, {"amount": -1}, {"amount": 50.0}, {"payload": "daruv_plus:unknown"},
            {"payload": "daruv_topup:100", "amount": 50}, {"payload": "daruv_topup:abc"},
            {"payload": "another-bot:30d"},
        ]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.db.apply_stars_payment(**self.receipt(**change))
        self.assertEqual(self.count_receipts(), 0)
        self.assertEqual(self.db.get_user(10)["plus_until"], 0)
        self.assertEqual(self.db.get_user(20)["balance"], 0)

    def test_failure_after_credit_statements_rolls_back_receipt_payer_and_referrer(self):
        self.db.conn.executescript("""CREATE TRIGGER reject_test_receipt BEFORE INSERT ON star_payments
            BEGIN SELECT RAISE(ABORT, 'simulated interruption before commit'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.apply_stars_payment(**self.receipt())
        self.assertEqual(self.count_receipts(), 0)
        self.assertEqual(self.db.get_user(10)["plus_until"], 0)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 0)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.db.conn.execute("DROP TRIGGER reject_test_receipt")
        self.db.conn.commit()
        self.assertTrue(self.db.apply_stars_payment(**self.receipt())["applied"])
        self.assertEqual(self.db.get_user(20)["balance"], 0)

    def test_commit_failure_rolls_back_topup_and_can_be_retried(self):
        original = self.ns["connect_database"]
        def denied(paths, **kwargs):
            conn = original(paths, **kwargs)
            conn.set_authorizer(lambda action, arg1, _arg2, _database, _trigger:
                sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT" else sqlite3.SQLITE_OK)
            return conn
        receipt = self.receipt(payload="daruv_topup:100", amount=100)
        with patch.dict(self.ns, {"connect_database": denied}), self.assertRaises(sqlite3.DatabaseError):
            self.db.apply_stars_payment(**receipt)
        self.assertEqual(self.db.get_user(10)["balance"], 0)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.assertEqual(self.count_receipts(), 0)
        self.db.apply_stars_payment(**receipt)
        self.assertEqual(self.db.get_user(10)["balance"], 100)
        self.assertEqual(self.db.get_user(20)["balance"], 0)

    def test_active_plan_extends_from_expiry_and_forever_remains_forever(self):
        self.db.conn.execute("UPDATE users SET plus_until=? WHERE user_id=10", (NOW + 1000,))
        self.db.conn.commit()
        self.db.apply_stars_payment(**self.receipt(payload="daruv_plus:7d", amount=20))
        self.assertEqual(self.db.get_user(10)["plus_until"], NOW + 1000 + 7 * 86400)
        self.db.apply_stars_payment(**self.receipt(charge_id="forever", payload="daruv_plus:unlimited", amount=200))
        self.db.apply_stars_payment(**self.receipt(charge_id="later-7d", payload="daruv_plus:7d", amount=20))
        self.assertEqual(self.db.get_user(10)["plus_until"], -1)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 240)

    def test_connection_awards_only_direct_inviter_once(self):
        for uid in (30,40):
            self.db.upsert_user(uid)
        self.assertFalse(self.db.set_referrer_if_new(30,30))
        self.assertTrue(self.db.set_referrer_if_new(30,20))
        self.assertIsNone(self.db.verify_referral_if_pending(30))
        self.db.set_connection(30,"a",True)
        self.assertEqual(self.db.verify_referral_if_pending(30),20)
        self.assertEqual(self.db.get_user(20)["plus_until"],NOW+86400)
        self.db.set_connection(30,None,False)
        self.db.set_connection(30,"b",True)
        self.assertIsNone(self.db.verify_referral_if_pending(30))
        self.assertTrue(self.db.set_referrer_if_new(40,30))
        self.db.set_connection(40,"c",True)
        self.assertEqual(self.db.verify_referral_if_pending(40),30)
        self.assertEqual(self.db.get_user(30)["plus_until"],NOW+86400)
        self.assertEqual(self.db.get_user(20)["plus_until"],NOW+86400)

    def test_verified_non_self_referral_only(self):
        self.db.conn.execute("UPDATE users SET ref_verified=0 WHERE user_id=10")
        self.db.conn.commit()
        self.db.apply_stars_payment(**self.receipt())
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.db.conn.execute("UPDATE users SET ref_verified=1, referrer_id=10 WHERE user_id=10")
        self.db.conn.commit()
        self.db.apply_stars_payment(**self.receipt(charge_id="self-referral"))
        self.assertEqual(self.db.get_user(10)["balance"], 0)

    def test_missing_payer_is_created_in_the_receipt_transaction(self):
        self.db.apply_stars_payment(**self.receipt(user_id=99), username="new", full_name="New Buyer")
        user = self.db.get_user(99)
        self.assertEqual((user["username"], user["full_name"], user["plus_until"]), ("new", "New Buyer", NOW + 30 * 86400))

    def test_parallel_duplicate_receipts_cannot_double_credit(self):
        barrier = threading.Barrier(2)
        def apply():
            barrier.wait()
            return self.db.apply_stars_payment(**self.receipt())
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(apply) for _ in range(2)]
            results = [future.result(timeout=5) for future in futures]
        self.assertEqual(sum(r["applied"] for r in results), 1)
        self.assertEqual(self.db.get_user(20)["balance"], 0)

    def test_checkout_validates_current_price_and_receipt_honors_approved_price(self):
        query = SimpleNamespace(invoice_payload="daruv_plus:30d", currency="XTR", total_amount=50, answer=AsyncMock())
        asyncio.run(self.ns["on_pre_checkout"](query))
        query.answer.assert_awaited_once_with(ok=True)
        self.db.set_setting("price_30d", "75")
        self.db.apply_stars_payment(**self.receipt())
        self.assertEqual(self.db.get_user(10)["plus_until"], NOW + 30 * 86400)
        query.answer.reset_mock()
        asyncio.run(self.ns["on_pre_checkout"](query))
        self.assertFalse(query.answer.await_args.kwargs["ok"])

    def test_topup_checkout_rejects_mismatched_amount_or_currency(self):
        for amount, currency, expected in ((100, "XTR", True), (99, "XTR", False), (100, "USD", False), (0, "XTR", False)):
            with self.subTest(amount=amount, currency=currency):
                query = SimpleNamespace(invoice_payload="daruv_topup:100", currency=currency, total_amount=amount, answer=AsyncMock())
                asyncio.run(self.ns["on_pre_checkout"](query))
                self.assertEqual(query.answer.await_args.kwargs["ok"], expected)

    def test_notification_failure_after_commit_does_not_duplicate_credit_on_retry(self):
        message = self.message()
        def after_commit(**_kwargs):
            with sqlite3.connect(self.paths.db_path) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM star_payments").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT balance FROM users WHERE user_id=20").fetchone()[0], 0)
            raise RuntimeError("simulated Telegram notification failure")
        self.ns["notify_admin_purchase"].side_effect = after_commit
        with self.assertRaises(RuntimeError):
            asyncio.run(self.ns["on_successful_payment"](message, self.bot))
        asyncio.run(self.ns["on_successful_payment"](message, self.bot))
        self.assertEqual(self.db.get_user(10)["stars_spent"], 50)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.assertEqual(self.ns["notify_admin_purchase"].await_count, 1)
        self.assertEqual(self.bot.send_message.await_count, 0)

    def test_balance_purchase_is_atomic_and_repeated_callback_is_idempotent(self):
        self.db.add_balance(10, 100)
        first = self.db.purchase_plus_with_balance(10, "30d", "callback-one")
        again = self.db.purchase_plus_with_balance(10, "30d", "callback-one")
        self.assertTrue(first["applied"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.db.get_user(10)["balance"], 50)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 50)
        self.assertEqual(self.db.get_user(10)["plus_until"], NOW + 30 * 86400)
        self.assertEqual(self.db.get_user(20)["balance"], 0)
        self.assertEqual(self.count_receipts("balance_purchases"), 1)

    def test_failed_balance_purchase_does_not_take_money(self):
        self.db.add_balance(10, 100)
        self.db.conn.executescript("""CREATE TRIGGER reject_test_balance BEFORE INSERT ON balance_purchases
            BEGIN SELECT RAISE(ABORT, 'simulated interruption before commit'); END;""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.purchase_plus_with_balance(10, "30d", "callback-one")
        self.assertEqual(self.db.get_user(10)["balance"], 100)
        self.assertEqual(self.db.get_user(10)["plus_until"], 0)
        self.assertEqual(self.db.get_user(10)["stars_spent"], 0)
        self.assertEqual(self.count_receipts("balance_purchases"), 0)

    def test_concurrent_balance_purchases_cannot_overspend(self):
        self.db.add_balance(10, 50)
        barrier = threading.Barrier(2)
        def apply(request):
            barrier.wait()
            return self.db.purchase_plus_with_balance(10, "30d", request)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(apply, request) for request in ("one", "two")]
            results = [future.result(timeout=5) for future in futures]
        self.assertEqual(sum(r["applied"] for r in results), 1)
        self.assertEqual(self.db.get_user(10)["balance"], 0)
        self.assertEqual(self.db.get_user(10)["plus_until"], NOW + 30 * 86400)

    def test_balance_handler_uses_one_credit_and_one_confirmation(self):
        self.db.add_balance(10, 50)
        callback = SimpleNamespace(data="pay:bal:30d", id="callback-one", from_user=SimpleNamespace(id=10), answer=AsyncMock())
        asyncio.run(self.ns["cb_pay_from_balance"](callback, self.bot))
        asyncio.run(self.ns["cb_pay_from_balance"](callback, self.bot))
        self.assertEqual(self.ns["notify_admin_purchase"].await_count, 1)
        self.assertEqual(self.ns["render_screen"].await_count, 1)
        self.assertEqual(self.db.get_user(10)["balance"], 0)


class PaymentRoutingTests(unittest.TestCase):
    def test_earlier_generic_message_handlers_exclude_successful_payment(self):
        """A service receipt must reach payment handling even while an FSM is active."""
        guarded = []
        for node in TREE.body:
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            if node.name == "on_successful_payment":
                break
            for decorator in node.decorator_list:
                if not (isinstance(decorator, ast.Call) and ast.unparse(decorator.func) == "router.message"):
                    continue
                has_command = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                                  and n.func.id in {"Command", "CommandStart"} for n in ast.walk(decorator))
                if not has_command:
                    has_payment_exclusion = any(isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Invert)
                                                and ast.unparse(n.operand) == "F.successful_payment"
                                                for n in ast.walk(decorator))
                    self.assertTrue(has_payment_exclusion, f"{node.name} can swallow a payment receipt")
                    guarded.append(node.name)
        self.assertEqual(set(guarded), {"on_topup_custom_amount", "on_support_user_message", "on_admin_support_reply_send"})


if __name__ == "__main__":
    unittest.main()
