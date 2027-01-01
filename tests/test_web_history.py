"""Offline end-to-end checks for the Mini App's history and its access controls.

Run with python tests/test_web_history.py. Chromium talks to a loopback HTTP
server backed by temporary SQLite data. The Telegram SDK and upstream media
calls are doubles. No profile, message or credential leaves the machine.
"""

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __package__:
    from .test_backend_http import (
        ALICE,
        BOB,
        ROOT,
        access_key,
        launch,
        load_test_server,
    )
else:
    from test_backend_http import ALICE, BOB, ROOT, access_key, launch, load_test_server

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


MAIN = 4400
SECOND = MAIN - 1
OTHER = MAIN - 2
DEEP = MAIN - 42
PEERS = list(range(MAIN, MAIN - 45, -1))
LAST = 165
PRIVATE = "Личное-8793"
SUMMARY = "Предпросмотр-1738"
FOREIGN = "Другая-учётная-запись"
NEEDLE = "Ёжик"
PAYLOAD = """<i id="raw-markup">Текст & кавычки</i> "'\n<img src="/never" onerror="window.unescaped=true">"""
BIO = "О себе " + PAYLOAD


@unittest.skipIf(
    sync_playwright is None or shutil.which("chromium") is None, "Requires Playwright and Chromium"
)
class WebHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.app = load_test_server(Path(temp.name))
        cls.server = cls.app.start_background_server("127.0.0.1", 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.errors = []
        self.requests = []
        self.remote = self.enterContext(
            patch.object(self.app, "urlopen", side_effect=AssertionError("No live Telegram"))
        )
        self.enterContext(
            patch.object(
                self.app, "avatar_for", return_value=((ROOT / "web/bubble.webp").read_bytes(), "image/webp")
            )
        )
        self.enterContext(patch.object(self.app, "tg_call", return_value={"result": {"bio": BIO}}))
        self.media = self.enterContext(
            patch.object(self.app, "tg_download", return_value=(self.app.LOGO_PNG, "image/png"))
        )
        self.db = self.app.db_connect()
        self.addCleanup(self.db.close)
        self.addCleanup(self.remote.assert_not_called)
        self.addCleanup(self.assertEqual, self.errors, [])
        self.stamp = int(time.time()) - 300
        with self.db as db:
            for table in ("users", "settings", "chat_peers", "chat_log", "daruv_paused_history"):
                db.execute("DELETE FROM " + table)
            db.executemany(
                "INSERT INTO users(user_id,username,plus_until,is_connected,business_connection_id) "
                "VALUES (?,?,-1,1,'demo')",
                ((ALICE, "alice"), (BOB, "bob")),
            )
            db.executemany("INSERT INTO settings VALUES(?,'1')", [(access_key(uid),) for uid in (ALICE, BOB)])
            for cid in PEERS:
                name, link = {
                    MAIN: ("Семён Ёжов", "semyon_test"),
                    SECOND: (PAYLOAD, 'bad"name'),
                    DEEP: ("Анна из Архангельска", "late_42"),
                }.get(cid, (f"Имя {cid}", f"person_{cid}"))
                db.execute("INSERT INTO chat_peers VALUES(?,?,?,?,?)", (ALICE, cid, link, name, self.stamp))
                if cid != MAIN:
                    text = PAYLOAD if cid == SECOND else f"Заметка {cid}"
                    db.execute(
                        "INSERT INTO chat_log VALUES (?,?,1,0,'text',?,NULL,?,?,0)",
                        (ALICE, cid, text, self.stamp, int(cid in (OTHER, DEEP))),
                    )
            db.execute("INSERT INTO chat_peers VALUES (?,?,'foreign','Чужой',?)", (BOB, MAIN, self.stamp))
            db.execute(
                "INSERT INTO chat_log VALUES (?,?,166,0,'text',?,NULL,?,0,0)",
                (BOB, MAIN, FOREIGN, self.stamp),
            )
            for mid in range(1, LAST + 1):
                text = {LAST: SUMMARY, LAST - 1: PRIVATE, LAST - 2: PAYLOAD}.get(mid, f"Запись {mid}")
                if mid in (2, 24, 85, 100, 140):
                    text += " " + NEEDLE
                db.execute(
                    "INSERT INTO chat_log VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        ALICE,
                        MAIN,
                        mid,
                        mid % 2,
                        "text",
                        text,
                        None,
                        self.stamp,
                        int(mid == 160),
                        int(mid == 158),
                    ),
                )

    def open_page(self, *, theme="light", width=390, uid=ALICE, ready=True):
        token = launch(uid) if uid else ""
        page = self.browser.new_page(
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
            color_scheme=theme,
            viewport={"width": width, "height": 660},
            locale="ru-RU",
        )
        self.addCleanup(page.close)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.set_default_timeout(7000)

        def offline(route):
            request = route.request
            if request.url == "https://telegram.org/js/telegram-web-app.js":
                return route.fulfill(status=200, content_type="text/javascript", body="")
            if not request.url.startswith(self.origin + "/"):
                self.errors.append("Attempted external request")
                return route.abort()
            url = urlsplit(request.url)
            if url.path.startswith("/api/"):
                query = parse_qs(url.query)
                self.requests.append((url.path, query))
                if url.path in ("/api/avatar", "/api/file"):
                    if self.app._MEDIA_SESSIONS.resolve(query.get("a", [""])[0]) != uid:
                        self.errors.append("Missing media capability")
                elif request.headers.get("x-init") != token or not token:
                    self.errors.append("Unexpected guest or unsigned API request")
                if token and (token in url.query or "auth_date" in url.query):
                    self.errors.append("Telegram launch appeared in a URL")
            if url.path == "/never":
                self.errors.append("Rendered an image from untrusted markup")
            return route.continue_()

        page.route("**/*", offline)
        page.add_init_script(
            """
            window.Telegram = {WebApp: {
              ready(){}, expand(){}, onEvent(){}, openTelegramLink(url){window.openedLink=url},
              BackButton:{show(){},hide(){},onClick(fn){window.pressBack=fn}}
            }};
            """
            + "window.Telegram.WebApp.initData="
            + json.dumps(token)
            + ";"
            + "window.Telegram.WebApp.colorScheme="
            + json.dumps(theme)
            + ";"
        )
        page.goto(self.origin + "/?tab=chats", wait_until="domcontentloaded")
        page.locator("#p-chats").wait_for()
        if ready:
            page.locator("#chats [data-chat]").first.wait_for()
        self.assertEqual(page.locator("html").get_attribute("data-theme"), theme)
        self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).colorScheme"), theme)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        return page

    def rows(self, page):
        return page.locator("#chats [data-chat]:visible").evaluate_all(
            "rows=>rows.map(row=>+row.dataset.chat)"
        )

    def messages(self, page):
        return page.locator("#msgs [data-mid]").evaluate_all("rows=>rows.map(row=>+row.dataset.mid)")

    def enter_chat(self, page, cid=MAIN):
        page.locator(f'[data-chat="{cid}"]').click()
        page.locator("#msgs [data-mid]").first.wait_for(state="attached")
        self.assertTrue(page.locator("#view").is_visible())
        self.assertTrue(page.evaluate("document.getElementById('shell').inert"))

    def assert_thread_closed(self, page):
        page.locator("#view").wait_for(state="hidden")
        self.assertEqual(page.locator("#msgs").inner_html(), "")
        self.assertEqual(page.locator("#thread-query").input_value(), "")
        self.assertEqual(page.locator("#thread-hits").inner_text(), "")
        self.assertFalse(page.evaluate("text=>document.body.innerHTML.includes(text)", PRIVATE))
        self.assertIsNone(page.locator("#peer-open").get_attribute("data-peer"))
        self.assertEqual(
            page.locator("#view img, #view video, #view audio, [data-msg], #peer-card").count(), 0
        )
        self.assertFalse(page.evaluate("document.getElementById('shell').inert"))
        self.assertTrue(page.locator("#tabs").is_visible())

    def assert_history_discarded(self, page):
        self.assert_thread_closed(page)
        self.assertEqual(self.rows(page), [])
        self.assertEqual(page.locator("#chat-search").input_value(), "")
        self.assertTrue(page.locator("#chat-filters").is_hidden())
        for text in (SUMMARY, "Семён Ёжов", "raw-markup"):
            self.assertFalse(page.evaluate("text=>document.body.innerHTML.includes(text)", text), text)
        self.assertFalse(page.evaluate("Boolean(CHATS||thread||listBefore||readMarks.size)"))

    def test_cursor_pages_filtering_and_native_back_preserve_position(self):
        page = self.open_page(width=320)
        self.assertEqual(self.rows(page), PEERS[:40])
        self.assertNotIn(FOREIGN, page.content())
        page.evaluate("scrollTo(0,document.documentElement.scrollHeight)")
        before = page.evaluate("scrollY")
        self.assertGreater(before, 0)
        page.locator("#more-chats").click()
        page.locator("#more-chats").wait_for(state="detached")
        self.assertEqual(self.rows(page), PEERS)
        self.assertAlmostEqual(page.evaluate("scrollY"), before, delta=1)
        cursor = [args for path, args in self.requests if path == "/api/chats"]
        self.assertEqual(
            cursor, [{"limit": ["40"]}, {"limit": ["40"], "before": [f"{self.stamp}.{PEERS[39]}"]}]
        )
        page.locator(f'[data-chat="{DEEP}"]').evaluate("e=>e.scrollIntoView({block:'center'})")
        before = page.evaluate("scrollY")
        self.enter_chat(page, DEEP)
        page.evaluate("window.pressBack()")
        self.assert_thread_closed(page)
        self.assertAlmostEqual(page.evaluate("scrollY"), before, delta=1)
        page.locator("#deleted-only").click()
        self.assertEqual(self.rows(page), [MAIN, OTHER, DEEP])
        page.locator("#chat-search").fill("@late_42")
        self.assertEqual(self.rows(page), [DEEP])
        page.locator("#chat-search").fill("Нет такого")
        self.assertEqual(self.rows(page), [])
        self.assertIn("Ничего не найдено", page.locator("#no-chats").inner_text())
        page.locator("#chat-search").fill("")
        page.locator("#deleted-only").click()
        for query in ("СЕМЁН", "Семен ежов", "  @SEMYON_TEST ", str(MAIN)):
            page.locator("#chat-search").fill(query)
            self.assertEqual(self.rows(page), [MAIN], query)
        page.evaluate("window.pressBack()")
        self.assertTrue(page.locator("#p-home").is_visible())

    def test_message_pagination_order_search_and_anchoring(self):
        page = self.open_page(theme="dark")
        self.assertEqual(page.locator(f'[data-chat="{MAIN}"] .bdg').inner_text(), "1")
        self.enter_chat(page)
        self.assertEqual(self.messages(page), list(range(86, 166)))
        self.assertEqual(page.locator(f'[data-chat="{MAIN}"] .bdg').count(), 0)
        self.assertIn("Удалено", page.locator('[data-mid="160"]').text_content())
        self.assertIn("изм.", page.locator('[data-mid="158"]').text_content())
        self.assertLessEqual(
            abs(page.locator("#msgs").evaluate("e=>e.scrollHeight-e.clientHeight-e.scrollTop")), 1
        )
        page.locator("#show-search").click()
        page.locator("#thread-query").fill("ЕЖИК")
        self.assertEqual(page.locator("#thread-hits").inner_text(), "2 / 2")
        self.assertEqual(page.locator(".b.current").get_attribute("data-mid"), "140")
        page.locator("#thread-query").press("Enter")
        self.assertEqual(page.locator(".b.current").get_attribute("data-mid"), "100")
        page.locator("#thread-next").click()
        self.assertEqual(page.locator(".b.current").get_attribute("data-mid"), "140")
        page.locator("#thread-prev").click()
        self.assertEqual(page.locator(".b.current").get_attribute("data-mid"), "100")
        with self.db as db:
            db.execute(
                "INSERT INTO chat_log VALUES (?,?,166,1,'text','Новая запись',NULL,?,0,0)",
                (ALICE, MAIN, self.stamp),
            )
        for anchor, first, count in ((86, 6, 4), (6, 1, 5)):
            page.locator("#msgs").evaluate("e=>e.scrollTop=0")
            row = page.locator(f'[data-mid="{anchor}"]')
            before = row.bounding_box()["y"]
            page.locator("[data-load-earlier]").click()
            page.locator(f'[data-mid="{first}"]').wait_for(state="attached")
            self.assertAlmostEqual(row.bounding_box()["y"], before, delta=1)
            self.assertEqual(self.messages(page), list(range(first, 166)))
            self.assertEqual(page.locator("#msgs .day").count(), 1)
            self.assertEqual(page.locator(".b.match").count(), count)
            self.assertEqual(page.locator(".b.current").get_attribute("data-mid"), "100")
        self.assertEqual(page.locator("[data-load-earlier]").count(), 0)
        self.assertEqual(page.locator("#thread-hits").inner_text(), "4 / 5")
        self.assertNotIn(FOREIGN, page.content())
        page.locator("#thread-query").fill("совпадений не будет")
        self.assertEqual(page.locator("#thread-hits").inner_text(), "Нет")
        self.assertTrue(page.locator("#thread-next").is_disabled())
        page.locator("#thread-query").press("Escape")
        self.assertTrue(page.locator("#thread-find").is_hidden())
        self.assertTrue(page.locator("#view").is_visible())
        page.locator("#back").click()
        self.assert_thread_closed(page)
        self.assertEqual(
            [args["before"][0] for path, args in self.requests if path == "/api/chat" and "before" in args],
            [f"{self.stamp}.86", f"{self.stamp}.6"],
        )

    def test_filter_stays_active_while_loading_older_chats(self):
        page = self.open_page(theme="dark", width=360)
        field = page.locator("#chat-search")
        field.fill("@late_42")
        self.assertEqual(self.rows(page), [])
        self.assertIn("Среди загруженных", page.locator("#no-chats").inner_text())
        page.locator("#more-chats").click()
        page.locator(f'[data-chat="{DEEP}"]').wait_for()
        self.assertEqual(self.rows(page), [DEEP])
        self.assertEqual(page.locator("#no-chats").count(), 0)
        self.enter_chat(page, DEEP)
        page.locator("#back").click()
        self.assertEqual(field.input_value(), "@late_42")
        self.assertEqual(self.rows(page), [DEEP])
        field.fill("")
        self.assertEqual(self.rows(page), PEERS)

    def test_special_characters_markup_and_keyboard_are_text_only(self):
        page = self.open_page(width=320)
        row = page.locator(f'[data-chat="{SECOND}"]')
        self.assertEqual(row.locator(".rn").text_content(), PAYLOAD)
        self.assertEqual(row.locator(".rl").text_content(), PAYLOAD)
        self.enter_chat(page, SECOND)
        self.assertEqual(page.locator("#vn").text_content(), PAYLOAD)
        self.assertEqual(page.locator("#msgs .tx").text_content(), PAYLOAD)
        self.assertEqual(page.locator("#msgs [data-msg]").get_attribute("data-msg"), PAYLOAD)
        page.locator("#show-search").click()
        for term in ('"raw-markup"', "<img", "текст  &  кавычки", "window.unescaped=true"):
            page.locator("#thread-query").fill(term)
            self.assertEqual(page.locator("#thread-hits").inner_text(), "1 / 1")
        page.locator("#thread-query").fill(".*[")
        self.assertEqual(page.locator("#thread-hits").inner_text(), "Нет")
        self.assertTrue(page.locator("#msgs").evaluate("el=>el.scrollWidth<=el.clientWidth+1"))
        page.locator("#peer-open").click()
        page.locator("#peer-card .peer-bio p").wait_for()
        self.assertEqual(page.locator("#peer-card .peer-bio p").text_content(), BIO)
        self.assertTrue(page.locator("#peer-telegram").is_hidden())
        self.assertEqual(page.locator('#raw-markup,img[src="/never"]').count(), 0)
        self.assertFalse(page.evaluate("Boolean(window.unescaped)"))
        page.evaluate("window.pressBack()")
        self.assertTrue(page.locator("#view").is_visible())
        page.evaluate("window.pressBack()")
        self.assert_thread_closed(page)
        self.assertNotIn("raw-markup", page.evaluate("JSON.stringify([localStorage,sessionStorage])"))

    def pause_next_response(self, page, prefix):
        """Hold one real HTTP response at the JSON decoding boundary."""
        page.evaluate(
            """prefix => {
          const fetchNow=window.fetch;
          window.fetch=async (...args)=>{
            const r=await fetchNow(...args);
            if(!String(args[0]).startsWith(prefix))return r;
            window.fetch=fetchNow;
            const read=r.json.bind(r);
            r.json=async ()=>{
              const result=await read();
              await new Promise(resolve=>window.releaseFirst=resolve);
              return result;
            };
            return r;
          };
        }""",
            prefix,
        )

    def test_cancelled_thread_result_cannot_replace_the_next_chat(self):
        page = self.open_page()
        self.pause_next_response(page, "/api/chat?")
        page.locator(f'[data-chat="{MAIN}"]').click()
        page.wait_for_function("typeof window.releaseFirst==='function'")
        self.assertTrue(page.locator("#msgs [role=status]").is_visible())
        page.locator("#back").click()
        self.assert_thread_closed(page)
        self.enter_chat(page, OTHER)
        page.evaluate("()=>new Promise(done=>{window.releaseFirst();requestAnimationFrame(()=>done())})")
        self.assertEqual(self.messages(page), [1])
        self.assertEqual(page.locator("#vn").text_content(), f"Имя {OTHER}")
        self.assertEqual(page.locator("#msgs .tx").text_content(), f"Заметка {OTHER}")
        self.assertEqual(page.locator(f'[data-chat="{MAIN}"] .bdg').count(), 1)
        page.keyboard.press("Escape")
        self.assert_thread_closed(page)

    def test_inflight_list_cannot_restore_history_after_account_revocation(self):
        page = self.open_page()
        page.locator("#chat-search").fill("@late_42")
        self.pause_next_response(page, "/api/chats?")
        page.locator("#more-chats").click()
        page.wait_for_function("typeof window.releaseFirst==='function'")
        self.assertTrue(page.locator("#more-chats").is_disabled())
        with self.db as db:
            db.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
        page.locator("#reload-list").click()
        page.wait_for_function("Boolean(ME?.access_required)")
        page.evaluate("()=>new Promise(done=>{window.releaseFirst();requestAnimationFrame(()=>done())})")
        self.assert_history_discarded(page)
        self.assertNotIn("Анна", page.locator("#chats").inner_text())

    def test_expired_login_while_paginating_removes_cached_messages_and_media(self):
        page = self.open_page(theme="dark")
        page.locator("#chat-search").fill("Семён")
        self.enter_chat(page)
        page.locator("#show-search").click()
        page.locator("#thread-query").fill(PRIVATE)
        self.assertIn(PRIVATE, page.locator(".b.current").text_content())
        # The next authenticated read fails against the real HTTP verifier.
        with patch.object(self.app, "BOT_TOKEN", "different-local-test-bot"):
            with page.expect_response(lambda r: urlsplit(r.url).path == "/api/chat") as response:
                page.locator("[data-load-earlier]").click()
            self.assertEqual(response.value.status, 401)
            page.wait_for_function("Boolean(ME?.expired)")
            self.assert_history_discarded(page)
            self.assertIn("Войди снова", page.locator("#chats").inner_text())
            self.assertFalse(page.evaluate("Boolean(ME.media_token)"))
            storage = page.evaluate("JSON.stringify([localStorage,sessionStorage])")
            for text in (PRIVATE, SUMMARY, "Семён Ёжов"):
                self.assertNotIn(text, storage)

    def test_plus_revocation_while_reading_removes_private_rows(self):
        page = self.open_page()
        self.enter_chat(page)
        self.app.api_admin_action("revoke", ALICE, 0)
        with page.expect_response(lambda r: urlsplit(r.url).path == "/api/chat") as response:
            page.locator("[data-load-earlier]").click()
        self.assertEqual(response.value.status, 403)
        page.wait_for_function("ME?.plus?.state==='none'")
        self.assert_history_discarded(page)
        self.assertTrue(page.locator("#chats [data-pay]").is_visible())
        self.assertNotIn("Войди снова", page.locator("#chats").inner_text())

    def test_removing_account_access_while_opening_peer_clears_the_sheet_and_history(self):
        page = self.open_page(theme="dark")
        self.enter_chat(page)
        with self.db as db:
            db.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
        with page.expect_response(lambda r: urlsplit(r.url).path == "/api/peer") as response:
            page.locator("#peer-open").click()
        self.assertEqual(response.value.status, 403)
        page.wait_for_function("Boolean(ME?.access_required)")
        self.assert_history_discarded(page)
        self.assertIn("/start", page.locator("#chats").inner_text())
        self.assertEqual(page.locator("#chats [data-pay]").count(), 0)

    def test_media_loading_preserves_scroll_and_detaches_private_sources_on_close(self):
        with self.db as db:
            db.executemany(
                "UPDATE chat_log SET deleted=1,content_type=?,file_id=? "
                "WHERE owner_id=? AND chat_id=? AND message_id=?",
                [
                    (kind, f"secret-{mid}", ALICE, MAIN, mid)
                    for mid, kind in (
                        (164, "photo"),
                        (162, "photo"),
                        (85, "photo"),
                        (121, "voice"),
                        (120, "video"),
                        (119, "document"),
                    )
                ],
            )
        self.media.side_effect = lambda file: (
            None if file == "secret-164" else (self.app.LOGO_PNG, "image/png")
        )
        page = self.open_page(theme="dark", width=320)
        self.enter_chat(page)

        def loaded(mid):
            page.wait_for_function(
                """id=>document.querySelector('[data-mid="'+id+'"] img')?.naturalWidth>0""",
                arg=mid,
            )
            page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")

        loaded(162)
        page.locator('[data-mid="164"] .fl').wait_for()
        self.assertIn("Вложение недоступно", page.locator('[data-mid="164"]').inner_text())
        self.assertLessEqual(
            abs(page.locator("#msgs").evaluate("e=>e.scrollHeight-e.clientHeight-e.scrollTop")), 1
        )
        page.locator("#msgs").evaluate("e=>e.scrollTop=0")
        anchor = page.locator('[data-mid="86"]')
        before = anchor.bounding_box()["y"]
        page.locator("[data-load-earlier]").click()
        loaded(85)
        self.assertAlmostEqual(anchor.bounding_box()["y"], before, delta=1)
        self.assertTrue(page.locator("#msgs").evaluate("e=>e.scrollWidth<=e.clientWidth+1"))
        for key in ("secret-162", "secret-85"):
            self.media.assert_any_call(key)
        for source in page.locator("#msgs img, #msgs audio, #msgs video, #msgs a").evaluate_all(
            "els=>els.map(e=>e.getAttribute('src')||e.getAttribute('href'))"
        ):
            self.assertTrue(source.startswith(f"/api/file?c={MAIN}&m="))
            self.assertNotIn("secret-", source)
            self.assertIn("&a=", source)
        page.evaluate("window.oldMedia=[...document.querySelectorAll('#msgs audio,#msgs video')]")
        page.locator("#back").click()
        self.assert_thread_closed(page)
        self.assertTrue(
            page.evaluate("oldMedia.length===2&&oldMedia.every(m=>m.paused&&!m.hasAttribute('src'))")
        )

    def test_transient_failure_retries_without_losing_message_cursor_or_read_markers(self):
        page = self.open_page()
        with patch.object(self.app, "api_chat", side_effect=self.app.RequestError(503, "busy")):
            page.locator(f'[data-chat="{MAIN}"]').click()
            page.locator("#thread-retry").wait_for()
            self.assertEqual(page.locator(f'[data-chat="{MAIN}"] .bdg').count(), 1)
        page.locator("#thread-retry").click()
        page.locator('[data-mid="86"]').wait_for(state="attached")
        self.assertEqual(self.messages(page), list(range(86, 166)))
        with patch.object(self.app, "api_chat", side_effect=self.app.RequestError(503, "busy")):
            page.locator("[data-load-earlier]").click()
            page.get_by_text("Повторить загрузку", exact=True).wait_for()
            self.assertEqual(self.messages(page), list(range(86, 166)))
        page.locator("[data-load-earlier]").click()
        page.locator('[data-mid="6"]').wait_for(state="attached")
        self.assertEqual(self.messages(page), list(range(6, 166)))
        self.assertEqual(
            [args["before"][0] for path, args in self.requests if path == "/api/chat" and "before" in args],
            [f"{self.stamp}.86"] * 2,
        )

    def test_guest_paused_and_cleared_empty_states(self):
        guest = self.open_page(uid=None, ready=False)
        self.assertIn("Открой чаты в Telegram", guest.locator("#chats").inner_text())
        self.assertEqual(self.requests, [])
        with self.db as db:
            db.execute("INSERT INTO daruv_paused_history VALUES(?)", (ALICE,))
        page = self.open_page()
        self.assertTrue(page.locator("#history-mode").is_visible())
        self.enter_chat(page)
        page.evaluate("window.pressBack()")
        with self.db as db:
            db.execute("DELETE FROM chat_log WHERE owner_id=?", (ALICE,))
            db.execute("DELETE FROM chat_peers WHERE owner_id=?", (ALICE,))
        page.locator("#reload-list").click()
        page.locator("#chats .empty").wait_for()
        self.assertIn("Запись на паузе", page.locator("#chats").inner_text())
        self.assertTrue(page.locator("#chat-filters").is_hidden())
        self.assertEqual(page.locator("#chats img").count(), 0)
        self.assertNotIn(SUMMARY, page.locator("#chats").inner_text())
        self.assertFalse(page.evaluate("Boolean(readMarks.size)"))
        page.locator("#history-mode").click()
        self.assertTrue(page.locator("#p-me").is_visible())


if __name__ == "__main__":
    unittest.main()
