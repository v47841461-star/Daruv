"""Exercise the actual local Mini App server with a disposable DB and fake Telegram."""

import gzip
import hashlib
import hmac
import importlib.util
import io
import json
import os
import sqlite3
import time
import unittest
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from daruv_access import access_key

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "test-only"
ADMIN = 1101
ALICE = 1102
BOB = 1103
GUEST = 1104
PEER = 2101


def launch(uid=ALICE, *, when=None, token=TOKEN):
    fields = {
        "auth_date": str(int(time.time()) if when is None else when),
        "query_id": "not-a-real-launch",
        "user": json.dumps({"id": uid, "first_name": "Алиса"}, ensure_ascii=False),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", token.encode(), hashlib.sha256)
    fields["hash"] = hmac.digest(secret, check.encode(), hashlib.sha256).hex()
    return urlencode(fields)


SCHEMA = """
    CREATE TABLE users (
        user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', full_name TEXT DEFAULT '',
        business_connection_id TEXT, is_connected INTEGER DEFAULT 0,
        plus_until INTEGER DEFAULT 0, stars_spent INTEGER DEFAULT 0,
        balance INTEGER DEFAULT 0, referrer_id INTEGER, ref_verified INTEGER DEFAULT 0,
        trial_used INTEGER DEFAULT 0, trial_until INTEGER DEFAULT 0, created_at INTEGER DEFAULT 0
    );
    CREATE TABLE settings (key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE star_payments (
        user_id INTEGER, invoice_payload TEXT, currency TEXT, amount INTEGER, processed_at INTEGER
    );
    CREATE TABLE afk_status(owner_id INTEGER PRIMARY KEY, reason TEXT, since_ts INTEGER);
    CREATE TABLE chat_peers(
        owner_id INTEGER,chat_id INTEGER,username TEXT,name TEXT,last_ts INTEGER,
        PRIMARY KEY(owner_id,chat_id)
    );
    CREATE TABLE chat_log(
        owner_id INTEGER,chat_id INTEGER,message_id INTEGER,is_out INTEGER,content_type TEXT,
        text_content TEXT,file_id TEXT,ts INTEGER,deleted INTEGER,edited INTEGER,
        PRIMARY KEY(owner_id,chat_id,message_id)
    );
"""


def load_test_server(root):
    """Isolate module-level initialization from other tests, tokens, and live DBs."""
    with closing(sqlite3.connect(root / "daruv.db")) as conn:
        conn.executescript(SCHEMA)
    spec = importlib.util.spec_from_file_location("backend_test_server", ROOT / "daruv_miniapp_server.py")
    app = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "DARUV_DATA_DIR": str(root),
            "DB_PATH": "daruv.db",
            "BACKUP_DIR": "copies",
            "BOT_TOKEN": TOKEN,
            "BOT_USERNAME": "test_daruv_bot",
            "DARUV_ADMIN_ID": str(ADMIN),
            "MINIAPP_URL": "https://test.invalid",
            "PORT": "0",
        },
    ):
        spec.loader.exec_module(app)
    return app


class BackendHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.app = load_test_server(Path(temp.name))
        no_network = patch.object(cls.app, "urlopen", side_effect=AssertionError("No live Telegram in tests"))
        cls.forbid_network = no_network.start()
        cls.addClassCleanup(no_network.stop)
        cls.server = cls.app.start_background_server("127.0.0.1", 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.forbid_network.reset_mock()
        self.addCleanup(self.forbid_network.assert_not_called)
        now = int(time.time())
        with closing(self.app.db_connect()) as conn, conn:
            for table in (
                "users",
                "settings",
                "chat_peers",
                "chat_log",
                "daruv_activity",
                "daruv_preferences",
                "daruv_outgoing_style",
                "daruv_paused_history",
                "daruv_feedback",
                "afk_status",
                "pk_share_links",
                "daruv_auto_mode",
                "daruv_auto_timing",
                "daruv_auto_pending",
            ):
                conn.execute("DELETE FROM " + table)
            conn.executemany(
                "INSERT INTO users(user_id,username,created_at) VALUES (?,?,?)",
                [(ALICE, "alice", now), (BOB, "bob", now - 9 * 86400), (GUEST, "", now)],
            )
            conn.execute(
                "UPDATE users SET plus_until=?,trial_used=1,trial_until=?,business_connection_id='test',"
                "is_connected=1 WHERE user_id=?",
                (now + 3600, now + 3600, ALICE),
            )
            conn.executemany(
                "INSERT INTO settings VALUES (?,'1')", [(access_key(uid),) for uid in (ALICE, BOB)]
            )
            conn.execute("INSERT INTO chat_peers VALUES(?,?,'peer','Пётр',?)", (ALICE, PEER, now))
            conn.executemany(
                "INSERT INTO chat_log VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    (ALICE, PEER, 4, 0, "photo", "первое", "allowed", now, 1, 0),
                    (ALICE, PEER, 5, 1, "text", "второе", "hidden", now, 0, 0),
                    (BOB, PEER, 6, 0, "photo", "чужое", "foreign", now, 1, 0),
                ],
            )

    @classmethod
    def request(cls, path, *, uid=None, method="GET", headers=None, data=None):
        headers = dict(headers or {})
        if uid is not None:
            headers["X-Init"] = launch(uid)
        if data is not None and not isinstance(data, bytes):
            headers.setdefault("Content-Type", "application/json")
            data = json.dumps(data).encode("utf-8")
        with closing(HTTPConnection("127.0.0.1", cls.server.server_port, timeout=8)) as client:
            client.request(method, path, data, headers)
            result = client.getresponse()
            content = result.read()
            if content and result.getheader("Content-Type", "").startswith("application/json"):
                content = json.loads(content)
            return result.status, result.headers, content

    def post(self, path, body, uid=ALICE):
        status, _, content = self.request(path, uid=uid, method="POST", data=body)
        return status, content

    def test_prepared_results_are_personal_and_cannot_message_a_destination(self):
        path = "/api/prepare"
        data = {"kind": "teams", "text": "1. Мила, Саша\n2. Аня, Лёва <3"}
        with patch.object(self.app, "tg_post", return_value={"ok": True, "result": {"id": "prepared"}}) as send:
            self.assertEqual(self.post(path, data, uid=None)[0], 401)
            for bad in (dict(data, user_id=BOB), dict(data, kind="photo"), dict(data, text="   "),
                        dict(data, text="x" * 2001), dict(data, kind=[]), dict(data, text={"secret": 1}),
                        dict(data, text="\u202eabc"), dict(data, kind="hug", text="x" * 101)):
                self.assertEqual(self.post(path, bad)[0], 400)
            send.assert_not_called()
            self.assertEqual(self.post(path, data), (200, {"id": "prepared"}))
            method, details = send.call_args.args
            self.assertEqual(method, "savePreparedInlineMessage")
            self.assertEqual(details["user_id"], ALICE)
            self.assertNotIn("chat_id", details)
            self.assertFalse(details.get("allow_channel_chats"))
            result = details["result"]
            self.assertEqual(result["input_message_content"]["message_text"], data["text"])
            self.assertNotIn("parse_mode", result["input_message_content"])
            link = result["reply_markup"]["inline_keyboard"][0][0]["url"]
            self.assertEqual(link, f"https://t.me/{self.app.BOT_USERNAME}?start=try_teams")
            self.assertEqual(self.post(path, {"kind":"hug","text":"<3 & я"}, uid=BOB)[0], 200)
            result = send.call_args.args[1]["result"]
            self.assertEqual(result["type"], "mpeg4_gif")
            self.assertEqual(result["mpeg4_url"], "https://test.invalid/hug.mp4")
            self.assertIn("&lt;3 &amp; я", result["caption"])
            self.assertEqual(send.call_args.args[1]["user_id"], BOB)
            send.return_value = {"ok": False, "description": "sensitive"}
            self.assertEqual(self.post(path, data), (502, {"error":"preview"}))
            with patch.object(self.app, "_PREVIEW_WINDOW", self.app._RequestWindow(1, 60)):
                self.assertEqual(self.post(path, data)[0], 502)
                self.assertEqual(self.post(path, data)[0], 429)
            with closing(self.app.db_connect()) as conn, conn:
                conn.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
            send.reset_mock()
            self.assertEqual(self.post(path, data)[0], 403)
            send.assert_not_called()

    def test_public_assets_are_served_from_source_and_support_ranges(self):
        code, headers, data = self.request("/", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Encoding"], "gzip")
        self.assertEqual(gzip.decompress(data), self.app.HTML_BYTES)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        for asset in ("logo.png", "dice.webp", "mascot.webp", "props.webp", "hug.mp4", "hug-cover.jpg"):
            expected = (ROOT / "web" / asset).read_bytes()
            code, headers, data = self.request("/" + asset, headers={"Range": "bytes=1-10"})
            self.assertEqual(code, 206)
            self.assertEqual(headers["Content-Range"], f"bytes 1-10/{len(expected)}")
            self.assertEqual(data, expected[1:11])
        for i in range(1, 6):
            name = f"Daruv-{i}.mp4"
            self.assertEqual(self.request("/" + name)[2], (ROOT / name).read_bytes())
        self.assertEqual(self.request("/healthz")[2]["status"], "ok")
        page = self.request("/access")[2].decode()
        self.assertIn("/start", page)
        self.assertIn("https://t.me/test_daruv_bot?start=connect", page)
        self.assertIn(".split", page)
        rules = self.request("/rules")[2].decode()
        self.assertIn("https://t.me/test_daruv_bot?start=privacy", rules)
        self.assertIn("Данные и доступ", rules)

    def test_only_public_partner_banners_are_cross_origin_downloads(self):
        web_origin = {"Origin": "https://web.telegram.org"}
        for i in range(1, 6):
            name = f"Daruv-{i}.mp4"
            expected = (ROOT / name).read_bytes()
            for method, part in (("GET", False), ("HEAD", False), ("GET", True)):
                headers = {**web_origin, "Range": "bytes=1-8"} if part else web_origin
                status, received, data = self.request("/" + name, method=method, headers=headers)
                self.assertEqual(status, 206 if part else 200)
                self.assertEqual(received["Content-Type"], "video/mp4")
                self.assertEqual(received["Access-Control-Allow-Origin"], "*")
                self.assertNotIn("Access-Control-Allow-Credentials", received)
                self.assertEqual(received["Content-Disposition"], f'attachment; filename="{name}"')
                self.assertEqual(data, b"" if method == "HEAD" else expected[1:9] if part else expected)
        for path in (
            "/",
            "/logo.png",
            "/dice.webp",
            "/partners",
            "/api/me",
            "/api/chats",
            "/api/admin/users",
            "/api/partners",
            "/photo/closedtoken",
            "/Daruv-6.mp4",
        ):
            with self.subTest(path=path):
                _, headers, _ = self.request(path, headers=web_origin, uid=ADMIN)
                self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_public_routes_do_not_return_the_mini_app_for_bad_downloads_or_private_paths(self):
        for path in (
            "/dl-file",
            "/dl-file/",
            "/dl-file/abc",
            "/dl-file/" + "x" * 44,
            "/Daruv-6.mp4",
            "/backup-file?name=daruv.db",
            "/data/daruv.db",
            "/bot.py",
            "/web/app.js",
        ):
            with self.subTest(path=path):
                code, headers, _ = self.request(path)
                self.assertEqual(code, 404)
                self.assertIn("no-store", headers["Cache-Control"])
        for path in ("/", "/?tab=commands", "/partners", "/partners?rules", "/partners?banners"):
            code, _, html = self.request(path)
            self.assertEqual(code, 200)
            self.assertEqual(html, self.app.PARTNER_BYTES if "partners" in path else self.app.HTML_BYTES)
        self.assertEqual(self.request("/api/partners", uid=GUEST)[0], 200)
        self.assertEqual(self.request("/api/chats", uid=GUEST)[0], 403)
        self.assertEqual(self.request("/api/partners")[0], 401)
        self.assertEqual(self.request("/api/share/create", method="POST", data={"kind": "photo"})[0], 401)

    def test_temporary_video_http_only_serves_a_live_token_without_exposing_metadata(self):
        downloads = self.app.daruv_downloads
        with TemporaryDirectory() as tmp:
            vault = TemporaryDirectory(dir=tmp)
            with (
                vault,
                patch.object(downloads, "_files", {}),
                patch.object(downloads, "_folder", vault),
                patch.object(downloads, "threading"),
            ):
                source = Path(tmp) / "private-name.mp4"
                media = b"0123456789"
                source.write_bytes(media)
                token = downloads.publish(source)
                path = "/dl-file/" + token
                self.assertNotIn(token, self.app._log_route(path))
                for method in ("GET", "HEAD"):
                    code, headers, body = self.request(path, method=method)
                    self.assertEqual(code, 200)
                    self.assertEqual(headers["Content-Length"], str(len(media)))
                    self.assertIn("no-store", headers["Cache-Control"])
                    self.assertEqual(headers["Content-Disposition"], 'attachment; filename="daruv-video.mp4"')
                    self.assertNotIn("Access-Control-Allow-Origin", headers)
                    self.assertNotIn(token, str(headers))
                    self.assertEqual(body, media if method == "GET" else b"")
                code, headers, body = self.request(path, headers={"Range": "bytes=-3"})
                self.assertEqual((code, headers["Content-Range"], body), (206, "bytes 7-9/10", b"789"))
                self.assertEqual(self.request(path, headers={"Range": "bytes=20-"})[0], 416)
                self.assertEqual(self.request(path, method="POST", data={})[0], 405)
                self.assertEqual(self.request("/dl-file/" + "0" * 43)[0], 404)
                self.assertEqual(self.request("/api/me?a=" + token)[0], 401)
                file, _, size = downloads._files[token]
                downloads._files[token] = (file, 0, size)
                self.assertEqual(self.request(path)[0], 404)
                self.assertFalse(file.exists())

    def test_telegram_signature_required_and_time_limited(self):
        now = int(time.time())
        for raw in (
            "",
            launch(token="wrong"),
            launch(when=now + 600),
            launch(when=now - 86500),
            launch() + "&user=x",
            launch(-5),
            launch("abc"),
            launch(True),
            "x" * 17000,
        ):
            self.assertIsNone(self.app.validate_init_data(raw))
        valid = launch()
        self.assertEqual(self.app.validate_init_data(valid)["id"], ALICE)
        self.assertEqual(self.request("/api/me", headers={"X-Init": valid})[0], 200)
        self.assertEqual(self.request("/api/me?" + urlencode({"a": valid}))[0], 401)
        self.assertEqual(self.request("/api/admin/users?" + urlencode({"a": launch(ADMIN)}))[0], 401)
        self.assertEqual(self.request("/api/admin/users", uid=ALICE)[0], 403)
        self.assertEqual(self.request("/api/me", uid=GUEST)[2], {"access_required": True})
        self.assertEqual(self.request("/api/chats", uid=GUEST)[0], 403)
        with patch.object(self.app, "BOT_TOKEN", ""):
            self.assertIsNone(self.app.validate_init_data(valid))
            with self.assertRaisesRegex(RuntimeError, "BOT_TOKEN"):
                self.app.start_background_server("127.0.0.1", 0)

    def test_media_tokens_expire_and_cannot_be_used_as_admin_or_write_credentials(self):
        data = self.request("/api/me", uid=ADMIN)[2]
        query = "?a=" + data["media_token"]
        self.assertGreater(data["media_expires"], time.time())
        for path in ("/api/me", "/api/admin/backup", "/api/admin/users", "/api/chats", "/api/partners"):
            self.assertEqual(self.request(path + query)[0], 401)
        self.assertEqual(self.post("/api/admin/backup/create" + query, {}, None)[0], 401)
        with patch.object(self.app.time, "time", return_value=data["media_expires"]):
            self.assertEqual(self.request("/api/music" + query)[0], 401)
        sessions = self.app.MediaSessions(capacity=2)
        token = sessions.issue(1)[0]
        self.assertEqual(sessions.issue(1)[0], token)
        sessions.issue(2)
        sessions.issue(3)
        self.assertIsNone(sessions.resolve(token))

    def test_short_media_capabilities_do_not_extend_the_signed_launch(self):
        now = int(time.time())
        past = launch(when=now - 86400 + 30)
        recent = self.request("/api/me", uid=ALICE)[2]["media_token"]
        me = self.request("/api/me", headers={"X-Init": past})[2]
        self.assertEqual(me["media_expires"], now + 30)
        self.assertNotEqual(recent, me["media_token"])
        self.assertEqual(self.app._MEDIA_SESSIONS.resolve(me["media_token"]), ALICE)
        with patch.object(self.app.time, "time", return_value=now + 30):
            self.assertIsNone(self.app._MEDIA_SESSIONS.resolve(me["media_token"]))
            self.assertIsNone(self.app.validate_init_data(past))
            self.assertIsNotNone(self.app._MEDIA_SESSIONS.resolve(recent))

    def test_media_cannot_outlive_access_or_override_an_invalid_header(self):
        token = self.request("/api/me", uid=ALICE)[2]["media_token"]
        path = f"/api/file?c={PEER}&m=4&a={token}"
        self.assertEqual(self.request(path, headers={"X-Init": "bad"})[0], 401)
        self.assertEqual(self.request(path, uid=BOB)[0], 403)
        self.assertEqual(self.request(path + "&a=oops")[0], 400)
        with closing(self.app.db_connect()) as db, db:
            db.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
        code, headers, error = self.request(path)
        self.assertEqual((code, error["error"]), (403, "access_required"))
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")

    def test_peer_read_uses_authorized_account_and_negative_cache(self):
        path = f"/api/peer?id={PEER}"
        with (
            patch.object(self.app, "_CACHE", OrderedDict()),
            patch.object(self.app, "_CACHE_BYTES", 0),
            patch.object(self.app, "tg_call", side_effect=TimeoutError) as remote,
        ):
            for _ in range(2):
                code, _, reply = self.request(path, uid=ALICE)
                self.assertEqual(code, 200)
                self.assertEqual(reply, {"name": "Пётр", "username": "peer", "bio": ""})
            remote.assert_called_once_with("getChat", {"chat_id": PEER})
            self.app.api_admin_action("revoke", ALICE, 0)
            self.assertEqual(self.request(path, uid=ALICE)[0], 403)
            remote.assert_called_once()

    def test_unavailable_and_cross_account_history_never_touch_telegram(self):
        self.assertEqual(
            self.request("/api/chats", uid=BOB)[2], {"locked": True, "chats": [], "next_before": None}
        )
        self.assertEqual(self.request(f"/api/avatar?id={PEER}", uid=BOB)[0], 403)
        self.assertEqual(self.request(f"/api/peer?id={PEER}", uid=BOB)[0], 403)
        self.assertEqual(self.request(f"/api/chat?id={PEER}", uid=BOB)[0], 403)
        self.assertEqual(self.request(f"/api/file?c={PEER}&m=6", uid=BOB)[0], 403)
        self.assertEqual(self.request(f"/api/file?c={PEER}&m=6", uid=ALICE)[0], 404)
        self.assertEqual(self.request(f"/api/file?c={PEER}&m=5", uid=ALICE)[0], 404)
        self.assertEqual(self.request("/api/avatar?id=99999", uid=ALICE)[0], 404)
        self.assertEqual(self.request("/api/peer?id=99999", uid=ALICE)[0], 404)
        chats = self.request("/api/chats", uid=ALICE)[2]["chats"]
        self.assertEqual(len(chats), 1)
        self.assertEqual((chats[0]["del"], chats[0]["last"]["t"]), (1, "второе"))
        history = self.request(f"/api/chat?id={PEER}", uid=ALICE)[2]["messages"]
        self.assertEqual([(m["id"], m["f"]) for m in history], [(4, 1), (5, 0)])
        self.assertNotIn("file_id", history[0])

    def test_chat_pages_skip_empty_peers_and_never_mix_accounts(self):
        # Multiple messages in the same second, including a negative chat id.
        ids = [PEER + 10, PEER + 9, PEER + 8, PEER, -401]
        with closing(self.app.db_connect()) as db, db:
            stamp = db.execute("SELECT last_ts FROM chat_peers WHERE owner_id=?", (ALICE,)).fetchone()[0]
            db.executemany(
                "INSERT INTO chat_peers VALUES(?,?,'','Имя',?)",
                [(ALICE, i, stamp) for i in [PEER + 100, *ids] if i != PEER] + [(BOB, PEER, stamp + 10)],
            )
            db.executemany(
                "INSERT INTO chat_log VALUES (?,?,1,0,'text','Разговор',NULL,?,0,0)",
                ((ALICE, i, stamp) for i in ids if i != PEER),
            )
        page = self.request("/api/chats?limit=2", uid=ALICE)[2]
        self.assertEqual([c["id"] for c in page["chats"]], ids[:2])
        self.assertEqual(page["next_before"], f"{stamp}.{ids[1]}")
        self.assertEqual(self.request("/api/me", uid=ALICE)[2]["chats"], len(ids))
        with closing(self.app.db_connect()) as db, db:
            # A new conversation must not push old results onto two pages.
            db.execute(
                "INSERT INTO chat_log VALUES (?,?,2,0,'text','Новый',NULL,?,0,0)", (ALICE, PEER + 100, stamp)
            )
        seen = [c["id"] for c in page["chats"]]
        for offset in (2, 4):
            cursor = page["next_before"]
            page = self.request("/api/chats?limit=2&before=" + cursor, uid=ALICE)[2]
            self.assertEqual([c["id"] for c in page["chats"]], ids[offset : offset + 2])
            seen += [c["id"] for c in page["chats"]]
        self.assertEqual(seen, ids)
        self.assertIsNone(page["next_before"])
        native = self.app.api_chats(ALICE, limit=2, offset=3)
        self.assertEqual([c["id"] for c in native["chats"]], ids[2:4])
        self.assertIsNotNone(native["next_before"])

    def test_paginate_beyond_three_hundred_messages_with_concurrent_writes(self):
        base = f"/api/chat?id={PEER}"
        with closing(self.app.db_connect()) as db, db:
            stamp = db.execute("SELECT ts FROM chat_log WHERE owner_id=?", (ALICE,)).fetchone()[0]
            db.executemany(
                "INSERT INTO chat_log VALUES (?,?,?,1,'text','Своё',NULL,?,0,0)",
                ((ALICE, PEER, i, stamp) for i in range(6, 313)),
            )
        page = self.request(base, uid=ALICE)[2]
        self.assertEqual([m["id"] for m in page["messages"]], list(range(13, 313)))
        self.assertEqual(page["next_before"], f"{stamp}.13")
        with closing(self.app.db_connect()) as db, db:
            db.execute(
                "INSERT INTO chat_log VALUES (?,?,313,1,'text','Новое',NULL,?,0,0)", (ALICE, PEER, stamp + 1)
            )
            db.execute("DELETE FROM chat_log WHERE owner_id=? AND message_id=13", (ALICE,))
        more = self.request(base + "&before=" + page["next_before"], uid=ALICE)[2]
        self.assertEqual([m["id"] for m in more["messages"]], list(range(4, 13)))
        self.assertNotIn("чужое", [m["t"] for m in more["messages"]])
        self.assertIsNone(more["next_before"])
        native = self.app.api_chat(ALICE, PEER, limit=6, offset=6)
        self.assertEqual([m["id"] for m in native["messages"]], list(range(302, 308)))
        self.assertIsNotNone(native["next_before"])
        self.app.api_admin_action("revoke", ALICE, 0)
        self.assertEqual(self.request(base + "&before=" + page["next_before"], uid=ALICE)[0], 403)

    def test_history_rejects_invalid_paging_arguments(self):
        for path, maximum in (("/api/chats?", 100), (f"/api/chat?id={PEER}&", 300)):
            for limit in ("", "-1", "0", "1.5", "e", str(maximum + 1), "1&limit=2"):
                with self.subTest(endpoint=path, limit=limit):
                    self.assertEqual(self.request(path + "limit=" + limit, uid=ALICE)[0], 400)
            for cursor in ("", "1", "-1.1", "x.1", "1.-", "2.3.4", "1.9223372036854775808"):
                with self.subTest(endpoint=path, cursor=cursor):
                    self.assertEqual(self.request(path + "before=" + cursor, uid=ALICE)[0], 400)
        for kwargs in ({"limit": True}, {"offset": -1}, {"offset": 1, "before": "1.1"}):
            with self.assertRaises(self.app.RequestError):
                self.app.api_chats(ALICE, **kwargs)

    def test_history_pause_is_local_persistent_and_does_not_delete_prior_records(self):
        endpoint = "/api/preferences"

        def paused(uid=ALICE):
            return not self.request("/api/me", uid=uid)[2]["preferences"]["history"]

        self.assertFalse(paused())

        self.assertEqual(self.post(endpoint, {"key": "history", "value": False}, GUEST)[0], 403)
        self.assertEqual(self.post(endpoint, {"key": "history", "value": False}, None)[0], 401)
        for bad in ("false", 0, [], {}, None):
            self.assertEqual(self.post(endpoint, {"key": "history", "value": bad})[0], 400)
        self.assertFalse(paused())
        for _ in range(2):
            status, result = self.post(endpoint, {"key": "history", "value": False, "uid": BOB})
            self.assertEqual(status, 200)
            self.assertIs(result["history"], False)
        self.assertTrue(paused())
        self.assertFalse(paused(BOB))
        self.assertEqual(len(self.request(f"/api/chat?id={PEER}", uid=ALICE)[2]["messages"]), 2)
        self.assertEqual(self.post(endpoint, {"key": "sound", "value": True})[0], 200)
        self.assertTrue(paused())
        status, result = self.post(endpoint, {"key": "history", "value": True})
        self.assertEqual(status, 200)
        self.assertIs(result["sound"], True)
        self.assertFalse(paused())

    def test_avatar_and_file_use_short_tokens_and_recheck_entitlements(self):
        token = self.request("/api/me", uid=ALICE)[2]["media_token"]
        avatar_path = f"/api/avatar?id={PEER}&a={token}"
        file_path = f"/api/file?c={PEER}&m=4&a={token}"
        with patch.object(self.app, "avatar_for", return_value=(b"avatar", "image/jpeg")) as avatar:
            self.assertEqual(self.request(avatar_path)[2], b"avatar")
            avatar.assert_called_once_with(PEER)
        with patch.object(self.app, "tg_download", return_value=(b"private", "image/jpeg")) as download:
            response = self.request(file_path)
            self.assertEqual(response[2], b"private")
            self.assertIn("no-store", response[1]["Cache-Control"])
            download.assert_called_once_with("allowed")
        self.app.api_admin_action("revoke", ALICE, 0)
        for path in (avatar_path, file_path):
            self.assertEqual(self.request(path)[0], 403)

    def test_retention_window_applies_before_cleanup_even_with_a_cursor(self):
        now = int(time.time())
        keep = self.app.daruv_history.LOG_DAYS * self.app.daruv_history.DAY
        with closing(self.app.db_connect()) as db, db:
            db.execute("UPDATE chat_log SET ts=? WHERE owner_id=? AND message_id=4", (now - keep - 1, ALICE))
            db.execute("UPDATE chat_log SET ts=? WHERE owner_id=? AND message_id=5", (now - keep, ALICE))
        with patch.object(self.app.time, "time", return_value=now):
            chats = self.request("/api/chats", uid=ALICE)[2]["chats"]
            self.assertEqual(len(chats), 1)
            self.assertEqual(chats[0]["del"], 0)
            self.assertEqual(self.request(f"/api/file?c={PEER}&m=4", uid=ALICE)[0], 404)
            results = self.request(f"/api/chat?id={PEER}&before={now}.6", uid=ALICE)[2]
            self.assertEqual([m["id"] for m in results["messages"]], [5])
        with patch.object(self.app.time, "time", return_value=now + 1):
            self.assertEqual(self.request("/api/me", uid=ALICE)[2]["chats"], 0)
            self.assertEqual(self.request("/api/chats", uid=ALICE)[2]["chats"], [])
            self.assertEqual(self.request(f"/api/chat?id={PEER}", uid=ALICE)[2]["messages"], [])
            self.assertEqual(self.request(f"/api/avatar?id={PEER}", uid=ALICE)[0], 404)
            self.assertEqual(self.request(f"/api/peer?id={PEER}", uid=ALICE)[0], 404)

    def test_in_flight_attachment_rechecked_after_history_is_cleared(self):
        def delayed(_):
            with closing(self.app.db_connect()) as db, db:
                db.execute("DELETE FROM chat_log WHERE owner_id=?", (ALICE,))
            return b"private", "image/jpeg"

        with patch.object(self.app, "tg_download", side_effect=delayed):
            self.assertEqual(self.request(f"/api/file?c={PEER}&m=4", uid=ALICE)[0], 404)

    def test_profile_and_admin_funnel(self):
        alice = self.request("/api/me", uid=ALICE)[2]
        self.assertTrue(alice["plus"]["trial"])
        self.assertFalse(alice["trial_eligible"])
        self.assertTrue(alice["connected"])
        self.assertNotIn("access_required", alice)
        bob = self.request("/api/me", uid=BOB)[2]
        self.assertFalse(bob["plus"]["trial"])
        self.assertTrue(bob["trial_eligible"])
        with closing(self.app.db_connect()) as conn, conn:
            conn.execute(
                "UPDATE users SET referrer_id=?,ref_verified=1,stars_spent=25 WHERE user_id=?", (ALICE, BOB)
            )
        self.assertEqual(self.request("/api/me", uid=ALICE)[2]["referrals"], 1)
        self.assertFalse(self.request("/api/me", uid=BOB)[2]["trial_eligible"])
        for _ in range(2):
            self.assertEqual(self.post("/api/shop/open", {})[0], 200)
        data = self.request("/api/admin/users?q=alice", uid=ADMIN)[2]
        self.assertEqual([u["id"] for u in data["users"]], [ALICE])
        self.assertEqual(data["growth"], dict(started=0, eligible1=0, returned1=0, eligible7=0, returned7=0, opened=0))
        self.assertEqual(
            data["stats"],
            {
                "users": 3,
                "connected": 1,
                "plus": 1,
                "stars": 25,
                "new_7d": 2,
                "active_trials": 1,
                "trials_started": 1,
                "referrals": 1,
                "paid_users": 1,
                "shop_visitors": 1,
                "invoice_users": 0,
            },
        )

    def test_admin_search_folds_russian_names_and_treats_wildcards_literally(self):
        with closing(self.app.db_connect()) as conn, conn:
            conn.execute(
                "UPDATE users SET full_name='Алиса Ёлкина', username='a_b' WHERE user_id=?", (ALICE,)
            )
        for q in ("алИСА ёлКИНА", "_", "@A_B", str(ALICE)):
            data = self.request("/api/admin/users?" + urlencode({"q": q}), uid=ADMIN)[2]
            self.assertEqual([row["id"] for row in data["users"]], [ALICE])
        self.assertEqual(self.request("/api/admin/users?q=%25", uid=ADMIN)[2]["users"], [])

    def test_invoice_requires_valid_plan_and_uses_authoritative_price(self):
        with closing(self.app.db_connect()) as db, db:
            db.executemany(
                "INSERT INTO settings VALUES (?,?)",
                [
                    ("price_7d", "41"),
                    ("price_30d", "12345678"),
                    ("price_unlimited", "６７"),
                ],
            )
        self.assertEqual(
            self.request("/api/me", uid=ALICE)[2]["prices"], {"7d": 41, "30d": 50, "unlimited": 200}
        )
        self.assertEqual(self.post("/api/invoice", {"plan": ["7d"]})[0], 400)
        self.assertEqual(self.post("/api/invoice", {"plan": "7d"}, ADMIN)[0], 409)
        self.app.api_admin_action("grant", BOB, -1)
        self.assertEqual(self.post("/api/invoice", {"plan": "7d"}, BOB)[1], {"error": "forever"})
        with patch.object(self.app, "tg_post", return_value={"ok": True, "result": "test-link"}) as post:
            for stale in (40, "41", True):
                self.assertEqual(self.post("/api/invoice", {"plan": "7d", "expected_price": stale}),
                                 (409, {"error": "price_changed"}))
            post.assert_not_called()
            result = self.post("/api/invoice", {"plan": "7d", "price": 1, "expected_price": 41})
            self.assertEqual(result, (200, {"link": "test-link"}))
            method, invoice = post.call_args.args
            self.assertEqual(method, "createInvoiceLink")
            self.assertEqual(invoice["prices"][0]["amount"], 41)
            self.assertEqual(invoice["currency"], "XTR")
            self.assertEqual(invoice["payload"], "daruv_plus:7d")

    def test_quota_for_invoice_creation_is_per_account_and_recovers(self):
        quota = self.app._RequestWindow(1, 60)
        with (
            patch.object(self.app, "_INVOICE_WINDOW", quota),
            patch.object(self.app, "tg_post", return_value={"ok": True, "result": "link"}) as post,
            patch.object(self.app.time, "monotonic", return_value=100) as clock,
        ):
            self.assertEqual(self.post("/api/invoice", {"plan": "bad"})[0], 400)
            self.assertEqual(self.post("/api/invoice", {"plan": "7d"})[0], 200)
            clock.return_value = 105
            code, headers, body = self.request("/api/invoice", uid=ALICE, method="POST", data={"plan": "7d"})
            self.assertEqual((code, body["error"], headers["Retry-After"]), (429, "rate_limit", "55"))
            self.assertEqual(self.post("/api/invoice", {"plan": "7d"}, BOB)[0], 200)
            clock.return_value = 160
            self.assertEqual(self.post("/api/invoice", {"plan": "7d"})[0], 200)
            self.assertEqual(post.call_count, 3)

    def test_busy_invoice_request_does_not_contact_telegram(self):
        with patch.object(self.app, "_INVOICE_SLOTS") as slots:
            slots.acquire.return_value = False
            self.assertEqual(self.post("/api/invoice", {"plan": "7d"}), (503, {"error": "busy"}))
            slots.release.assert_not_called()

    def test_concurrent_grants_do_not_lose_time_or_balance(self):
        def grant(_):
            return self.post("/api/admin/action", {"action": "grant", "user_id": ALICE, "value": 7}, ADMIN)[0]

        before = self.request("/api/me", uid=ALICE)[2]["plus"]["until"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(list(pool.map(grant, range(6))), [200] * 6)
        result = self.request("/api/me", uid=ALICE)[2]["plus"]
        self.assertEqual(result["until"], before + 6 * 7 * 86400)
        self.assertFalse(result["trial"])
        self.app.api_admin_action("grant", BOB, -1)
        self.assertEqual(self.app.api_admin_action("grant", BOB, 7)["user"]["plus"]["state"], "forever")
        self.assertEqual(self.app.api_admin_action("sub", BOB, 30)["user"]["balance"], 0)
        self.assertEqual(
            self.post("/api/admin/action", {"action": "add", "user_id": BOB, "value": 5})[0], 403
        )

    def test_duplicate_bonus_claims_grant_one_day(self):
        def claim(_):
            status, result = self.post("/api/bonus/redeem", {}, BOB)
            self.assertEqual(status, 200)
            return result["status"]

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(claim, range(6)))
        self.assertEqual(results.count("granted"), 1)
        self.assertEqual(results.count("already"), 5)
        self.assertEqual(self.request("/api/me", uid=BOB)[2]["plus"]["days"], 1)

    def test_invalid_ids_and_bodies_are_rejected_without_changes(self):
        for bad in ("abc", "4.50", "1e35", "9" * 45, "9223372036854775808"):
            self.assertEqual(self.request("/api/chat?id=" + bad, uid=ALICE)[0], 400)
        for value in (True, 2.5, 10**80, -1):
            self.assertEqual(
                self.post("/api/admin/action", {"action": "add", "user_id": BOB, "value": value}, ADMIN)[0],
                400,
            )
        for body in (b"true", b"[]", b"{", b"[" * 1200 + b"]" * 1200, b'{"a":"\\ud800"}', b'{"a":NaN}'):
            code, _, _ = self.request(
                "/api/shop/open",
                uid=ALICE,
                method="POST",
                headers={"Content-Type": "application/json"},
                data=body,
            )
            self.assertEqual(code, 400)
        self.assertEqual(self.post("/api/auto", {"section": "home", "text": "x" * 4500})[0], 413)
        self.assertEqual(self.post("/api/auto", b"{}")[0], 415)
        self.assertEqual(self.request("/api/me", uid=BOB)[2]["balance"], 0)

    def test_duplicate_keys_do_not_change_account_data(self):
        code, _, body = self.request(
            "/api/admin/action",
            uid=ADMIN,
            method="POST",
            data=b'{"action":"add","user_id":1103,"value":1,"value":400}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual((code, body["error"]), (400, "bad_request"))
        self.assertEqual(self.request("/api/me", uid=BOB)[2]["balance"], 0)

    def test_auto_delay_changes_keep_independent_afk_and_sent_markers(self):
        def save(text, **options):
            return self.post("/api/auto", {"section": "home", "text": text, **options})

        with closing(self.app.db_connect()) as conn, conn:
            conn.execute("INSERT INTO afk_status VALUES(?, 'занят', 1)", (ALICE,))
            conn.execute("INSERT INTO daruv_auto_mode VALUES (?,1,0,'old',100)", (ALICE,))
        self.assertEqual(save("Добрый день", delay_minutes=10)[1]["mode"]["delay_minutes"], 10)
        with closing(self.app.db_connect()) as conn, conn:
            self.app.daruv_auto.auto_queue(conn, ALICE, 5, "bc", now=1000)
            self.app.daruv_auto.auto_queue(conn, ALICE, 6, "bc", now=1000, immediate=True)
        for bad in (True, 6, "15", -1, 1.25):
            self.assertEqual(save("Bad", delay_minutes=bad)[0], 400)
        mode = save("Ответ", delay_minutes=2)[1]["mode"]
        self.assertTrue(mode["delayed"])
        self.assertTrue(mode["inactive"])
        self.assertEqual(mode["since_ts"], 100)
        with closing(self.app.db_connect()) as conn:
            self.assertEqual(
                conn.execute("SELECT due_ts FROM daruv_auto_pending WHERE chat_id=5").fetchone()[0], 1120
            )
        off = save("  ")[1]
        self.assertEqual(off["afk_text"], "занят")
        self.assertFalse(off["mode"]["delayed"])
        self.assertEqual(off["mode"]["delay_minutes"], 2)
        with closing(self.app.db_connect()) as conn:
            self.assertEqual(
                [tuple(r) for r in conn.execute("SELECT chat_id,sent FROM daruv_auto_pending")], [(6, 1)]
            )

    def test_music_upload_streaming_ranges_and_delete(self):
        self.assertEqual(self.post("/api/admin/music", b"ID3stub", BOB)[0], 403)
        self.assertEqual(self.post("/api/admin/music?name=Song", b"ID3fixture", ADMIN)[0], 200)
        token = self.request("/api/me", uid=ALICE)[2]["media_token"]
        path = "/api/music?a=" + token
        code, headers, data = self.request(path, headers={"Range": "bytes=-3"})
        self.assertEqual((code, data), (206, b"ure"))
        self.assertEqual(headers["Content-Range"], "bytes 7-9/10")
        head = self.request(path, method="HEAD", headers={"Range": "bytes=0-4"})
        self.assertEqual((head[0], head[1]["Content-Length"], head[2]), (206, "5", b""))
        for invalid in ("bytes=10-11", "bytes=0-2,7-9", "bytes=9999999999999999999-", "bytes=-0"):
            self.assertEqual(self.request(path, headers={"Range": invalid})[0], 416)
        self.assertEqual(self.post("/api/admin/music/delete", {}, ADMIN)[0], 200)
        self.assertEqual(self.request(path)[0], 404)

    def test_backup_download_requires_admin_and_matches_archive(self):
        self.assertEqual(self.post("/api/admin/backup/create", {})[0], 403)
        code, result = self.post("/api/admin/backup/create", {}, ADMIN)
        self.assertEqual(code, 200)
        path = "/api/admin/backup?name=" + result["name"]
        self.assertEqual(self.request(path, uid=ALICE)[0], 403)
        code, headers, data = self.request(path, uid=ADMIN)
        self.assertEqual(code, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(data)))
        self.assertEqual(self.request("/api/admin/backup?name=../daruv.db", uid=ADMIN)[0], 400)

    def test_bounded_cache_evicts_by_bytes_and_removes_expired_entries(self):
        with (
            patch.object(self.app, "_CACHE", OrderedDict()),
            patch.object(self.app, "_CACHE_BYTES", 0),
            patch.object(self.app, "_CACHE_MAX_BYTES", 10),
        ):
            self.app._cache_put("a", b"a", 60, 4)
            self.app._cache_put("b", b"b", 60, 4)
            self.app._cache_get("a")
            self.app._cache_put("c", b"c", 60, 5)
            self.assertIsNone(self.app._cache_get("b"))
            self.assertEqual(self.app._CACHE_BYTES, 9)
            self.app._cache_put("a", b"new", -2, 2)
            self.assertIsNone(self.app._cache_get("a"))
            self.assertEqual(self.app._CACHE_BYTES, 5)
            self.app._cache_put("huge", b"x", 60, 20)
            self.assertIsNone(self.app._cache_get("huge"))

    def test_share_link_validates_input_once_and_checks_plus_at_delivery(self):
        self.assertEqual(self.post("/api/share/create", {"kind": "photo"}, BOB)[0], 403)
        self.assertEqual(self.post("/api/share/create", {"kind": "bad"})[0], 400)
        status, data = self.post("/api/share/create", {"kind": "photo"})
        self.assertEqual(status, 200)
        self.assertTrue(data["url"].startswith("https://test.invalid/photo/"))
        path = data["url"].removeprefix("https://test.invalid")
        code, headers, html = self.request(path)
        self.assertEqual(code, 200)
        self.assertIn(b"@alice", html)
        self.assertNotIn(b"__TOKEN__", html)
        self.assertEqual(headers["Permissions-Policy"], "camera=(self), geolocation=(), microphone=()")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        submit = "/api/share" + path
        self.assertNotIn(path, self.app._log_route(submit))
        self.assertNotIn("secret", self.app._log_route("/api/me?a=secret"))
        self.assertEqual(self.post(submit, {}, None)[0], 415)
        self.assertEqual(
            self.request(submit, method="POST", data=b"not a JPEG", headers={"Content-Type": "image/jpeg"})[
                0
            ],
            400,
        )
        with patch.object(self.app, "tg_send_photo_bytes") as delivery:

            def send(_):
                code, _, _ = self.request(
                    submit,
                    method="POST",
                    data=b"\xff\xd8\xfftest\xff\xd9",
                    headers={"Content-Type": "image/jpeg"},
                )
                return code

            with ThreadPoolExecutor(max_workers=4) as pool:
                codes = list(pool.map(send, range(4)))
            self.assertEqual(codes.count(200), 1)
            self.assertEqual(codes.count(410), 3)
            delivery.assert_called_once()
            self.assertEqual(delivery.call_args.args[0], ALICE)
        self.assertEqual(self.request(path)[0], 410)
        _, data = self.post("/api/prank/create", {})
        self.assertIn("/photo/", data["url"])
        revoked = data["url"].removeprefix("https://test.invalid")
        self.app.api_admin_action("revoke", ALICE, 0)
        self.assertEqual(self.request(revoked)[0], 410)
        self.assertEqual(
            self.request(
                "/api/share" + revoked,
                method="POST",
                data=b"\xff\xd8\xfftest\xff\xd9",
                headers={"Content-Type": "image/jpeg"},
            )[0],
            403,
        )

    def test_geo_errors_never_duplicate_an_already_delivered_location(self):
        status, data = self.post("/api/share/create", {"kind": "geo"})
        self.assertEqual(status, 200)
        path = data["url"].removeprefix("https://test.invalid")
        code, headers, _ = self.request(path)
        self.assertEqual(code, 200)
        self.assertEqual(headers["Permissions-Policy"], "camera=(), geolocation=(self), microphone=()")
        submit = "/api/share" + path
        for bad in (
            [],
            {"lat": True, "lon": 0},
            {"lat": 91, "lon": 0},
            {"lat": 0, "lon": -181},
            {"lat": 1, "lon": 1, "accuracy": -1},
        ):
            self.assertEqual(self.post(submit, bad, None)[0], 400)
        sample = {"lat": 0.5, "lon": 0.25, "accuracy": 10}
        with patch.object(self.app, "tg_send_location", side_effect=RuntimeError("secret")):
            with self.assertLogs("daruv_miniapp", level="WARNING") as logs:
                self.assertEqual(self.post(submit, sample, None)[0], 502)
            self.assertNotIn("secret", "".join(logs.output))
        with (
            patch.object(self.app, "tg_send_location") as location,
            patch.object(self.app, "tg_send_message", side_effect=TimeoutError),
        ):
            self.assertEqual(self.post(submit, sample, None)[0], 200)
            self.assertEqual(self.post(submit, sample, None)[0], 410)
            location.assert_called_once_with(ALICE, 0.5, 0.25, 10)

    def test_ambiguous_delivery_does_not_reopen_a_private_share(self):
        status, data = self.post("/api/share/create", {"kind": "geo"})
        self.assertEqual(status, 200)
        path = data["url"].removeprefix("https://test.invalid")
        submit = "/api/share" + path
        sample = {"lat": 0.5, "lon": 0.25, "accuracy": 10}
        with patch.object(self.app, "tg_send_location", side_effect=TimeoutError) as location:
            self.assertEqual(self.post(submit, sample, None), (502, {"error": "delivery_unknown"}))
            self.assertEqual(self.request(path)[0], 410)
            self.assertEqual(self.post(submit, sample, None)[0], 410)
            location.assert_called_once_with(ALICE, 0.5, 0.25, 10)

    def test_share_urls_require_configured_https_and_ignore_forwarded_headers(self):
        for url in (
            "",
            "http://test.invalid",
            "https://a@b",
            "https://t.invalid:99999",
            "https://t.invalid?q=1",
        ):
            with self.subTest(url=url), patch.object(self.app, "MINIAPP_URL", url):
                code, _, error = self.request(
                    "/api/share/create",
                    uid=ALICE,
                    method="POST",
                    headers={"X-Forwarded-Host": "other.invalid"},
                    data={"kind": "photo"},
                )
                self.assertEqual((code, error["error"]), (503, "url"))
        _, _, data = self.request(
            "/api/share/create",
            uid=ALICE,
            method="POST",
            headers={"X-Forwarded-Host": "other.invalid"},
            data={"kind": "photo"},
        )
        self.assertTrue(data["url"].startswith("https://test.invalid/photo/"))
        self.assertEqual(self.request("/photo/bad-link")[0], 410)

    def test_share_link_creation_obeys_one_quota_for_both_kinds(self):
        now = int(time.time())
        with closing(self.app.db_connect()) as db, db:
            db.executemany(
                "INSERT INTO pk_share_links VALUES (?,?,?,?,?,0)",
                ((f"test_{i:06d}", ALICE, PEER, "photo", now - 300) for i in range(20)),
            )
        with patch.object(self.app.time, "time", return_value=now):
            code, headers, error = self.request(
                "/api/share/create", uid=ALICE, method="POST", data={"kind": "geo"}
            )
            self.assertEqual((code, error["error"], headers["Retry-After"]), (429, "rate_limit", "300"))
        with patch.object(self.app.time, "time", return_value=now + 300):
            self.assertEqual(self.post("/api/share/create", {"kind": "geo"})[0], 200)

    def test_share_links_expire_reject_future_dates_and_escape_recipient(self):
        now = int(time.time())
        with closing(self.app.db_connect()) as conn, conn:
            conn.execute("UPDATE users SET username='',full_name=? WHERE user_id=?", ("<i>test</i>", ALICE))
            conn.executemany(
                "INSERT INTO pk_share_links VALUES(?,?,?,?,?,0)",
                [
                    ("alreadyexpired", ALICE, PEER, "photo", now - 86400),
                    ("signedtomorrow", ALICE, PEER, "photo", now + 86400),
                    ("activephotolink", ALICE, PEER, "photo", now),
                ],
            )
        for token in ("alreadyexpired", "signedtomorrow"):
            self.assertEqual(self.request("/photo/" + token)[0], 410)
            self.assertEqual(self.app.claim_share_link(token, "photo"), (None, "expired"))
        self.assertEqual(self.request("/geo/activephotolink")[0], 410)
        page = self.request("/photo/activephotolink")[2]
        self.assertIn(b"&lt;i&gt;test&lt;/i&gt;", page)
        self.assertNotIn(b"<i>test</i>", page)

    def test_partner_dashboard_and_preferences_still_use_signed_requests(self):
        self.assertEqual(self.request("/api/partners")[0], 401)
        self.assertEqual(self.request("/api/partners", uid=ALICE)[0], 200)
        for invalid in ("", "0", "1.5", "-12", "abc", str(2**53)):
            self.assertEqual(self.request("/api/partners?clips_before=" + invalid, uid=ALICE)[0], 400)
        code, _, page = self.request("/api/partners?clips_before=123&cash_before=42", uid=ALICE)
        self.assertEqual(code, 200)
        self.assertIsNone(page["clips_before"])
        self.assertIsNone(page["cash_before"])
        self.assertEqual(self.post("/api/preferences", {"key": "sound", "value": "true"})[0], 400)
        self.assertEqual(self.post("/api/preferences", {"key": "sound", "value": True})[0], 200)
        self.assertTrue(self.request("/api/me", uid=ALICE)[2]["preferences"]["sound"])

    def test_busy_media_request_returns_retry_after_and_server_keeps_responding(self):
        with patch.object(self.app, "_FILE_SLOTS") as slots:
            slots.acquire.return_value = False
            code, headers, response = self.request(f"/api/file?c={PEER}&m=4", uid=ALICE)
            self.assertEqual((code, response["error"]), (503, "busy"))
            self.assertTrue(int(headers["Retry-After"]) > 0)
            slots.release.assert_not_called()
        self.assertEqual(self.request("/health")[0], 200)


if __name__ == "__main__":
    unittest.main()
