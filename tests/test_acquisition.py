"""Private first-launch measurements on a disposable SQLite database."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from xml.etree import ElementTree

import daruv_acquisition as acquisition

NOW = 1_800_000_000
DAY = 86400


def create(db):
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE users(user_id INTEGER PRIMARY KEY, username TEXT)")
    with db:
        db.executemany(
            "INSERT INTO users VALUES (?, 'secret_name')",
            ((uid,) for uid in range(1, 150)),
        )
    assert acquisition.setup(db)


class Acquisition(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        create(self.db)

    def visit(self, uid, *events, source="chat", at=NOW):
        self.assertTrue(acquisition.begin(self.db, uid, source, now=at))
        for event in events:
            self.assertTrue(acquisition.mark(self.db, uid, event, now=at), event)

    def report(self, source=None, at=NOW + DAY):
        text = acquisition.report(self.db, source, now=at)
        self.assertNotIn("secret_name", text)
        self.assertLessEqual(len(text), 2500)
        ElementTree.fromstring(f"<root>{text}</root>")
        return text

    def test_setup_idempotent_first_source_first_feedback_and_no_repeated_writes(self):
        self.visit(1, "shown", "reply", "result", "feedback_value")
        before = self.db.total_changes
        self.assertTrue(acquisition.setup(self.db))
        self.assertFalse(acquisition.begin(self.db, 1, "media", now=NOW + DAY))
        for key in ["shown", "reply", "result", "feedback_value", "feedback_later"]:
            self.assertFalse(acquisition.mark(self.db, 1, key, now=NOW + 100))
        self.assertEqual(self.db.total_changes, before)
        self.assertFalse(self.db.in_transaction)
        self.assertIn("Ждал другого · 1", self.report("chat"))
        self.assertNotIn("Зайду позже", self.report())
        self.assertIn("Новых /start за 7 дней · <b>0</b>", self.report("media"))
        self.assertNotIn("Что проверить", self.report())

    def test_unknowns_never_create_or_leak_data(self):
        bad = "чужие данные <b>https://private.invalid</b>"
        self.assertFalse(acquisition.begin(self.db, 999, "chat", now=NOW))
        self.assertFalse(acquisition.mark(self.db, 1, "real", now=NOW))
        for uid in (0, -1, None, "1", True, 1.0, 1 << 60):
            self.assertFalse(acquisition.begin(self.db, uid, "chat", now=NOW))
            self.assertFalse(acquisition.mark(self.db, uid, "real", now=NOW))
        for source in (bad, True, 2, ["chat"], {}, ""):
            self.assertFalse(acquisition.begin(self.db, 1, source, now=NOW))
            self.assertNotIn(bad, self.report(source))
        self.assertIn("За неделю новых запусков нет.", self.report())
        self.visit(1)
        for key in (
            bad,
            "day1",
            "day7",
            [],
            {},
            "feedback",
            "source",
            "clicked",
            "feedback_premium ",
            True,
        ):
            self.assertFalse(acquisition.mark(self.db, 1, key, now=NOW))
        self.assertNotIn(bad, "".join(self.db.iterdump()))
        with self.db:
            self.db.execute("DELETE FROM users WHERE user_id=1")
        self.assertFalse(acquisition.mark(self.db, 1, "reply", now=NOW))
        self.assertIn("За неделю новых запусков нет.", self.report())

    def test_first_day_boundaries_and_same_day_provisional_statistics(self):
        self.visit(1, "shown", "reply", "result", "second", "gate", "passed")
        self.visit(2, "guide", "real", at=NOW + 1)
        self.assertTrue(
            acquisition.mark(self.db, 1, "feedback_privacy", now=NOW + DAY - 1)
        )
        self.assertFalse(acquisition.mark(self.db, 1, "guide", now=NOW + DAY))
        self.assertFalse(acquisition.mark(self.db, 2, "reply", now=NOW))
        self.assertFalse(
            acquisition.mark(self.db, 2, "feedback_later", now=NOW + DAY + 1)
        )
        text = self.report(at=NOW + DAY - 1)
        self.assertIn("Первые сутки ещё идут · 2", text)
        self.assertIn("Карточка 1 · Выбор 1 · Ответ бота 1", text)
        self.assertIn("Запрос подписки 1 · Из них прошли проверку 1", text)
        self.assertIn("Дождись полных 24 часов", text)
        text = self.report()
        self.assertIn("Первые сутки ещё идут · 1", text)
        self.assertIn("Первые сутки завершены · 1", text)
        self.assertIn("Выбрали ответ · 1 из 1 (100%)", text)
        self.assertIn("Открыли инструкцию · 0 из 1 (0%)", text)
        self.assertIn("Применили команду вне демо · 0 из 1 (0%)", text)
        self.assertIn("Не хочу давать доступ · 1", text)

    def test_origin_isolation_and_separate_optional_gate_denomination(self):
        self.visit(1, "passed", "real", source="direct")
        self.visit(2, "gate", "passed", source="direct")
        self.visit(3, "gate", source="direct")
        self.visit(4, "connected", "feedback_setup", source="style")
        self.assertIn(
            "Из получивших запрос прошли проверку · 1 из 2 (50%)", self.report("direct")
        )
        self.assertIn(
            "Применили команду вне демо · 1 из 3 (33%)", self.report("direct")
        )
        self.assertNotIn("Не понял настройку", self.report("direct"))
        self.assertIn("Подключили чаты · 1 из 1 (100%)", self.report("style"))
        self.assertIn("Не понял настройку · 1", self.report())
        self.assertIn("Новых /start за 7 дней · <b>4</b>", self.report())
        self.assertNotIn("Что проверить", self.report())
        self.assertNotIn("Повтор команды", self.report("style"))

    def test_returns_require_real_first_use_and_complete_relative_windows(self):
        self.visit(1, "shown", "result")
        self.visit(2, "real")
        self.visit(3, "real", source="partner")
        self.assertFalse(acquisition.mark(self.db, 1, "real", now=NOW + DAY))
        self.assertFalse(acquisition.mark(self.db, 1, "real", now=NOW + 7 * DAY))
        self.assertTrue(acquisition.mark(self.db, 2, "real", now=NOW + DAY))
        self.assertFalse(acquisition.mark(self.db, 2, "real", now=NOW + DAY + 1))
        self.assertTrue(acquisition.mark(self.db, 2, "real", now=NOW + 8 * DAY - 1))
        for offset in (2 * DAY, 7 * DAY - 1, 8 * DAY, -1):
            self.assertFalse(acquisition.mark(self.db, 3, "real", now=NOW + offset))
        self.assertIn(
            "На вторые сутки · пока нет данных", self.report(at=NOW + 2 * DAY - 1)
        )
        self.assertIn("На вторые сутки · 1 из 2 (50%)", self.report(at=NOW + 2 * DAY))
        self.assertIn(
            "На восьмые сутки · пока нет данных", self.report(at=NOW + 8 * DAY - 1)
        )
        self.assertIn(
            "Новых /start за 7 дней · <b>3</b>", self.report(at=NOW + 7 * DAY)
        )
        self.assertIn(
            "Новых /start за 7 дней · <b>0</b>", self.report(at=NOW + 7 * DAY + 1)
        )
        self.assertIn("На восьмые сутки · 1 из 2 (50%)", self.report(at=NOW + 8 * DAY))
        self.assertIn(
            "На восьмые сутки · 1 из 1 (100%)", self.report("chat", at=NOW + 30 * DAY)
        )
        self.assertNotIn("Повтор команды", self.report(at=NOW + 30 * DAY + 1))

    def test_hypotheses_require_enough_full_days_and_overlap_of_real_accounts(self):
        for uid in range(1, 21):
            self.visit(uid, "shown", at=NOW + int(uid == 20))
        # Unrelated activity is deliberately *not* a tap on one of the twenty cards.
        for uid in range(21, 32):
            self.visit(uid, "reply", "result", "real")
        self.assertNotIn("Что проверить", self.report())
        self.assertIn("Сравни первую реплику", self.report(at=NOW + DAY + 1))
        for uid in range(1, 21):
            self.assertTrue(acquisition.mark(self.db, uid, "reply", now=NOW + 5))
        self.assertIn("Проверь кнопки", self.report(at=NOW + DAY + 1))

    def test_every_supported_source_and_reason_has_a_short_valid_report(self):
        self.assertEqual(
            set(acquisition.SOURCES),
            {
                "direct",
                "chat",
                "style",
                "auto",
                "hug",
                "history",
                "split",
                "play",
                "shared",
                "ref",
                "partner",
                "media",
            },
        )
        for uid, source in enumerate(acquisition.SOURCES, 1):
            for delta, age in ((0, 0), (20, DAY), (40, 8 * DAY)):
                self.visit(
                    uid + delta,
                    "shown",
                    "reply",
                    "result",
                    "second",
                    "guide",
                    "gate",
                    "passed",
                    "connected",
                    "mini",
                    "configured",
                    "styled",
                    "real",
                    source=source,
                    at=NOW - age,
                )
        for uid, key in enumerate(("setup", "premium", "privacy", "value", "later"), 1):
            self.assertTrue(acquisition.mark(self.db, uid, "feedback_" + key, now=NOW))
        combined = self.report(at=NOW)
        self.assertIn("ответы за 7 дней · 5", combined)
        for key, title in acquisition.SOURCES.items():
            text = self.report(key, at=NOW)
            self.assertIn(title, text)
            self.assertIn("Новых /start за 7 дней · <b>2</b>", text)

    def test_open_app_and_saved_style_are_not_mistaken_for_real_commands(self):
        self.visit(1, "shown", "mini", "configured")
        text = self.report("chat")
        self.assertIn("Открыли Mini App · 1 из 1", text)
        self.assertIn("Настроили стиль или автоответ · 1 из 1", text)
        self.assertIn("Применили команду вне демо · 0 из 1", text)
        self.assertNotIn("Повтор команды", text)

    def test_style_usage_measures_its_own_repeat_window_and_never_a_command(self):
        self.visit(1, "configured", "styled")
        self.visit(2, "styled", source="style")
        self.visit(3, "configured")
        for day in (1, 7):
            self.assertFalse(acquisition.mark(self.db, 1, "real", now=NOW + day * DAY))
            self.assertFalse(acquisition.mark(self.db, 3, "styled", now=NOW + day * DAY))
            self.assertTrue(acquisition.mark(self.db, 1, "styled", now=NOW + day * DAY))
            self.assertFalse(acquisition.mark(self.db, 1, "styled", now=NOW + day * DAY + 1))
        self.assertIn("Отправили со стилем в своём чате · 2 из 3", self.report())
        self.assertNotIn("Повтор команды", self.report(at=NOW + 8 * DAY))
        self.assertIn("На вторые сутки · пока нет данных", self.report(at=NOW + 2 * DAY - 1))
        self.assertIn("На вторые сутки · 1 из 2 (50%)", self.report(at=NOW + 2 * DAY))
        self.assertIn("На восьмые сутки · 1 из 1 (100%)", self.report("chat", at=NOW + 8 * DAY))
        self.assertIn("На восьмые сутки · 0 из 1 (0%)", self.report("style", at=NOW + 8 * DAY))

    def test_successful_style_visitors_do_not_get_mistaken_for_abandonment(self):
        for uid in range(1, 21):
            self.visit(uid, "shown", "reply", "result", "styled")
        self.assertNotIn("Что проверить", self.report())

    def test_upgrade_event_columns_without_restarting_old_cohorts(self):
        self.visit(1, "shown", "reply", "result")
        with self.db:
            for column in ("mini", "configured", "styled", "style_day1", "style_day7"):
                self.db.execute(f"ALTER TABLE daruv_acquisition DROP COLUMN {column}")
        for _ in range(2):
            self.assertTrue(acquisition.setup(self.db))
        row = self.db.execute("SELECT started_at,source,reply,mini,configured,styled,style_day1,style_day7 FROM daruv_acquisition").fetchone()
        self.assertEqual(tuple(row), (NOW, "chat", 1, 0, 0, 0, 0, 0))

    def test_optional_tracking_never_commits_or_discards_enclosing_transaction(self):
        self.db.execute("DELETE FROM users WHERE user_id=10")
        self.visit(1, "shown")
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertIn("За неделю новых запусков нет.", self.report())
        self.assertTrue(acquisition.begin(self.db, 10, "split", now=NOW))
        with (
            self.assertLogs("daruv_acquisition", level="WARNING") as logs,
            closing(sqlite3.connect(":memory:")) as empty,
        ):
            self.assertFalse(acquisition.begin(empty, 1, "chat"))
            self.assertFalse(acquisition.mark(empty, 1, "real"))
            self.assertIn("временно недоступна", acquisition.report(empty))
        self.assertNotIn("secret_name", str(logs.output))

    def test_one_out_of_a_thousand_is_neither_zero_nor_one_hundred_percent(self):
        with self.db:
            self.db.executemany(
                "INSERT INTO users(user_id) VALUES (?)",
                ((uid,) for uid in range(150, 1001)),
            )
            self.db.execute(
                "INSERT INTO daruv_acquisition(user_id, source, started_at) SELECT user_id, 'chat', ? FROM users",
                (NOW,),
            )
            self.db.execute("UPDATE daruv_acquisition SET shown=1 WHERE user_id>1")
        self.assertTrue(acquisition.mark(self.db, 2, "reply", now=NOW))
        self.assertIn("999 из 1000 (более 99%)", self.report())
        self.assertIn("1 из 1000 (менее 1%)", self.report())

    def test_two_connections_cannot_replace_the_first_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                create(db)
                barrier = Barrier(2)

                def choose(key):
                    with closing(sqlite3.connect(path)) as other:
                        barrier.wait(timeout=5)
                        return acquisition.mark(other, 1, key, now=NOW)

                self.assertTrue(acquisition.begin(db, 1, "chat", now=NOW))
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(
                        pool.map(choose, ["feedback_setup", "feedback_later"])
                    )
                self.assertEqual(sum(results), 1)
                self.assertIn(
                    "ответы за 7 дней · 1", acquisition.report(db, now=NOW + DAY)
                )
