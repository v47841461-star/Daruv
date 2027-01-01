"""Private reminders on real IANA clocks, separate SQLite workers and offline aiogram."""

import asyncio
import html
import importlib.util
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from xml.etree import ElementTree as ET

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

import daruv_reminders as reminders
from daruv_access import access_key

OWNER, PEER, OTHER = 7701, 7702, 7703
USER = {"id": OWNER, "first_name": "Аня", "is_bot": False}
FRIEND = {"id": PEER, "first_name": "Лев", "is_bot": False}
DAY = 86400


def utc(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=UTC).timestamp())


NOW = utc("2026-12-31 20:59:50")


class ReminderTimes(unittest.TestCase):
    def test_examples_are_real_commands(self):
        for _, syntax, alias, _, examples, paid in reminders.CATALOG:
            cmd = syntax.split()[0]
            self.assertEqual(reminders.ALIASES[alias], cmd)
            self.assertFalse(paid)
            for example in examples:
                first, _, args = example.partition(" ")
                self.assertEqual(reminders.ALIASES[first], cmd)
                if cmd == ".remind":
                    due, message = reminders.parse(args, NOW)
                    self.assertGreater(due, NOW)
                    self.assertTrue(message)
        self.assertIn("@Токио", reminders.HELP)

    def test_compound_durations_have_exact_second_boundaries(self):
        for value, seconds in (
            ("1м", 60), ("1 минута", 60), ("Через 2 минуты", 120), ("20 МИН", 1200),
            ("1ч30м", 5400), ("через 1 час 30 минут", 5400), ("через 1 час и 30 минут", 5400),
            ("2д 3ч", 183600), ("через 1 день и 2 часа", 93600),
            ("1d2h3m", 93780), ("1 день", DAY), ("24 часа", DAY),
            ("366 дней", reminders.MAX_DELAY), ("527040m", reminders.MAX_DELAY),
        ):
            with self.subTest(value=value):
                due, message = reminders.parse(f" {value}   Первая строка\nВторая строка  ", NOW)
                self.assertEqual(due, NOW + seconds)
                self.assertEqual(message, "Первая строка\nВторая строка")

    def test_default_clock_rolls_but_an_explicit_past_date_never_does(self):
        self.assertEqual(reminders.parse("00:00 поздравить", NOW)[0], NOW + 10)
        self.assertEqual(reminders.parse("00:00 проверить", NOW + 10)[0], NOW + 10 + DAY)
        self.assertEqual(reminders.label(NOW + 10), "01.01.2027 в 00:00 МСК")
        self.assertEqual(reminders.parse("завтра в 7:00 кофе", NOW)[0], utc("2027-01-01 04:00"))
        self.assertEqual(reminders.parse("послезавтра 07:00 кофе", NOW)[0], utc("2027-01-02 04:00"))
        leap = reminders.parse("29.02.2028 12:00 проверить", utc("2027-03-01 09:00"))[0]
        self.assertEqual(leap, utc("2028-02-29 09:00"))
        for raw in ("сегодня 00:00 поздно", "31.12.2026 23:59 поздно", "01.01.2027 00:00 уже пора"):
            with self.subTest(time=raw), self.assertRaises(ValueError):
                reminders.parse(raw, NOW + 10)

    def test_target_day_is_computed_in_the_selected_city(self):
        # 23:59:50 in Moscow, already Jan 1 in Tokyo, still Dec 31 in NYC.
        for value, instant in (
            ("09:30@Токио", "2027-01-01 00:30"), ("завтра 09:30@Токио", "2027-01-02 00:30"),
            ("сегодня 19:30@Нью-Йорк", "2027-01-01 00:30"), ("21:15@UTC", "2026-12-31 21:15"),
            ("7:05@Дели", "2027-01-01 01:35"), ("07:05@UTC+5:30", "2027-01-01 01:35"),
            ("12:00@UTC-03:30", "2027-01-01 15:30"), ("12:00@UTC+14", "2026-12-31 22:00"),
            ("01.07.2027 18:30@Лондон", "2027-07-01 17:30"),
            ("01.01.2027 18:30@Лондон", "2027-01-01 18:30"),
        ):
            with self.subTest(value=value):
                self.assertEqual(reminders.parse(value + " созвон", NOW), (utc(instant), "созвон"))
        label = reminders.label(utc("2027-01-01 00:30"), "09:30@Токио созвон")
        self.assertIn("09:30 (Токио)", label)
        self.assertIn("03:30 МСК", label)
        self.assertNotIn("созвон", label)

    def test_dst_gaps_and_folds_are_explained(self):
        for raw in ("28.03.2027 02:30@Берлин", "14.03.2027 02:30@Нью-Йорк", "03.10.2027 02:30@Сидней"):
            with self.subTest(gap=raw), self.assertRaisesRegex(ValueError, "перевода часов"):
                reminders.parse(raw + " будильник", NOW)
        for raw in ("31.10.2027 02:30@Берлин", "07.11.2027 01:30@Нью-Йорк", "04.04.2027 02:30@Сидней"):
            with self.subTest(fold=raw), self.assertRaisesRegex(ValueError, "дважды"):
                reminders.parse(raw + " будильник", NOW)
        first = reminders.parse("31.10.2027 02:30@UTC+2 будильник", NOW)[0]
        second = reminders.parse("31.10.2027 02:30@UTC+1 будильник", NOW)[0]
        self.assertEqual(second-first, 3600)
        with self.assertRaises(ValueError) as repeated:
            reminders.parse("07.11.2027 01:30@Нью-Йорк закрытый текст", NOW)
        self.assertIn("07.11.2027 01:30@UTC-4", str(repeated.exception))
        self.assertIn("07.11.2027 01:30@UTC-5", str(repeated.exception))
        self.assertNotIn("закрытый текст", str(repeated.exception))
        # At 02:50 before the rollback, 02:30 can still be forty minutes ahead.
        with self.assertRaisesRegex(ValueError, "дважды"):
            reminders.parse("02:30@Берлин созвон", utc("2027-10-31 00:50"))
        self.assertEqual(
            reminders.parse("02:30@Берлин созвон", utc("2027-10-31 01:50"))[0],
            utc("2027-11-01 01:30"),
        )

    def test_bad_input_never_leaves_a_hidden_or_past_job(self):
        for raw in (
            None, "", " ", "10m", "2ч \u200b", "5м \ud800", "1m \0", "30m " + "А"*401,
            "-1ч а", "0 минут а", "0d0h0m б", "1.5h б", "366д1м б", "527041m б", "367d б",
            "1 час 30 минут", "через 1 час и 30 минут", "2д 3ч", "через 1 день",
            "9:60 б", "24:00 б", "09:30@ б", "09:30@Луне б", "09:30@UTC+14:01 б",
            "29.02.2027 13:15 б", "31.04.2027 12:00 б", "31.12.9999 23:59@UTC+14 б",
            "02.01.2028 00:00 б", "10:00@America/New_York б",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                reminders.parse(raw, NOW)
        self.assertEqual(reminders.parse("1м " + "А"*400, NOW), (NOW+60, "А"*400))

    def test_preview_budget_does_not_change_the_delivered_text(self):
        for content in ("🌙"*400, "&"*400, "<tag> & 'текст'", "кофе\nвода"):
            with self.subTest(content=content[:12]):
                preview = reminders.preview(content)
                self.assertLessEqual(len(preview.encode("utf-16-le")), 1400)
                ET.fromstring(f"<preview>{preview}</preview>")
                fresh = reminders.render(content, NOW, NOW + 30)
                self.assertNotIn("задержкой", fresh)
                delayed = reminders.render(content, NOW, NOW + 3*DAY)
                ET.fromstring(f"<post>{delayed}</post>")
                self.assertIn(reminders.label(NOW), delayed)
                self.assertIn(html.escape(content), delayed)


class DurableQueue(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.temp) / "queue.sqlite"
        self.conn = self.enterContext(closing(sqlite3.connect(self.path)))
        self.conn.execute("PRAGMA journal_mode=WAL")
        reminders.init(self.conn)

    def test_nested_operations_preserve_the_callers_transaction(self):
        existing, _, _ = reminders.create(self.conn, OWNER, "1м до транзакции", NOW)
        self.conn.execute("BEGIN IMMEDIATE")
        reminders.init(self.conn)
        self.assertTrue(reminders.cancel(self.conn, OWNER, existing, NOW))
        reminders.create(self.conn, OWNER, "1м внутри транзакции", NOW)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertEqual(reminders.upcoming(self.conn, OWNER), [(existing, NOW+60, "до транзакции")])

    def test_legacy_migration_preserves_retries_and_drops_orphan_guards(self):
        with self.conn:
            self.conn.execute("DROP TABLE daruv_delivery")
            self.conn.execute("CREATE TABLE daruv_delivery(job_id INTEGER PRIMARY KEY, attempts INTEGER, retry_at INTEGER)")
            self.conn.execute(
                "INSERT INTO pk_scheduled VALUES(1,?,?,?,?,'remind')", (OWNER, OWNER, "старое", NOW-400),
            )
            self.conn.executemany("INSERT INTO daruv_delivery VALUES(?,?,?)", [(1, 2, NOW+50), (100, 1, NOW+60)])
        reminders.init(self.conn)
        reminders.init(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM daruv_delivery").fetchone()[0], 1)
        self.assertIsNone(reminders.claim_due(self.conn, NOW+49))
        row = reminders.claim_due(self.conn, NOW+50)
        self.assertEqual(row["text"], "старое")
        self.assertEqual(row["attempts"], 2)
        self.assertTrue(reminders.finish(self.conn, row))
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

    def test_reopened_database_recovers_after_the_lease_and_rejects_stale_completions(self):
        job, at, _ = reminders.create(self.conn, OWNER, "1м одна", NOW)
        with closing(sqlite3.connect(self.path)) as before_restart:
            first = reminders.claim_due(before_restart, at)
        with closing(sqlite3.connect(self.path)) as after_restart:
            reminders.init(after_restart)
            restart = at + reminders.LEASE_SECONDS
            self.assertIsNone(reminders.claim_due(after_restart, restart-1))
            newer = reminders.claim_due(after_restart, restart)
            self.assertEqual(newer["id"], job)
            self.assertEqual(newer["attempts"], 1)
            self.assertFalse(reminders.finish(after_restart, first))
            self.assertFalse(reminders.finish(after_restart, first, restart+300))
            self.assertTrue(reminders.finish(after_restart, newer, restart+35))
            self.assertFalse(reminders.finish(after_restart, newer))
        self.assertIsNone(reminders.claim_due(self.conn, restart+34))
        last = reminders.claim_due(self.conn, restart+35)
        self.assertEqual(last["attempts"], 2)
        self.assertTrue(reminders.finish(self.conn, last))
        self.assertFalse(reminders.finish(self.conn, last))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM daruv_delivery").fetchone()[0], 0)

    def test_only_the_owner_can_cancel_and_during_backoff_it_is_allowed(self):
        job, due, _ = reminders.create(self.conn, OWNER, "1m запись", NOW)
        row = reminders.claim_due(self.conn, due)
        self.assertEqual(reminders.cancel_message(self.conn, OTHER, job, due), "Уже нет в списке")
        self.assertIn("отправляется", reminders.cancel_message(self.conn, OWNER, job, due))
        self.assertTrue(reminders.finish(self.conn, row, due + 600))
        self.assertTrue(reminders.cancel(self.conn, OWNER, job, due+1))
        self.assertIsNone(reminders.claim_due(self.conn, due+600))
        self.assertFalse(reminders.finish(self.conn, row, due+800))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM daruv_delivery").fetchone()[0], 0)

    def test_legacy_business_jobs_never_appear_in_personal_controls(self):
        with self.conn:
            cur = self.conn.execute("INSERT INTO pk_scheduled(owner_id,chat_id,text,run_at,kind) VALUES(?,?,?,?,'later')",
                                    (OWNER, PEER, "личное", NOW))
        self.assertEqual(reminders.upcoming(self.conn, OWNER), [])
        self.assertFalse(reminders.cancel(self.conn, OWNER, cur.lastrowid, NOW))
        self.assertEqual(reminders.claim_due(self.conn, NOW)["kind"], "later")
        for invalid in (-1234, 0, "7701", True, 2**64):
            with self.subTest(uid=invalid), self.assertRaises(ValueError):
                reminders.create(self.conn, invalid, "1м сообщение", NOW)

    def test_lease_or_future_retry_does_not_block_another_account(self):
        _, at, _ = reminders.create(self.conn, OWNER, "1м одно", NOW)
        reminders.create(self.conn, OTHER, "2м два", NOW)
        reminders.create(self.conn, OTHER, "3м три", NOW)
        overdue = at + 50*DAY
        first = reminders.claim_due(self.conn, overdue)
        second = reminders.claim_due(self.conn, overdue)
        self.assertEqual([first["text"], second["text"]], ["одно", "два"])
        self.assertTrue(reminders.finish(self.conn, first, overdue + 3600))
        self.assertTrue(reminders.finish(self.conn, second))
        third = reminders.claim_due(self.conn, overdue)
        self.assertEqual(third["text"], "три")
        self.assertTrue(reminders.finish(self.conn, third))
        self.assertIsNone(reminders.claim_due(self.conn, overdue))
        self.assertEqual(reminders.claim_due(self.conn, overdue+3600)["text"], "одно")

    def test_competing_creates_are_deduplicated_and_never_exceed_capacity(self):
        def create(n):
            with closing(sqlite3.connect(self.path, timeout=5)) as worker:
                try:
                    return reminders.create(worker, OWNER, f"10m проверка {n}", NOW)
                except ValueError as exc:
                    self.assertIn("уже", str(exc))
                    return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            same = list(pool.map(create, [0] * 16))
            self.assertEqual(sum(row[2] for row in same), 1)
            self.assertEqual(len({row[0] for row in same}), 1)
            more = list(pool.map(create, range(1, 29)))
        self.assertEqual(sum(row is not None for row in more), reminders.MAX_ACTIVE-1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pk_scheduled").fetchone()[0], reminders.MAX_ACTIVE)
        self.assertFalse(create(0)[2])
        self.assertTrue(reminders.create(self.conn, OTHER, "10м проверка 0", NOW)[2])

    def test_simultaneous_cancel_and_claim_have_one_winner(self):
        def race(barrier, job, claim):
            with closing(sqlite3.connect(self.path, timeout=5)) as worker:
                barrier.wait(timeout=5)
                if claim:
                    return reminders.claim_due(worker, NOW + 60)
                return reminders.cancel(worker, OWNER, job, NOW + 60)

        with ThreadPoolExecutor(max_workers=2) as pool:
            for n in range(10):
                job, _, _ = reminders.create(self.conn, OWNER, f"1м {n}", NOW)
                barrier = threading.Barrier(2)
                sender = pool.submit(race, barrier, job, True)
                canceller = pool.submit(race, barrier, job, False)
                row, cancelled = sender.result(), canceller.result()
                self.assertEqual(row is None, cancelled)
                if row:
                    self.assertEqual(row["id"], job)
                    self.assertTrue(reminders.finish(self.conn, row))

    def test_only_one_worker_can_lease_a_job(self):
        reminders.create(self.conn, OWNER, "1м собрать вещи", NOW)
        barrier = threading.Barrier(6)

        def claim(_):
            with closing(sqlite3.connect(self.path, timeout=5)) as worker:
                barrier.wait(timeout=5)
                return reminders.claim_due(worker, NOW + 60)

        with ThreadPoolExecutor(max_workers=6) as pool:
            rows = list(pool.map(claim, range(6)))
        self.assertEqual(sum(row is not None for row in rows), 1)


def business_message(text, *, actor=USER, connection="business", ident=1):
    return Message.model_validate({
        "message_id": ident, "date": int(time.time()), "text": text,
        "from": actor, "business_connection_id": connection,
        "chat": {"id": PEER, "type": "private", "first_name": FRIEND["first_name"]},
    })


class OfflineReminderDelivery(unittest.IsolatedAsyncioTestCase):
    """Use a disposable bot import and a real dispatcher. No Telegram requests."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        script = Path(temp.name) / "bot.py"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "bot.py", script)
        spec = importlib.util.spec_from_file_location("_offline_reminders_bot", script)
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
            for table in ("users", "settings", "daruv_delivery", "pk_scheduled", "chat_log", "chat_peers",
                          "cached_messages", "daruv_auto_pending", "daruv_activity"):
                self.conn.execute(f"DELETE FROM {table}")
        self.db.upsert_user(OWNER, "owner", USER["first_name"])
        self.db.set_setting(access_key(OWNER), "1")
        self.db.set_connection(OWNER, "business", True)
        self.bot = AsyncMock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=80)

    def external_job(self, when=NOW, kind="later"):
        with self.conn:
            row = self.conn.execute(
                "INSERT INTO pk_scheduled(owner_id,chat_id,text,run_at,kind) VALUES(?,?,?,?,?)",
                (OWNER, PEER, "старая отправка", when, kind),
            )
        return row.lastrowid

    async def test_only_business_owner_can_create_always_private_even_after_disconnect(self):
        await self.app.on_business_message(business_message(".remind 1m собеседник", actor=FRIEND), self.bot)
        await self.app.on_business_message(business_message(".remind 1m старое", connection="old"), self.bot)
        with patch.object(self.app, "ensure_business_access", AsyncMock(return_value=False)):
            await self.app.on_business_message(business_message(".remind 1m нельзя"), self.bot)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))
        self.bot.send_message.assert_not_awaited()

        with patch("time.time", return_value=NOW):
            await self.app.on_business_message(business_message(".напомни 09:30@Токио мой план", ident=7), self.bot)
        self.bot.delete_business_messages.assert_awaited_once()
        self.assertEqual(self.bot.delete_business_messages.await_args.kwargs["message_ids"], [7])
        sent = self.bot.send_message.await_args
        self.assertEqual(sent.args[0], OWNER)
        self.assertIn("09:30 (Токио)", sent.args[1])
        self.assertIn("03:30 МСК", sent.args[1])
        self.assertNotIn("business_connection_id", sent.kwargs)
        row = self.conn.execute("SELECT * FROM pk_scheduled").fetchone()
        self.assertEqual((row["owner_id"], row["chat_id"]), (OWNER, OWNER))
        self.assertEqual(row["run_at"], utc("2027-01-01 00:30"))
        self.assertEqual(row["text"], "мой план")
        self.assertFalse(reminders.upcoming(self.conn, PEER))
        self.db.set_connection(OWNER, "business", False)
        self.bot.reset_mock()
        await self.app.deliver_scheduled(self.bot, row["run_at"])
        self.bot.send_message.assert_awaited_once()
        send = self.bot.send_message.await_args
        self.assertEqual(send.args[0], OWNER)
        self.assertIn("мой план", send.args[1])
        self.assertNotIn("business_connection_id", send.kwargs)
        self.assertTrue(send.kwargs["disable_web_page_preview"])

    async def test_disablement_during_access_or_command_cleanup_aborts_creation(self):
        for stage in ("access", "cleanup"):
            with self.subTest(stage=stage):
                started = asyncio.Event()
                resume = asyncio.Event()

                async def hold(*args, started=started, resume=resume, **kwargs):
                    started.set()
                    await resume.wait()
                    return True

                self.db.set_connection(OWNER, "business", True)
                self.bot.reset_mock()
                target = self.app if stage == "access" else self.bot
                method = "ensure_business_access" if stage == "access" else "delete_business_messages"
                with patch.object(target, method, AsyncMock(side_effect=hold)):
                    task = asyncio.create_task(self.app.on_business_message(
                        business_message(".напомни 2ч моя запись", ident=41), self.bot,
                    ))
                    try:
                        await asyncio.wait_for(started.wait(), 2)
                        self.assertTrue(self.db.set_connection(OWNER, "business", False))
                    finally:
                        resume.set()
                        await task
                self.assertFalse(reminders.upcoming(self.conn, OWNER))
                self.bot.send_message.assert_not_awaited()
                if stage == "access":
                    self.bot.delete_business_messages.assert_not_awaited()

    async def test_maintenance_and_lost_ownership_are_checked_before_execution(self):
        with patch.object(self.app, "is_maintenance_blocked", return_value=True):
            await self.app.on_business_message(business_message(".remind 2h обслуживание"), self.bot)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

        async def change_owner(*args):
            self.db.set_connection(OWNER, "business", False)
            self.db.upsert_user(OTHER, "other", "Вера")
            self.db.set_connection(OTHER, "business", True)
            return True

        with patch.object(self.app, "ensure_business_access", AsyncMock(side_effect=change_owner)):
            await self.app.on_business_message(business_message(".remind 2h другой владелец"), self.bot)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))
        self.assertFalse(reminders.upcoming(self.conn, OTHER))
        self.bot.send_message.assert_not_awaited()
        self.bot.delete_business_messages.assert_not_awaited()

    async def test_replacing_connection_invalidates_outgoing_jobs_but_not_private_ones(self):
        self.external_job()
        lease = reminders.claim_due(self.conn, NOW)
        reminders.create(self.conn, OWNER, "1м только мне", NOW)
        self.assertTrue(self.db.set_connection(OWNER, "replacement", True))
        self.assertFalse(reminders.finish(self.conn, lease, NOW+100))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM daruv_delivery").fetchone()[0], 0)
        self.external_job(kind="unknown")
        self.external_job(when=NOW-DAY)
        await self.app.deliver_scheduled(self.bot, NOW+500)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.assertIn("только мне", self.bot.send_message.await_args.args[1])
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

    async def test_long_downtime_plus_transient_failure_preserves_job_until_recovery(self):
        _, at, _ = reminders.create(self.conn, OWNER, "1м <заказать> & оплатить", NOW)
        wake = at + 7 * DAY
        self.bot.send_message.side_effect = TelegramRetryAfter(
            method=SendMessage(chat_id=OWNER, text="x"), message="limit", retry_after=45,
        )
        await self.app.deliver_scheduled(self.bot, wake)
        self.assertEqual(len(reminders.upcoming(self.conn, OWNER)), 1)
        self.bot.send_message.side_effect = None
        await self.app.deliver_scheduled(self.bot, wake+45)
        self.bot.send_message.assert_awaited_once()
        await self.app.deliver_scheduled(self.bot, wake+46)
        self.assertEqual(self.bot.send_message.await_count, 2)
        text = self.bot.send_message.await_args.args[1]
        self.assertIn(reminders.label(at), text)
        self.assertIn("&lt;заказать&gt; &amp; оплатить", text)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

    async def test_network_delay_cannot_shorten_the_next_workers_lease(self):
        _, due, _ = reminders.create(self.conn, OWNER, "1м долгий запрос", NOW)
        second, _, _ = reminders.create(self.conn, OTHER, "2м другая запись", NOW)
        elapsed = [0]
        deadlines = []

        async def slow_send(uid, *args, **kwargs):
            if uid == OWNER:
                elapsed[0] = reminders.LEASE_SECONDS + 10
            else:
                deadlines.append(self.conn.execute(
                    "SELECT lease_until FROM daruv_delivery WHERE job_id=?", (second,),
                ).fetchone()[0])

        self.bot.send_message.side_effect = slow_send
        clock = SimpleNamespace(monotonic=lambda: elapsed[0], time=lambda: due+elapsed[0])
        with patch.object(self.app, "time", clock):
            await self.app.deliver_scheduled(self.bot, due)
        self.assertEqual(deadlines, [due + elapsed[0] + reminders.LEASE_SECONDS])
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertFalse(reminders.upcoming(self.conn, OTHER))

    async def test_worker_cancellation_keeps_the_lease_and_recovers_once(self):
        job, at, _ = reminders.create(self.conn, OWNER, "1м после перезапуска", NOW)
        started = asyncio.Event()
        gate = asyncio.Event()

        async def hold(*args, **kwargs):
            started.set()
            await gate.wait()

        self.bot.send_message.side_effect = hold
        task = asyncio.create_task(self.app.deliver_scheduled(self.bot, at))
        try:
            await asyncio.wait_for(started.wait(), 2)
            self.assertIn("отправляется", reminders.cancel_message(self.conn, OWNER, job, at))
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            gate.set()
        self.assertTrue(task.cancelled())
        self.bot.send_message.side_effect = None
        await self.app.deliver_scheduled(self.bot, at + reminders.LEASE_SECONDS - 1)
        self.bot.send_message.assert_awaited_once()
        await self.app.deliver_scheduled(self.bot, at + reminders.LEASE_SECONDS)
        await self.app.deliver_scheduled(self.bot, at + reminders.LEASE_SECONDS + 1)
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

    async def test_permanent_failure_does_not_repeat_or_relay_to_a_peer(self):
        _, at, _ = reminders.create(self.conn, OWNER, "1м личный план", NOW)
        self.bot.send_message.side_effect = TelegramForbiddenError(
            method=SendMessage(chat_id=OWNER, text="x"), message="blocked",
        )
        await self.app.deliver_scheduled(self.bot, at)
        await self.app.deliver_scheduled(self.bot, at + 500)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.args[0], OWNER)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))

    async def test_private_list_paginates_long_escaped_entries(self):
        for n in range(6):
            reminders.create(self.conn, OWNER, f"{n+1}м " + ("🌙" if n%2 else "&")*400, NOW)
        await self.app.send_reminder_screen(self.bot, OWNER, ".reminders")
        first = self.bot.send_message.await_args
        self.assertLessEqual(len(first.args[1].encode("utf-16-le")), 8192)
        ET.fromstring(f"<screen>{first.args[1]}</screen>")
        actions = [b.callback_data for row in first.kwargs["reply_markup"].inline_keyboard for b in row]
        self.assertIn("reminders:list:1", actions)
        self.assertEqual(sum(action.startswith("reminders:cancel:") for action in actions), 5)
        await self.app.send_reminder_screen(self.bot, OWNER, ".reminders", page=8)
        second = self.bot.send_message.await_args
        actions = [b.callback_data for row in second.kwargs["reply_markup"].inline_keyboard for b in row]
        self.assertIn("reminders:list:0", actions)
        self.assertEqual(sum(action.startswith("reminders:cancel:") for action in actions), 1)
        self.assertTrue(all(len(item[2]) == 400 for item in reminders.upcoming(self.conn, OWNER)))

    async def test_real_private_routes_and_old_controls_preserve_access_boundaries(self):
        calls = []

        class OfflineBot(self.app.Bot):
            async def __call__(self, method, request_timeout=None):
                calls.append(method)
                return SimpleNamespace(message_id=51)

        bot = OfflineBot("12345:OFFLINE")
        dp = self.app.Dispatcher()
        dp.include_router(self.app.router)
        self.addAsyncCleanup(bot.session.close)
        self.addAsyncCleanup(dp.storage.close)

        async def feed(*, text="", callback="", actor=USER, chat=OWNER):
            calls.clear()
            message = {
                "message_id": 25, "date": int(time.time()), "text": text or "Daruv", "from": actor,
                "chat": {"type": "private" if chat > 0 else "group", "id": chat},
            }
            data = {"update_id": 122}
            if callback:
                data["callback_query"] = {
                    "message": message, "data": callback, "from": actor, "id": "test", "chat_instance": "offline",
                }
            else:
                data["message"] = message
            await dp.feed_update(bot, Update.model_validate(data, context={"bot": bot}))
            return "\n".join(str(getattr(m, "text", "") or "") for m in calls)

        await feed(text="/remind 10m группа", chat=-42)
        self.assertFalse(reminders.upcoming(self.conn, OWNER))
        self.assertIn("Напомню", await feed(text="/remind 10m мой секрет"))
        job = reminders.upcoming(self.conn, OWNER)[0][0]
        action = f"reminders:cancel:{job}"
        self.assertIn("мой секрет", await feed(text="/reminders"))
        self.assertNotIn("мой секрет", await feed(callback="reminders:list", chat=-42))
        self.assertNotIn("мой секрет", await feed(callback=action, actor=FRIEND))
        self.assertNotIn("мой секрет", await feed(callback=action, actor=FRIEND, chat=PEER))
        self.assertTrue(reminders.upcoming(self.conn, OWNER))
        # Losing onboarding access must not lock users out of their own data.
        self.db.set_setting("sub_channel_id", "@example_channel")
        self.db.set_setting(access_key(OWNER), None)
        self.assertIn("мой секрет", await feed(text=".напоминания"))
        self.assertIn("Отменено", await feed(callback=action))
        self.assertFalse(reminders.upcoming(self.conn, OWNER))
        self.assertIn("Уже нет", await feed(callback=action))
