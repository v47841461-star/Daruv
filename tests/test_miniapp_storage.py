"""Exercise the real HTTP backend against an isolated, synthetic Daruv DB."""

import ast
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import zipfile

import daruv_storage as storage
import daruv_ai
from daruv_access import VOTE_URL, access_key, click_key, click_delay_elapsed


ROOT = Path(__file__).resolve().parents[1]


def initialize_bot_schema(paths):
    # Execute only the production Database class: no Telegram bot, token,
    # dependency installation, polling or external requests are started.
    tree = ast.parse((ROOT / "bot.py").read_text())
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Database")
    module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), node], type_ignores=[])
    namespace = {
        "STORAGE": paths,
        "ALLOW_NEW_DATABASE": True,
        "connect_database": storage.connect_database,
        "mark_database_ready": storage.mark_database_ready,
    }
    storage.prepare_storage(paths, allow_create=True)
    exec(compile(ast.fix_missing_locations(module), str(ROOT / "bot.py"), "exec"), namespace)
    db = namespace["Database"]()
    pack = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_pack_init_tables")
    namespace["db"] = db
    exec(compile(ast.fix_missing_locations(ast.Module(body=[pack], type_ignores=[])), str(ROOT / "bot.py"), "exec"), namespace)
    namespace["_pack_init_tables"]()
    daruv_ai.init_schema(db.conn)
    db.conn.execute(
        "INSERT INTO users (user_id, username, full_name, plus_until, balance) VALUES (?, ?, ?, ?, ?)",
        (123, "example", "Example User", -1, 150),
    )
    for uid in (123, 456, 741, 742, 987):
        db.set_setting(access_key(uid), "1")
    db.set_screen_photo("menu", "telegram_photo_fixture")
    db.conn.commit()
    db.conn.close()


class MiniAppStorageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.paths = storage.resolve_storage_paths(project_dir=ROOT, environ={"DATA_DIR": self.temporary.name})
        initialize_bot_schema(self.paths)
        self.environment = mock.patch.dict(os.environ, {
            "DATA_DIR": self.temporary.name,
            "BOT_TOKEN": "daruv-synthetic-test-token",
            "PORT": "0",
        }, clear=True)
        self.environment.start()
        spec = importlib.util.spec_from_file_location("daruv_miniapp_test_instance", ROOT / "daruv_miniapp_server.py")
        self.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.app)
        self.server = self.app.ReusableThreadingHTTPServer(("127.0.0.1", 0), self.app.DaruvMiniAppHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.environment.stop()
        self.temporary.cleanup()

    def auth(self, uid):
        values = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": "Test"})}
        check = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
        secret = hmac.new(b"WebAppData", self.app.BOT_TOKEN.encode(), hashlib.sha256).digest()
        values["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return urlencode(values)

    def request(self, path, *, uid=None, body=None):
        headers = {"X-Init": self.auth(uid)} if uid is not None else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read()
            return response.status, json.loads(data) if "application/json" in response.headers.get("Content-Type", "") else data

    def test_access_required_for_unconfirmed_user(self):
        uid = 678
        self.assertEqual(self.request("/api/me", uid=uid), (200, {"access_required": True}))
        self.assertEqual(self.request("/api/auto", uid=uid)[0], 403)
        self.assertEqual(self.request("/api/preferences", uid=uid, body={})[0], 403)
        code, page = self.request("/rules")
        self.assertEqual(code, 200)
        self.assertIn(b"?start=access", page)

    def test_awards_click_starts_timer_only_for_signed_in_user(self):
        uid = 678
        path = "/api/awards/open"
        self.assertIn(VOTE_URL.encode(), self.request("/awards")[1])
        self.assertEqual(self.request(path, body={})[0], 401)
        self.assertEqual(self.request(path, uid=uid, body={})[0], 200)
        opened = self.app.setting_get(click_key(uid))
        self.assertFalse(click_delay_elapsed(opened, float(opened) + 2.99))
        self.assertTrue(click_delay_elapsed(opened, float(opened) + 3))
        self.assertEqual(self.request(path, uid=uid, body={})[0], 200)
        self.assertEqual(self.app.setting_get(click_key(uid)), opened)
        self.assertIsNone(self.app.setting_get(click_key(uid + 1)))
        self.assertEqual(self.request("/api/me", uid=uid)[1], {"access_required": True})

    def test_existing_users_subscriptions_and_photo_survive_startup(self):
        self.assertEqual(Path(self.app.DB_PATH), self.paths.db_path)
        status, user = self.request("/api/me", uid=123)
        self.assertEqual(status, 200)
        self.assertEqual(user["balance"], 150)
        self.assertEqual(user["plus"]["state"], "forever")
        self.assertNotIn("ny", user)
        with self.app.db_connect() as conn:
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='photo_menu'").fetchone()[0], "telegram_photo_fixture")
        conn.close()

    def test_admin_backup_is_authorized_and_contains_database_and_music(self):
        self.assertEqual(self.request("/api/admin/storage")[0], 401)
        self.assertEqual(self.request("/api/admin/storage", uid=123)[0], 403)
        self.assertEqual(self.request("/api/admin/backup/create", uid=123, body={})[0], 403)
        self.app.music_save(b"ID3 synthetic audio fixture", "test.mp3")
        music_path = self.app.music_info()["path"]
        code, result = self.request("/api/admin/backup/create", uid=self.app.ADMIN_ID, body={})
        self.assertEqual(code, 200)
        self.assertTrue(result["name"].endswith(".zip"))
        code, downloaded = self.request("/api/admin/backup?" + urlencode({"name": result["name"]}), uid=self.app.ADMIN_ID)
        self.assertEqual(code, 200)
        self.assertEqual(downloaded, (self.paths.backup_dir / result["name"]).read_bytes())
        with zipfile.ZipFile(self.paths.backup_dir / result["name"]) as archive:
            self.assertIn("database.sqlite3", archive.namelist())
            self.assertEqual(archive.read("daruv_music/" + music_path.name), b"ID3 synthetic audio fixture")
        code, status = self.request("/api/admin/storage", uid=self.app.ADMIN_ID)
        self.assertEqual((code, status["integrity"], status["users"], status["active_subscriptions"]), (200, "ok", 1, 1))
        self.assertEqual(status["custom_photos"], 1)
        self.assertFalse(status["needs_backup"])
        self.assertEqual(self.request("/api/admin/backup?name=../daruv.db", uid=self.app.ADMIN_ID)[0], 400)

    def test_no_public_backup_download(self):
        self.assertIn(self.request("/backup-file?name=example.zip")[0], (401, 403, 404))
        self.assertIn(self.request("/api/admin/backup/ticket", uid=self.app.ADMIN_ID,
                                   body={"name": "example.zip"})[0], (400, 404))

    def test_discovery_bonus_is_authenticated_atomic_and_one_per_user(self):
        from concurrent.futures import ThreadPoolExecutor

        path = "/api/bonus/redeem"
        self.assertEqual(self.request(path, body={})[0], 401)
        self.assertEqual(self.request(path, uid=987, body={})[0], 404)
        self.assertEqual(self.request(path, uid=123, body={}), (200, {"status": "forever"}))
        existing_end = int(time.time()) + 3600
        with self.app.db_connect() as conn:
            conn.execute("INSERT INTO users(user_id,plus_until) VALUES(?,?),(?,?)",
                         (741, existing_end, 742, 0))

        self.assertEqual(self.request(path, uid=741, body={"user_id": 742})[0], 400)
        with ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(lambda _: self.request(path, uid=741, body={})[1]["status"], range(4)))
        self.assertEqual(outcomes.count("granted"), 1)
        self.assertEqual(outcomes.count("already"), 3)
        before = int(time.time())
        self.assertEqual(self.request(path, uid=742, body={}), (200, {"status": "granted"}))
        self.assertEqual(self.request(path, uid=742, body={}), (200, {"status": "already"}))
        with self.app.db_connect() as conn:
            ends = dict(conn.execute("SELECT user_id,plus_until FROM users WHERE user_id IN (123,741,742)"))
        self.assertEqual(ends[123], -1)
        self.assertEqual(ends[741], existing_end + 86400)
        self.assertTrue(before + 86400 <= ends[742] <= int(time.time()) + 86400)

    def test_settings_and_feedback_are_owner_scoped(self):
        self.assertEqual(self.request("/api/preferences", uid=123, body={"key":"style","value":"funny"})[0], 200)
        self.assertEqual(self.request("/api/me", uid=123)[1]["preferences"]["style"], "funny")
        self.assertEqual(self.request("/api/me", uid=456)[1]["preferences"]["style"], "natural")
        for reason in ("cost", "other_bot"):
            self.assertEqual(self.request("/api/feedback", uid=123, body={"reason":reason})[0], 200)
        self.assertEqual(self.request("/api/feedback", uid=123, body={"reason":"anything"})[0], 400)
        with self.app.db_connect() as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT * FROM daruv_feedback")], [(123,"other_bot")])
        conn.close()

    def test_outgoing_style_requires_its_own_opt_in(self):
        path = "/api/preferences"
        self.assertEqual(self.request(path, uid=123, body={"key":"style","value":"funny"})[0], 200)
        self.assertEqual(self.request("/api/me", uid=123)[1]["preferences"]["outgoing_style"], "natural")
        self.assertEqual(self.request(path, body={"key":"outgoing_style","value":"funny"})[0], 401)
        self.assertEqual(self.request(path, uid=123, body={"key":"outgoing_style","value":[]})[0], 400)
        self.assertEqual(self.request(path, uid=123, body={"key":"outgoing_style","value":"funny"})[1]["outgoing_style"], "funny")
        self.assertEqual(self.request("/api/me", uid=456)[1]["preferences"]["outgoing_style"], "natural")
        self.assertEqual(self.request(path, uid=123, body={"key":"outgoing_style","value":"natural"})[1]["outgoing_style"], "natural")

    def test_text_replies_are_free_and_owner_scoped(self):
        self.assertEqual(self.request("/api/auto")[0], 401)
        code, result = self.request("/api/auto", uid=456, body={"section":"home", "text":"Скоро вернусь"})
        self.assertEqual(code, 200)
        self.assertTrue(result["mode"]["delayed"])
        self.assertEqual(result["mode"]["delay_minutes"], 5)
        self.assertFalse(self.request("/api/auto", uid=123)[1]["mode"]["delayed"])
        self.assertFalse(self.request("/api/auto", uid=456, body={"section":"home", "text":" "})[1]["mode"]["delayed"])

    def test_retired_ai_routes_never_call_provider(self):
        with mock.patch.object(daruv_ai,"complete") as provider:
            self.assertEqual(self.request("/api/auto", uid=123, body={"section":"ai","allowed":True})[0],400)
            self.assertEqual(self.request("/api/ai/test", uid=123, body={"text":"Hello"})[0],404)
            provider.assert_not_called()

    def test_seasonal_admin_route_is_removed(self):
        self.assertEqual(self.request("/api/admin/theme", uid=self.app.ADMIN_ID, body={"ny": True})[0], 404)


if __name__ == "__main__":
    unittest.main()
