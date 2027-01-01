"""Both editions use the same local-only deployment checks."""

import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path

import daruv_config as config
from daruv_storage import MARKER, StorageError


class Configuration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings = {
            "DARUV_ADMIN_ID": "999",
            "BOT_TOKEN": "123456:" + ("sample_" * 5),
            "MINIAPP_URL": "https://demo.invalid",
            "DARUV_DATA_DIR": str(self.root / "volume"),
            "DARUV_ALLOW_NEW_DATABASE": "1",
        }

    def check(self, **change):
        body = StringIO()
        with redirect_stdout(body):
            result = config.preflight({**self.settings, **change}, self.root)
        self.assertNotIn(self.settings["BOT_TOKEN"], body.getvalue())
        return result, body.getvalue()

    def test_explicit_owner_on_redeployment(self):
        config.require_owner("@DaRuV_bot", {})
        config.require_owner("other_bot", self.settings)
        self.assertEqual(config.admin_id(self.settings), 999)
        with self.assertRaises(RuntimeError):
            config.require_owner("other_bot", {})
        for invalid in ("+", "1-1", "0", "0.5", "99" * 10, "-1", "oops"):
            self.assertTrue(self.check(DARUV_ADMIN_ID=invalid)[0])

    def test_check_does_not_create_storage_or_contact_telegram(self):
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.check(DARUV_REQUIRE_EXISTING_DB="1")[0], 1)
        self.assertEqual(self.check(BOT_TOKEN="")[0], 1)
        self.assertEqual(self.check(PORT="65536")[0], 1)
        self.assertEqual(self.check(BOT_USERNAME="other_bot", DARUV_ADMIN_ID="")[0], 1)
        for url in (
            "http://example.test",
            "https://user:pass@demo.invalid",
            "https://example.test?data=x",
            "https://bad host/",
            "https://example.test:0",
            "https://x#part",
            "https://[bad",
        ):
            self.assertFalse(config.https_base(url))
            self.assertEqual(self.check(MINIAPP_URL=url)[0], 1)
        self.assertFalse(list(self.root.iterdir()))

    def test_existing_database_priority_and_loss_detection(self):
        data = self.root / "volume"
        data.mkdir()
        (data / MARKER).write_text("{}")
        self.assertEqual(self.check()[0], 1)
        db = data / "daruv.db"
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("CREATE TABLE users(user_id INTEGER)")
            self.assertEqual(self.check()[0], 1)
            conn.execute("CREATE TABLE settings(key,value)")
        self.assertEqual(self.check(DARUV_REQUIRE_EXISTING_DB="1")[0], 0)

    def test_legacy_sources_are_checked_without_copying(self):
        db = self.root / "daruv.db"
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript(
                "CREATE TABLE users(user_id INTEGER);CREATE TABLE settings(key,value)"
            )
        self.assertIn("старая база", config.check_storage(self.settings, self.root))
        (self.root / "daruv_bot.db").write_bytes(db.read_bytes())
        with self.assertRaises(StorageError):
            config.check_storage(self.settings, self.root)
        self.assertEqual(self.check(LEGACY_DB_PATH=str(db))[0], 0)
        self.assertFalse((self.root / "volume").exists())
