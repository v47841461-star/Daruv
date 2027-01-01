"""Shared bot and Mini App settings, isolated SQLite accounts and plain text styling."""

import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import daruv_preferences as prefs


class SettingsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.db"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        prefs.ensure(self.db)

    def test_default_and_updated_flags_are_account_specific(self):
        original = {"style": "natural", "outgoing_style": "natural", "sound": False, "history": True}
        expected = {"style": "smart", "outgoing_style": "cute", "sound": True, "history": False}
        self.assertEqual(prefs.settings(self.db, 1), original)
        for key, value in expected.items():
            prefs.save(self.db, 1, key, value)
        prefs.ensure(self.db)
        self.assertEqual(prefs.settings(self.db, 1), expected)
        self.assertEqual(prefs.outgoing_style(self.db, 1), "cute")
        self.assertFalse(prefs.history_enabled(self.db, 1))
        self.assertEqual(prefs.settings(self.db, 2), original)
        with closing(sqlite3.connect(self.path)) as another:
            self.assertEqual(prefs.settings(another, 1), expected)
            prefs.save(another, 1, "history", True)
        self.assertTrue(prefs.history_enabled(self.db, 1))
        self.assertEqual(prefs.settings(self.db, 1), {**expected, "history": True})

    def test_concurrent_updates_leave_unrelated_fields_intact(self):
        expected = {"style": "lazy", "outgoing_style": "gentle", "sound": True, "history": False}
        begin = Barrier(len(expected))

        def update(item):
            with closing(sqlite3.connect(self.path)) as db:
                begin.wait(timeout=5)
                prefs.save(db, 1, *item)

        with ThreadPoolExecutor(max_workers=len(expected)) as pool:
            list(pool.map(update, expected.items()))
        self.assertEqual(prefs.settings(self.db, 1), expected)

    def test_unknown_styles_and_non_boolean_switches_are_never_applied(self):
        before = prefs.settings(self.db, 3)
        for key, value in (
            ("style", "not_a_style"),
            ("outgoing_style", []),
            ("history", 0),
            ("sound", 1),
            ("sound", "false"),
            ("balance", 1000),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                prefs.save(self.db, 3, key, value)
        self.assertEqual(prefs.settings(self.db, 3), before)
        with self.db:
            self.db.execute("INSERT INTO daruv_outgoing_style VALUES (3, 'legacy')")
            self.db.execute("INSERT INTO daruv_preferences VALUES (3, 'legacy', 0)")
        self.assertEqual(prefs.settings(self.db, 3), before)
        self.assertEqual(prefs.outgoing_style(self.db, 3), "natural")

    def test_feedback_replaces_previous_choice_and_events_are_unique_per_user(self):
        prefs.save_feedback(self.db, 1, "settings")
        prefs.save_feedback(self.db, 1, "value")
        prefs.save_feedback(self.db, 2, "value")
        with self.assertRaises(ValueError):
            prefs.save_feedback(self.db, 1, "actual user message")
        self.assertEqual(self.db.execute("SELECT reason FROM daruv_feedback").fetchall(), [("value",)] * 2)
        for uid in (1, 1, 2):
            prefs.record(self.db, uid, "demo")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daruv_activity").fetchone()[0], 2)

    def test_cohorts_count_real_returns_once_and_wait_for_full_days(self):
        day = 86400
        start = 1_800_000_000
        self.db.execute("CREATE TABLE users(user_id INTEGER PRIMARY KEY, created_at INTEGER)")
        self.db.executemany("INSERT INTO users VALUES(?,?)", [(1,start), (2,start), (3,start), (4,start-31*day)])
        for uid in (1, 1, 2, 4):
            prefs.record(self.db, uid, "used_tool", now=start)
        prefs.record(self.db, 1, "opened_share")
        prefs.record(self.db, 1, "opened_share")
        for age in (day, day, 2*day - 1):
            prefs.record(self.db, 1, "used_tool", now=start+age)
        prefs.record(self.db, 3, "used_tool", now=start+day)
        self.assertEqual(prefs.growth(self.db,start+2*day-1)["eligible1"],0)
        self.assertEqual(prefs.growth(self.db,start+2*day), {
            "started":2,"eligible1":2,"returned1":1,"eligible7":0,"returned7":0,"opened":1,
        })
        prefs.record(self.db, 2, "used_tool", now=start+7*day)
        prefs.record(self.db, 1, "used_tool", now=start+8*day)
        self.assertEqual(prefs.growth(self.db,start+8*day-1)["eligible7"],0)
        self.assertEqual(prefs.growth(self.db,start+8*day), {
            "started":2,"eligible1":2,"returned1":1,"eligible7":2,"returned7":1,"opened":1,
        })
        self.assertEqual(prefs.growth(self.db,start+31*day)["started"],0)
        self.assertEqual([r[1] for r in self.db.execute("PRAGMA table_info(daruv_activity)")],["user_id","stage"])

    def test_discovery_day_respects_existing_plan_and_never_changes_lifetime_access(self):
        self.db.executescript("""
            CREATE TABLE users(user_id INTEGER PRIMARY KEY,plus_until INTEGER);
            INSERT INTO users VALUES(1,-1),(2,0),(3,2000);
        """)
        self.assertEqual(prefs.redeem_discovery_day(self.db, 4, 1000), "start_required")
        self.assertEqual(prefs.redeem_discovery_day(self.db, 1, 1000), "forever")
        for uid in (2, 3):
            self.assertEqual(prefs.redeem_discovery_day(self.db, uid, 1000), "granted")
            self.assertEqual(prefs.redeem_discovery_day(self.db, uid, 1000), "already")
        self.assertEqual(dict(self.db.execute("SELECT * FROM users")), {1: -1, 2: 87400, 3: 88400})


class OutgoingStyleTest(unittest.TestCase):
    def test_leave_sensitive_text_urls_and_instructions_unchanged(self):
        samples = (
            "   .calc 42+42",
            "/start welcome",
            "!команда",
            "Документ https://пример.рф/путь",
            "Мой адрес test+hello@example.org",
            "Telegram @daruv_bot",
            "Группа t.me/daruv",
            "Ответь «Хорошо»",
            "Подставь `text`",
            "У меня пожар",
            "Мне стало очень плохо",
            "Мне нужна скорая",
            "Вызови полицию",
            "Я задыхаюсь",
            "Мой пароль в сообщении",
            "Код для входа 51826",
            "Никому не сообщайте код 123-456",
            "Your OTP is 001822",
        )
        for text in samples:
            for style in prefs.STYLES:
                self.assertEqual(prefs.stylize(text, style), text, (style, text))

    def test_preview_matches_native_styling_and_is_deterministic(self):
        result = prefs.render_style_examples(prefs.STYLE_MARKER)
        self.assertNotIn("<", result)
        preview = json.loads(result)
        self.assertEqual(set(preview), set(prefs.STYLES))
        self.assertEqual(preview["natural"], prefs.STYLE_EXAMPLE)
        self.assertEqual(preview, prefs.style_examples())
        for key in prefs.STYLES:
            self.assertEqual(preview[key], prefs.stylize(prefs.STYLE_EXAMPLE, key))

    def test_keep_acronyms_whitespace_and_telegram_utf16_budget(self):
        source = "  Привет маме из МГУ!\n"
        for key in prefs.STYLES:
            styled = prefs.stylize(source, key)
            self.assertTrue(styled.startswith("  "))
            self.assertTrue(styled.endswith("\n"))
            self.assertIn("МГУ", styled)
        for text in ("а" * 4096, "Привет" + "🌸" * 2045):
            self.assertEqual(prefs.stylize(text, "cute"), text)
        self.assertEqual(prefs.stylize("а" * 4097, "bold"), "а" * 4097)


if __name__ == "__main__":
    unittest.main()
