"""Offline upgrades from synthetic, pre-update Daruv SQLite data.

The fixture is a hand-written subset of the old schema. Neither an old bot
nor a developer's real DB, secrets, Telegram session or uploads are needed.
"""

import importlib.util
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import daruv_storage as storage
from daruv_access import migrate_access

PROJECT = Path(__file__).resolve().parents[1]
DAY = 86400

# Keep this independent of Database._init_tables: a fixture created through
# the current bot would miss backwards-incompatible startup migrations.
SCHEMA = """
    PRAGMA journal_mode=WAL;
    PRAGMA wal_autocheckpoint=0;
    CREATE TABLE users (
        user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', full_name TEXT DEFAULT '',
        business_connection_id TEXT, is_connected INTEGER DEFAULT 0, plus_until INTEGER DEFAULT 0,
        stars_spent INTEGER DEFAULT 0, balance INTEGER DEFAULT 0, referrer_id INTEGER,
        ref_verified INTEGER DEFAULT 0, ref_earned INTEGER DEFAULT 0, last_menu_msg_id INTEGER,
        created_at INTEGER DEFAULT 0, trial_used INTEGER DEFAULT 0, trial_until INTEGER DEFAULT 0
    );
    CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE star_payments (
        telegram_charge_id TEXT PRIMARY KEY NOT NULL, provider_charge_id TEXT NOT NULL DEFAULT '',
        user_id INTEGER NOT NULL, invoice_payload TEXT NOT NULL, currency TEXT NOT NULL,
        amount INTEGER NOT NULL CHECK(amount>0), referral_user_id INTEGER,
        referral_amount INTEGER NOT NULL DEFAULT 0, processed_at INTEGER NOT NULL
    );
    CREATE TABLE balance_purchases (
        request_id TEXT PRIMARY KEY NOT NULL, user_id INTEGER NOT NULL, plan_key TEXT NOT NULL,
        amount INTEGER NOT NULL CHECK(amount>0), processed_at INTEGER NOT NULL
    );
    CREATE TABLE pk_scheduled (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
        text TEXT NOT NULL, run_at INTEGER NOT NULL, kind TEXT NOT NULL
    );
    CREATE TABLE cached_messages (
        business_connection_id TEXT NOT NULL, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
        owner_id INTEGER NOT NULL, sender_id INTEGER NOT NULL, sender_username TEXT DEFAULT '',
        sender_name TEXT DEFAULT '', content_type TEXT DEFAULT 'text', text_content TEXT DEFAULT '',
        file_id TEXT, created_at INTEGER NOT NULL, PRIMARY KEY(business_connection_id,chat_id,message_id)
    );
    CREATE TABLE daruv_preferences(user_id INTEGER PRIMARY KEY, style TEXT DEFAULT 'natural', sound INTEGER DEFAULT 0);
    CREATE TABLE daruv_paused_history(user_id INTEGER PRIMARY KEY);
    CREATE TABLE daruv_auto_mode (
        owner_id INTEGER PRIMARY KEY, inactive INTEGER NOT NULL, delayed INTEGER NOT NULL,
        text TEXT NOT NULL, since_ts INTEGER NOT NULL
    );
    CREATE TABLE promo_cash (
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, amount INTEGER NOT NULL CHECK(amount>=8000),
        requested INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
        handle TEXT NOT NULL DEFAULT '', resolved INTEGER
    );
    INSERT INTO settings VALUES
        ('awards:n_1604:access:11', '1'), ('awards:n_1604:access:12', '1'),
        ('awards:n_1604:access:13', '1'), ('awards:n_1604:access:14:notice', '1'),
        ('price_7d','37'), ('menu_photo_id','fixture-menu'), ('photo_connect','fixture-connect'),
        ('sub_channel_id','@fixture_channel'), ('music_name','Fixture'), ('music_type','audio/mpeg'),
        ('music_v','72');
    INSERT INTO daruv_preferences VALUES (11,'cute',1);
    INSERT INTO daruv_paused_history VALUES (12);
    INSERT INTO daruv_auto_mode VALUES (11,0,1,'Тестовый автоответ',1);
    INSERT INTO promo_cash(owner,amount,requested,state) VALUES (12,8000,1,'paid');
"""

ASSETS = {
    "daruv_music/track.bin": b"fixture only",
    "uploads/test.dat": b"sample upload",
    "media/example/sample.bin": b"sample attachment",
}


class Upgrade(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.live = self.root / "persistent"
        self.now = int(time.time())
        # Keep even implicit legacy detection inside this test's own directory.
        for filename in ("bot.py", "daruv_miniapp_server.py"):
            shutil.copyfile(PROJECT / filename, self.root / filename)
        for name in ("socket.socket.connect", "socket.getaddrinfo"):
            blocked = stack.enter_context(patch(name, side_effect=AssertionError("network disabled")))
            stack.callback(blocked.assert_not_called)

    def seed(self, source):
        source.parent.mkdir(parents=True, exist_ok=True)
        for name, content in ASSETS.items():
            path = source.parent / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        conn = sqlite3.connect(source)
        self.addCleanup(conn.close)
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # All account and payment rows now live only in the open WAL. A plain
        # file copy would pass integrity_check and silently lose these users.
        with conn:
            conn.executemany(
                "INSERT INTO users(user_id,business_connection_id,is_connected,plus_until,"
                "stars_spent,balance,referrer_id,ref_verified,ref_earned,trial_used,trial_until) "
                "VALUES(?,?,1,?,?,?,?,?,?,?,?)",
                [
                    (11, "business", self.now + 10 * DAY, 70, 80, 12, 1, 0, 1, self.now - DAY),
                    (12, "lifetime", -1, 0, 5, None, 0, 5, 0, 0),
                    (13, "used", self.now - 1, 0, 0, None, 0, 0, 1, self.now - 1),
                    (14, "new", 0, 0, 0, None, 0, 0, 0, 0),
                    (15, "trial", self.now + 1800, 0, 0, None, 0, 0, 1, self.now + 1800),
                ],
            )
            conn.execute(
                "INSERT INTO star_payments VALUES('old-charge','provider',11,'daruv_plus:30d','XTR',50,12,5,?)",
                (self.now - 21 * DAY,),
            )
            conn.execute("INSERT INTO balance_purchases VALUES('old-order',11,'7d',20,?)", (self.now - DAY,))
            conn.execute("INSERT INTO pk_scheduled VALUES(7,11,11,'Тест',?,'remind')", (self.now + DAY,))
            conn.executemany(
                "INSERT INTO cached_messages VALUES('business',21,?,11,21,'peer','Тест','photo',"
                "'Пример','legacy-file',?)",
                [(1, self.now - DAY), (2, self.now - 30 * DAY)],
            )
        return conn

    @contextmanager
    def start(self, data_dir, *, legacy_path=None):
        """Re-run both current entry points' real bootstrap, never polling or listening."""
        env = {
            "DARUV_DATA_DIR": str(data_dir),
            "DARUV_REQUIRE_EXISTING_DB": "1",
            "DARUV_ALLOW_NEW_DATABASE": "0",
            "DARUV_ADMIN_ID": "999",
            "DARUV_AUTO_INSTALL": "0",
            "BOT_TOKEN": "",
        }
        if legacy_path is not None:
            env["LEGACY_DB_PATH"] = str(legacy_path)
        with ExitStack() as stack, patch.dict(os.environ, env, clear=True):
            def load(name):
                spec = importlib.util.spec_from_file_location("_upgrade_" + name, self.root / (name + ".py"))
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                stack.callback(sys.modules.pop, spec.name)
                spec.loader.exec_module(module)
                self.assertEqual(module.STORAGE.db_path, data_dir / "daruv.db")
                return module

            bot = load("bot")
            stack.callback(bot.db.conn.close)
            web = load("daruv_miniapp_server")
            stack.callback(web._promo_workers.shutdown)
            yield bot, web

    def check_accounts(self, bot, web, balance=80):
        db = bot.db
        self.assertEqual(db.get_user_by_connection("business")["user_id"], 11)
        for uid in (11, 12, 13):
            self.assertTrue(bot.has_onboarding_access(uid))
            self.assertEqual(web.setting_get(web.access_key(uid)), "1")
        self.assertFalse(bot.has_onboarding_access(14))  # A notice was never a grant.
        self.assertIsNone(web.setting_get(web.access_key(14)))

        # Replay old Telegram updates and balance callbacks at today's prices.
        receipt = db.apply_stars_payment(
            charge_id="old-charge", user_id=11, payload="daruv_plus:30d",
            currency="XTR", amount=50, provider_charge_id="provider",
        )
        self.assertTrue(receipt["duplicate"])
        order = db.purchase_plus_with_balance(11, "7d", "old-order", expected_price=37)
        self.assertEqual((order["duplicate"], order["price"]), (True, 20))
        self.assertEqual(tuple(db.conn.execute(
            "SELECT referral_user_id,referral_amount FROM star_payments WHERE telegram_charge_id='old-charge'"
        ).fetchone()), (12, 5))
        self.assertEqual(db.get_user(11)["stars_spent"], 70)
        self.assertEqual(db.get_user(12)["ref_earned"], 5)
        self.assertEqual(db.get_user(12)["balance"], 5)
        self.assertEqual(db.count_verified_referrals(12), 1)
        self.assertEqual(db.get_user(11)["balance"], balance)
        self.assertEqual(db.get_user(11)["plus_until"], self.now + 10 * DAY)
        self.assertEqual(db.get_user(12)["plus_until"], -1)
        for uid in (11, 12, 13, 15):
            self.assertFalse(db.try_use_trial(uid))
            self.assertEqual(db.has_plus(uid), uid != 13)
            self.assertEqual(web.has_plus(uid), uid != 13)
        self.assertFalse(web.api_me({"id": 13})["trial_eligible"])
        trial = web.api_me({"id": 15})["plus"]
        self.assertEqual((trial["trial"], trial["until"]), (True, self.now + 1800))
        self.assertEqual(web.api_me({"id": 12})["plus"]["state"], "forever")
        self.assertFalse(web.api_me({"id": 12})["preferences"]["history"])

        profile = web.api_me({"id": 11})
        self.assertTrue(profile["connected"])
        self.assertEqual(profile["balance"], balance)
        self.assertEqual(profile["preferences"]["style"], "cute")
        self.assertTrue(profile["preferences"]["sound"])
        self.assertEqual(profile["auto"]["mode"]["text"], "Тестовый автоответ")
        self.assertEqual(profile["prices"]["7d"], 37)
        self.assertEqual(db.get_plan_price("7d"), 37)
        self.assertEqual(db.get_screen_photo("menu"), "fixture-menu")
        self.assertEqual(db.get_screen_photo("connect"), "fixture-connect")
        self.assertEqual(db.get_setting("sub_channel_id"), "@fixture_channel")
        self.assertEqual(profile["music"], {"name": "Fixture", "v": 72})
        for name, content in ASSETS.items():
            self.assertEqual((bot.STORAGE.data_dir / name).read_bytes(), content)
        self.assertEqual([tuple(r) for r in bot.reminders.upcoming(db.conn, 11)], [(7, self.now + DAY, "Тест")])
        self.assertEqual([tuple(r) for r in db.conn.execute("SELECT owner,amount,state FROM promo_cash")],
                         [(12, 8000, "paid")])
        self.assertEqual(storage.storage_status(bot.STORAGE)["integrity"], "ok")

    def test_auto_migrate_open_wal_then_restart_without_reimport(self):
        source = self.root / "daruv_bot.db"
        old = self.seed(source)
        before = list(old.iterdump())
        self.assertGreater(Path(str(source) + "-wal").stat().st_size, 0)
        with self.start(self.live) as (bot, web):
            self.check_accounts(bot, web)
            conn = bot.db.conn
            # Only fresh messages, with no unverified legacy attachment IDs.
            self.assertEqual([tuple(r) for r in conn.execute(
                "SELECT owner_id,chat_id,message_id,text_content,file_id FROM chat_log"
            )], [(11, 21, 1, "Пример", None)])
            self.assertEqual(web.api_me({"id": 11})["chats"], 1)
            with conn:
                conn.execute("DELETE FROM chat_log WHERE owner_id=11")
            bot.db.add_balance(11, 2)
        with self.start(self.live) as (bot, web):
            self.check_accounts(bot, web, balance=82)
            self.assertEqual(bot.db.conn.execute("SELECT count(*) FROM chat_log").fetchone()[0], 0)
            self.assertEqual(web.api_me({"id": 11})["chats"], 0)
        self.assertEqual(list(old.iterdump()), before)

    def test_revoked_access_stays_revoked_across_restart_and_restore(self):
        self.seed(self.live / "daruv.db").close()
        with self.start(self.live) as (bot, web):
            self.assertTrue(bot.has_onboarding_access(11))
            bot.db.set_setting(bot.access_key(11), None)
            self.assertIsNone(web.setting_get(web.access_key(11)))
            archive = bot.create_database_backup_if_due(force=True)

        dest = storage.resolve_storage_paths(project_dir=self.root, environ={"DARUV_DATA_DIR": "recovered"})
        storage.restore_backup(dest, archive)
        for directory in (self.live, dest.data_dir):
            with self.subTest(directory=directory.name), self.start(directory) as (bot, web):
                self.assertFalse(bot.has_onboarding_access(11))
                self.assertIsNone(web.setting_get(web.access_key(11)))
                self.assertTrue(bot.has_onboarding_access(12))
                self.assertIsNotNone(web.setting_get(web.access_key(12)))
                self.assertEqual(bot.db.get_user(11)["plus_until"], self.now + 10 * DAY)

    def test_failed_grant_import_can_retry_without_partial_access(self):
        old = self.seed(self.live / "daruv.db")
        # A failed write must roll back both the grants and the one-time marker.
        old.executescript("""
            CREATE TRIGGER reject_grant BEFORE INSERT ON settings
            WHEN NEW.key='onboarding:access:12'
            BEGIN SELECT RAISE(ABORT,'simulated write failure'); END;
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated write failure"):
            migrate_access(old)
        self.assertFalse(old.in_transaction)
        self.assertIsNone(old.execute("SELECT key FROM settings WHERE key GLOB 'onboarding:access:*'").fetchone())
        old.execute("DROP TRIGGER reject_grant")
        old.close()
        with self.start(self.live) as (bot, web):
            self.check_accounts(bot, web)

    def test_missing_or_ambiguous_source_never_becomes_a_new_empty_install(self):
        with self.assertRaises(storage.StorageError), self.start(self.live):
            self.fail("Startup must require an existing installation")
        self.assertFalse((self.live / "daruv.db").exists())
        first = self.seed(self.root / "daruv.db")
        second = self.seed(self.root / "daruv_bot.db")
        with second:
            second.execute("UPDATE users SET balance=123 WHERE user_id=11")
        with self.assertRaises(storage.StorageError), self.start(self.live):
            self.fail("Startup must not guess between two possible live databases")
        self.assertFalse((self.live / "daruv.db").exists())
        with self.start(self.live, legacy_path=self.root / "daruv_bot.db") as (bot, web):
            self.check_accounts(bot, web, balance=123)
        self.assertEqual(first.execute("SELECT balance FROM users WHERE user_id=11").fetchone()[0], 80)

    def test_in_place_upgrade_backup_and_recovery_with_new_and_old_stars(self):
        self.seed(self.live / "daruv.db").close()
        topup = {
            "charge_id": "post-upgrade", "user_id": 11, "payload": "daruv_topup:40",
            "currency": "XTR", "amount": 40,
        }
        with self.start(self.live) as (bot, web):
            self.check_accounts(bot, web)
            self.assertTrue(bot.db.apply_stars_payment(**topup)["applied"])
            archive = Path(bot.create_database_backup_if_due(force=True))
            self.assertTrue(archive.is_file())
            self.assertIsNone(bot.create_database_backup_if_due())
            bot.db.add_balance(11, 9)
            bot.db.set_plan_price("7d", 99)
            bot.prefs.save(bot.db.conn, 12, "history", True)

        recovered = storage.resolve_storage_paths(project_dir=self.root, environ={"DARUV_DATA_DIR": "recovered"})
        storage.restore_backup(recovered, archive)
        with self.assertRaises(storage.StorageError):
            storage.restore_backup(recovered, archive)
        with self.start(recovered.data_dir) as (bot, web):
            self.assertTrue(bot.db.apply_stars_payment(**topup)["duplicate"])
            self.check_accounts(bot, web, balance=120)
            self.assertEqual([(r["method"], r["amount"]) for r in bot.db.recent_payments(11)],
                             [("stars", 40), ("balance", 20), ("stars", 50)])

    def test_restore_earlier_database_only_backup_before_new_columns_existed(self):
        archive = self.root / "old-backup.db"
        with closing(sqlite3.connect(archive)) as old:
            old.executescript("""
                CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE users(
                    user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, business_connection_id TEXT,
                    is_connected INTEGER, plus_until INTEGER, stars_spent INTEGER, last_menu_msg_id INTEGER,
                    created_at INTEGER
                );
                CREATE TABLE mutes(owner_id INTEGER, chat_id INTEGER, until_ts INTEGER, notice_msg_id INTEGER,
                                   PRIMARY KEY(owner_id,chat_id));
                INSERT INTO users VALUES(11,'example','Тест','business',1,-1,200,4,1);
                INSERT INTO settings VALUES('awards:n_1604:access:11','1');
                INSERT INTO mutes VALUES(11,21,0,8);
            """)
        dest = storage.resolve_storage_paths(project_dir=self.root, environ={"DARUV_DATA_DIR": str(self.live)})
        storage.restore_backup(dest, archive)
        for _ in range(2):
            with self.start(self.live) as (bot, web):
                user = bot.db.get_user(11)
                self.assertTrue(bot.has_onboarding_access(11))
                self.assertEqual(web.api_me({"id": 11})["plus"]["state"], "forever")
                self.assertEqual((user["stars_spent"], user["last_menu_msg_id"]), (200, 4))
                self.assertEqual((user["balance"], user["trial_used"], user["trial_until"]), (0, 0, 0))
                mute = bot.db.get_mute(11, 21)
                self.assertEqual((mute["notice_msg_id"], mute["hard"], mute["revision"]), (8, 0, ""))


if __name__ == "__main__":
    unittest.main()
