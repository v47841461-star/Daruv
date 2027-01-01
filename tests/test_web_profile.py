"""Exercise the profile and account controls against the local Mini App server.

Only synthetic users and a temporary database are used. The browser intercepts
every external request, including the Telegram script. The bot never runs. The
server's Telegram invoice transport is mocked, as is every native client action.
Run python tests/test_web_profile.py with Playwright and Chromium installed.
"""

import json
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __package__:
    from .test_backend_http import (
        ADMIN,
        ALICE,
        BOB,
        GUEST,
        access_key,
        launch,
        load_test_server,
    )
else:
    from test_backend_http import (
        ADMIN,
        ALICE,
        BOB,
        GUEST,
        access_key,
        launch,
        load_test_server,
    )

import daruv_auto
import daruv_preferences as prefs

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

DAY = 86400
INVOICE = "https://t.me/$test-only"
SDK = "https://telegram.org/js/telegram-web-app.js"
_FAKE_TELEGRAM = """
window.tgTest = {
  events:{},links:[],invoices:[],confirms:[],colors:{},installed:0,
  emit(name){this.events[name]?.()},
  finish(status){const f=this.invoiceCallback; this.invoiceCallback=null; f(status)},
  answer(agreed){const f=this.confirmCallback; this.confirmCallback=null; f(agreed)}
};
window.Telegram = { WebApp:{
  initData: __INIT__, initDataUnsafe:{user:{id: __ID__,first_name:'Тест'}},
  colorScheme: __SCHEME__, isVersionAtLeast:() => true, ready(){}, expand(){}, disableVerticalSwipes(){},
  onEvent(name, f){tgTest.events[name] = f},
  setHeaderColor(c){tgTest.colors.header=c},
  setBackgroundColor(c){tgTest.colors.bg=c},
  setBottomBarColor(c){tgTest.colors.bar=c},
  checkHomeScreenStatus(f){f('missed')},
  addToHomeScreen(){tgTest.installed++;tgTest.emit('homeScreenAdded')},
  BackButton: {
    onClick(f){tgTest.goBack=f},
    show(){tgTest.backVisible=true},
    hide(){tgTest.backVisible=false}
  },
  SettingsButton: {
    onClick(f){tgTest.goSettings=f},
    show(){tgTest.settingsVisible=true}
  },
  HapticFeedback:{selectionChanged(){},impactOccurred(){},notificationOccurred(){}},
  openTelegramLink(url){tgTest.links.push(url)},
  openInvoice(url,callback){tgTest.invoices.push(url);tgTest.invoiceCallback=callback},
  showConfirm(text,callback){tgTest.confirms.push(text);tgTest.confirmCallback=callback}
}};
"""


@unittest.skipIf(
    sync_playwright is None or not shutil.which("chromium"),
    "Requires Playwright and Chromium",
)
class WebProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        storage = tempfile.TemporaryDirectory()
        cls.addClassCleanup(storage.cleanup)
        cls.app = load_test_server(Path(storage.name))
        mock_http = patch.object(cls.app, "urlopen", side_effect=AssertionError("No real outbound traffic"))
        cls.addClassCleanup(mock_http.stop)
        cls.http = mock_http.start()
        cls.server = cls.app.start_background_server("127.0.0.1", 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.db = self.app.db_connect()
        self.addCleanup(self.db.close)
        self.post = self.enterContext(
            patch.object(self.app, "tg_post", return_value={"ok": True, "result": INVOICE})
        )
        self.enterContext(patch.object(self.app, "_INVOICE_WINDOW", self.app._RequestWindow(12, 60)))
        self.http.reset_mock()
        self.addCleanup(self.http.assert_not_called)
        self.problems = []
        self.requests = []
        self.addCleanup(self.assertEqual, self.problems, [])
        now = int(time.time())
        with self.db as db:
            for table in (
                "settings",
                "users",
                "afk_status",
                "daruv_activity",
                "daruv_feedback",
                "daruv_return_offer",
                "daruv_acquisition",
                "daruv_preferences",
                "daruv_outgoing_style",
                "daruv_paused_history",
                "daruv_auto_mode",
                "daruv_auto_timing",
                "daruv_auto_pending",
            ):
                db.execute(f"DELETE FROM {table}")
            db.executemany(
                "INSERT INTO users(user_id,username,full_name,created_at) VALUES(?,?,?,?)",
                [
                    (ALICE, "alice", "Алиса Ёлкина", now),
                    (BOB, "bob", "Борис", now - 10 * DAY),
                    (ADMIN, "admin", "Администратор", now - 31 * DAY),
                    (GUEST, "guest", "Гость", now),
                ],
            )
            db.execute(
                "UPDATE users SET is_connected=1,business_connection_id='only-in-test-db',balance=13,"
                "trial_used=1,plus_until=?,trial_until=? WHERE user_id=?",
                (now + 5 * DAY, now + 5 * DAY, ALICE),
            )
            db.execute(
                "UPDATE users SET referrer_id=?,ref_verified=1 WHERE user_id=?",
                (ALICE, BOB),
            )
            db.executemany(
                "INSERT INTO settings VALUES(?,?)",
                [(access_key(ALICE), "1"), (access_key(BOB), "1")],
            )

    def open(
        self,
        uid=ALICE,
        *,
        path="/?tab=me",
        scheme="light",
        system="light",
        saved=None,
        block_storage=False,
        token=None,
        sdk="",
        size=(390, 844),
    ):
        if token is None:
            token = launch(uid) if uid is not None else ""
        page = self.browser.new_page(
            is_mobile=size[0] < 800,
            has_touch=size[0] < 800,
            reduced_motion="reduce",
            color_scheme=system,
            viewport={"width": size[0], "height": size[1]},
        )
        self.addCleanup(page.close)
        page.set_default_timeout(8_000)
        page.on("pageerror", lambda err: self.problems.append(str(err)))
        if block_storage:
            page.add_init_script("""
                Object.defineProperty(window,'localStorage',{get(){
                  throw new DOMException('Blocked in test','SecurityError')
                }})
            """)
        if saved is not None:
            page.add_init_script(
                "if (localStorage.getItem('daruv:theme') === null) localStorage.setItem('daruv:theme',"
                + json.dumps(saved)
                + ");"
            )
        telegram = (
            _FAKE_TELEGRAM.replace("__INIT__", json.dumps(token))
            .replace("__ID__", json.dumps(uid))
            .replace("__SCHEME__", json.dumps(scheme))
            + sdk
        )

        def offline(route):
            req = route.request
            if req.url == SDK:
                if req.headers.get("x-init"):
                    self.problems.append("Private authorization sent to script host")
                return route.fulfill(body=telegram, content_type="application/javascript")
            if not req.url.startswith(self.origin + "/"):
                self.problems.append("Unexpected outbound request")
                return route.abort()
            if any(marker in req.url for marker in ("auth_date=", "query_id=", "hash=", "only-in-test-db")):
                self.problems.append("Sensitive material in URL")
            endpoint = urlsplit(req.url).path
            if endpoint.startswith("/api/"):
                if not token or req.headers.get("x-init") != token:
                    self.problems.append("Unexpected credential on " + endpoint)
                self.requests.append((req.method, endpoint))
            return route.continue_()

        page.route("**/*", offline)
        page.goto(self.origin + path, wait_until="domcontentloaded")
        self.ready(page)
        return page

    def ready(self, page):
        page.locator("#me .pf, #me .empty").first.wait_for(state="attached")
        page.locator("#appearance [aria-pressed=true]").wait_for(state="attached")
        self.no_overflow(page)

    def no_overflow(self, page):
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        for selector in ("#ov .sheet", "#adm.on .body", "#p-me:not(.hidden)"):
            for node in page.locator(selector).all():
                self.assertTrue(
                    node.evaluate("node=>node.scrollWidth <= node.clientWidth + 1"),
                    selector,
                )

    def click_api(self, page, selector, path, status=200):
        with page.expect_response(lambda resp: urlsplit(resp.url).path == path) as result:
            page.locator(selector).click()
        self.assertEqual(result.value.status, status)
        return result.value

    def open_admin(self, page):
        page.locator("#me [data-admin]").click()
        page.locator("#adm.on #alist [data-user]").first.wait_for()
        page.locator("[data-backup-create]").wait_for()
        self.no_overflow(page)

    def user(self, uid):
        return self.db.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()

    def theme(self, page, mode, scheme):
        page.wait_for_function("s => document.documentElement.dataset.theme === s", arg=scheme)
        self.assertEqual(page.locator("html").get_attribute("data-appearance"), mode)
        self.assertEqual(
            page.locator("#appearance [aria-pressed=true]").get_attribute("data-mode"),
            mode,
        )
        self.assertEqual(
            page.evaluate("getComputedStyle(document.documentElement).colorScheme"),
            scheme,
        )
        color = "#09090c" if scheme == "dark" else "#fff4fa"
        self.assertEqual(page.locator('meta[name="theme-color"]').get_attribute("content"), color)
        self.assertEqual(page.evaluate("tgTest.colors"), {"header": color, "bg": color, "bar": color})

    def contains(self, page, selector, text):
        page.locator(selector).filter(has_text=text).wait_for(state="attached")

    def test_profile_account_referral_and_native_buttons(self):
        p = self.open(size=(320, 568), scheme="dark")
        self.assertEqual(p.locator("#me h2").text_content(), "Алиса")
        self.assertEqual(p.locator("#me .nk").text_content(), "@alice")
        self.assertEqual(p.locator("#me .stat b").all_text_contents(), ["13", "0"])
        self.assertIn("Пробный доступ до", p.locator("#me .profile-plan").text_content())
        self.assertTrue(p.locator("#history-pref").is_visible())
        self.assertFalse(p.locator("[data-admin]").count())
        p.locator("#me [data-invite]").click()
        self.assertEqual(p.locator(".invite-total b").text_content(), "1")
        ref = f"https://t.me/test_daruv_bot?start=ref_{ALICE}"
        self.assertEqual(p.locator("#ov .example").get_attribute("data-c"), ref)
        self.no_overflow(p)
        p.locator("#share-friend").click()
        self.assertEqual(p.evaluate("new URL(tgTest.links.at(-1)).searchParams.get('url')"), ref)
        p.evaluate("tgTest.goBack()")
        p.locator("#ov .sheet").wait_for(state="detached")
        p.locator("#install").click()
        self.assertEqual(p.evaluate("tgTest.installed"), 1)
        self.assertTrue(p.locator("#install").is_hidden())
        p.locator("[data-support]").click()
        p.locator("[data-openbot=privacy]").click()
        self.assertEqual(
            p.evaluate("tgTest.links.at(-1)"),
            "https://t.me/test_daruv_bot?start=privacy",
        )
        p.keyboard.press("Escape")
        p.evaluate("tgTest.goBack()")
        p.locator("#p-home").wait_for()
        self.assertFalse(p.evaluate("tgTest.backVisible"))
        p.evaluate("tgTest.goSettings()")
        p.locator("#p-me").wait_for()
        self.assertTrue(p.evaluate("tgTest.backVisible"))
        self.post.assert_not_called()

    def test_guest_requires_telegram_but_can_preview(self):
        p = self.open(None, size=(320, 568))
        self.contains(p, "#me .empty", "Вход через Telegram")
        self.assertTrue(p.locator("#history-pref").is_hidden())
        p.locator("#ui-sound").click()
        self.assertEqual(p.evaluate("localStorage.getItem('daruv_ui_sound')"), "1")
        p.locator("#home-style-open").click()
        p.locator("[data-style-choice=cute]").click()
        self.assertEqual(
            p.locator("[data-style-choice=natural]").get_attribute("aria-pressed"),
            "true",
        )
        p.keyboard.press("Escape")
        p.locator("#tabs [data-t=home]").click()
        p.locator("#open-reply").click()
        self.contains(p, "#home-auto", "в Telegram")
        self.assertFalse(p.locator("#home-save").count())
        p.keyboard.press("Escape")
        p.locator("#p-home [data-pay]").click()
        self.assertFalse(p.locator("[data-buy]").count())
        self.assertEqual(self.requests, [])
        self.post.assert_not_called()

    def test_locked_or_expired_launch_has_no_account_actions(self):
        for uid, token, message in [
            (GUEST, None, "Нужен /start"),
            (ALICE, launch(when=int(time.time()) - DAY - 1), "Сеанс завершён"),
        ]:
            with self.subTest(message=message):
                p = self.open(uid, token=token)
                self.contains(p, "#me .empty", message)
                self.assertFalse(p.locator("#me [data-admin],#me [data-pay],#me [data-invite]").count())
                p.locator("#ui-sound").click()
                self.assertTrue(p.locator("#history-pref").is_hidden())
                p.locator("#tabs [data-t=home]").click()
                p.locator("#p-home [data-pay]").click()
                self.assertFalse(p.locator("[data-buy]").count())
                self.assertTrue(p.locator("#ov [data-openbot]").is_visible())
                self.assertNotIn("POST", [method for method, path in self.requests])
                self.post.assert_not_called()

    def test_locked_profile_and_free_chat_preview_do_not_require_account_access(self):
        p = self.open(GUEST, size=(320, 568))
        p.locator("#me [data-openbot=access]").click()
        self.assertTrue(p.evaluate("tgTest.links.at(-1)").endswith("?start=access"))
        p.locator("[data-t=home]").click()
        for tile, mode in [("[data-style-open]", "cute"), ("#open-reply", "auto")]:
            p.locator(tile).first.click()
            self.assertEqual(p.locator("[data-trial-style][aria-pressed=true]").get_attribute("data-trial-style"), mode)
            self.no_overflow(p)
            p.locator("[data-openbot=draft]").click()
            self.assertEqual(p.evaluate("tgTest.links.at(-1)"), "https://t.me/test_daruv_bot?start=draft")
            p.keyboard.press("Escape")
        self.assertNotIn("POST", [method for method, path in self.requests])

    def test_telegram_theme_manual_override_and_reload(self):
        p = self.open(scheme="dark", system="light", size=(320, 568))
        self.theme(p, "auto", "dark")
        p.evaluate("Telegram.WebApp.colorScheme='light';tgTest.emit('themeChanged')")
        self.theme(p, "auto", "light")
        p.locator("[data-mode=light]").click()
        p.evaluate("Telegram.WebApp.colorScheme='dark';tgTest.emit('themeChanged')")
        self.theme(p, "light", "light")
        p.reload()
        self.ready(p)
        self.theme(p, "light", "light")
        p.locator("[data-mode=dark]").click()
        self.theme(p, "dark", "dark")
        self.assertEqual(p.evaluate("localStorage.getItem('daruv:theme')"), "dark")
        self.assertTrue(
            p.locator("#appearance button").evaluate_all(
                "bs => bs.length === 3 && bs.every(b=> b.clientHeight >= 44 && b.scrollWidth <= b.clientWidth + 1)"
            )
        )
        p.locator("[data-mode=auto]").click()
        self.theme(p, "auto", "dark")
        self.assertEqual(p.evaluate("localStorage.getItem('daruv:theme')"), "auto")
        self.no_overflow(p)

    def test_unsigned_auto_theme_follows_device_and_other_tabs(self):
        p = self.open(None, scheme="light", system="dark", size=(1280, 820), saved="unknown")
        self.theme(p, "auto", "dark")
        p.emulate_media(color_scheme="light")
        self.theme(p, "auto", "light")
        p.evaluate("""localStorage.setItem('daruv:theme','dark');
            dispatchEvent(new StorageEvent('storage',{key:'daruv:theme'}))""")
        self.theme(p, "dark", "dark")
        p.evaluate("""localStorage.removeItem('daruv:theme');
            dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))""")
        self.theme(p, "auto", "light")
        self.no_overflow(p)
        self.assertEqual(self.requests, [])

    def test_theme_and_account_with_storage_blocked(self):
        p = self.open(block_storage=True, scheme="dark", size=(320, 568))
        self.theme(p, "auto", "dark")
        p.locator("[data-mode=light]").click()
        p.evaluate("tgTest.emit('themeChanged')")
        self.theme(p, "light", "light")
        self.click_api(p, "#ui-sound", "/api/preferences")
        self.assertTrue(prefs.settings(self.db, ALICE)["sound"])
        p.reload()
        self.ready(p)
        self.theme(p, "auto", "dark")
        self.assertEqual(p.locator("#ui-sound").get_attribute("aria-pressed"), "true")

    def test_auto_reply_round_trip_escapes_text_and_preserves_away_status(self):
        with self.db:
            self.db.execute("INSERT INTO afk_status VALUES(?,?,?)", (ALICE, "important", 1))
        p = self.open(path="/", size=(320, 568), scheme="dark")
        p.locator("#open-reply").click()
        self.assertEqual(p.locator("#home-text").get_attribute("maxlength"), "500")
        self.assertEqual(
            p.locator("#home-delay option").evaluate_all("opts=>opts.map(o=>Number(o.value))"),
            list(daruv_auto.DELAY_MINUTES),
        )
        p.locator("#home-auto [data-template]").first.click()
        self.assertTrue(p.locator("#home-text").input_value())
        message = 'Позже!</textarea><img src=x onerror="window.injected=true"> & <b>текст</b>'
        p.locator("#home-text").fill(" " + message + " ")
        p.locator("#home-delay").select_option("45")
        self.no_overflow(p)
        result = self.click_api(p, "#home-save", "/api/auto")
        self.assertEqual(
            result.request.post_data_json,
            {"section": "home", "text": message, "delayed": True, "delay_minutes": 45},
        )
        self.contains(p, "#reply-state", "Включён")
        mode = daruv_auto.auto_mode(self.db, ALICE)
        self.assertEqual((mode["text"], mode["delay_minutes"], mode["delayed"]), (message, 45, True))
        p.reload()
        self.ready(p)
        p.locator("#open-reply").click()
        self.assertEqual(p.locator("#home-text").input_value(), message)
        self.assertEqual(p.locator("#home-delay").input_value(), "45")
        self.assertFalse(p.locator("#home-auto img").count())
        self.assertFalse(p.evaluate("!!window.injected"))
        self.assertNotIn("Позже!", p.evaluate("JSON.stringify([localStorage,sessionStorage])"))
        p.locator('[data-template=""]').click()
        self.click_api(p, "#home-save", "/api/auto")
        self.contains(p, "#reply-state", "Выключен")
        self.assertFalse(daruv_auto.auto_mode(self.db, ALICE)["delayed"])
        self.assertEqual(
            self.db.execute("SELECT reason FROM afk_status WHERE owner_id=?", (ALICE,)).fetchone()[0],
            "important",
        )

    def test_auto_reply_failed_save_can_retry_without_losing_draft(self):
        p = self.open(path="/")
        p.locator("#open-reply").click()
        p.locator("#home-text").fill("Важный черновик")
        p.route(self.origin + "/api/auto", lambda route: route.abort(), times=1)
        p.locator("#home-save").click()
        self.contains(p, "#toast", "Не удалось сохранить")
        self.assertEqual(p.locator("#home-text").input_value(), "Важный черновик")
        self.assertFalse(daruv_auto.auto_mode(self.db, ALICE)["delayed"])
        self.click_api(p, "#home-save", "/api/auto")
        self.contains(p, "#reply-state", "Включён")
        self.assertEqual(daruv_auto.auto_mode(self.db, ALICE)["text"], "Важный черновик")

    def test_outgoing_styles_match_bot_and_can_be_removed(self):
        p = self.open(size=(320, 568))
        p.locator("#home-style-open").click()
        demos = p.locator("[data-style-choice]").evaluate_all("""buttons=>Object.fromEntries(
            buttons.map(b=>[b.dataset.styleChoice,b.querySelector('.style-bubble').textContent]))""")
        self.assertEqual(demos, prefs.style_examples())
        self.assertTrue(p.locator("#style-reset").is_disabled())
        self.no_overflow(p)
        change = self.click_api(p, "[data-style-choice=cute]", "/api/preferences")
        self.assertEqual(change.request.post_data_json, {"key": "outgoing_style", "value": "cute"})
        p.locator("[data-style-choice=cute][aria-pressed=true]").wait_for()
        self.assertEqual(prefs.settings(self.db, ALICE)["outgoing_style"], "cute")
        p.reload()
        self.ready(p)
        for selector in ("#home-style-label", "#style-tile"):
            self.assertEqual(p.locator(selector).text_content(), prefs.STYLES["cute"][0])
        p.locator("#home-style-open").click()
        self.click_api(p, "#style-reset", "/api/preferences")
        p.locator("[data-style-choice=natural][aria-pressed=true]").wait_for()
        self.assertEqual(prefs.settings(self.db, ALICE)["outgoing_style"], "natural")
        self.assertEqual(prefs.settings(self.db, ALICE)["style"], "natural")

    def test_outage_rolls_back_sound_and_style_selection(self):
        p = self.open()
        p.route(self.origin + "/api/preferences", lambda route: route.abort(), times=2)
        p.locator("#ui-sound").click()
        self.contains(p, "#toast", "Не удалось сохранить настройку")
        self.assertEqual(p.locator("#ui-sound").get_attribute("aria-pressed"), "false")
        self.assertEqual(p.evaluate("localStorage.getItem('daruv_ui_sound')"), "0")
        p.locator("#home-style-open").click()
        p.locator("[data-style-choice=kind]").click()
        self.contains(p, "#toast", "Не удалось сохранить стиль")
        self.assertTrue(p.locator("[data-style-choice=kind]").is_enabled())
        self.assertEqual(p.locator("[data-style-choice=natural]").get_attribute("aria-pressed"), "true")
        settings = prefs.settings(self.db, ALICE)
        self.assertFalse(settings["sound"])
        self.assertEqual(settings["outgoing_style"], "natural")

    def test_discovery_bonus_updates_profile_and_cannot_be_claimed_again(self):
        p = self.open(BOB, path="/")
        # Dispatch a second burst before the first response to exercise the pending guard.
        burst = "n=>{for(let i=0;i<n;i++) document.getElementById('home-mark').click()}"
        with p.expect_response(self.origin + "/api/bonus/redeem") as result:
            p.evaluate(burst, 14)
        self.assertEqual(result.value.json()["status"], "granted")
        self.contains(p, "#premium-status", "Plus ✓")
        self.contains(p, "#me [data-pay]", "Продлить")
        granted = self.user(BOB)["plus_until"]
        self.assertAlmostEqual(granted, time.time() + DAY, delta=30)
        self.assertEqual(self.requests.count(("POST", "/api/bonus/redeem")), 1)
        p.reload()
        self.ready(p)
        with p.expect_response(self.origin + "/api/bonus/redeem") as result:
            p.evaluate(burst, 7)
        self.assertEqual(result.value.json()["status"], "already")
        self.assertEqual(self.user(BOB)["plus_until"], granted)
        self.assertEqual(self.user(BOB)["trial_used"], 0)
        self.post.assert_not_called()

    def plans(self, p):
        self.click_api(p, "#me [data-pay]", "/api/shop/open")
        p.locator("#ov [data-buy]").first.wait_for()
        self.no_overflow(p)

    def pay(self, p, key):
        result = self.click_api(p, f'[data-buy="{key}"]', "/api/invoice")
        p.wait_for_function("tgTest.invoiceCallback != null")
        self.assertEqual(p.evaluate("tgTest.invoices.at(-1)"), INVOICE)
        self.assertEqual(p.locator("[data-buy]:enabled").count(), 0)
        return result

    def test_setting_style_from_miniapp_preserves_chat_privacy_and_activation_counts(self):
        with self.db:
            self.db.execute("INSERT INTO daruv_acquisition(user_id,source,started_at) VALUES(?,?,?)",
                            (BOB, "chat", int(time.time())))
        p = self.open(BOB,path="/",size=(320,568))
        p.locator("[data-style-open]").first.click()
        self.assertTrue(p.locator("[data-openbot=connect]").is_visible())
        self.click_api(p, "[data-style-choice=cute]", "/api/preferences")
        self.contains(p, "#toast", "Осталось подключить чат")
        events = self.db.execute("SELECT mini,configured,real,connected FROM daruv_acquisition WHERE user_id=?",
                                 (BOB,)).fetchone()
        self.assertEqual(tuple(events), (1,1,0,0))
        self.no_overflow(p)
        self.post.assert_not_called()

    def test_free_week_is_visible_before_plans_and_feedback_is_recorded(self):
        p = self.open(BOB, size=(320, 568))
        self.plans(p)
        self.contains(p, "#ov .trial", "7 дней бесплатно")
        self.assertTrue(
            p.locator("#ov .trial").evaluate("""trial=>Boolean(
            trial.compareDocumentPosition(document.querySelector('[data-buy]')) &
            Node.DOCUMENT_POSITION_FOLLOWING)""")
        )
        prices = p.locator("[data-buy]").evaluate_all("""buttons=>Object.fromEntries(
            buttons.map(b=>[b.dataset.buy,Number(b.dataset.price)]))""")
        self.assertEqual(prices, self.app.plan_prices())
        p.locator("#ov [data-openbot=connect]").click()
        self.assertEqual(
            p.evaluate("tgTest.links.at(-1)"),
            "https://t.me/test_daruv_bot?start=connect",
        )
        p.locator("[data-feedback-open]").click()
        self.click_api(p, "[data-feedback=cost]", "/api/feedback")
        p.locator("#ov .sheet").wait_for(state="detached")
        self.assertEqual(
            self.db.execute("SELECT reason FROM daruv_feedback WHERE user_id=?", (BOB,)).fetchone()[0],
            "cost",
        )
        self.assertEqual(self.user(BOB)["trial_used"], 0)
        self.post.assert_not_called()

    def test_first_return_personal_price_consistent_with_invoice_and_badge(self):
        with self.db:
            self.db.execute("INSERT INTO daruv_return_offer(user_id,last_seen) VALUES(?,?)",
                            (BOB, int(time.time()) - 3*DAY - 2))
        p = self.open(BOB, scheme="dark", size=(320, 568))
        p.locator("#tabs [data-t=home]").click()
        self.contains(p, "#premium-status", "40 ★")
        self.no_overflow(p)
        p.locator("#p-home [data-pay]").click()
        self.contains(p, "#ov .trial", "С возвращением")
        self.assertEqual(p.locator('[data-buy="30d"]').get_attribute("data-price"), "40")
        self.assertFalse(p.locator("[data-openbot=return]").count())
        self.no_overflow(p)
        self.assertEqual(self.pay(p, "30d").request.post_data_json, {"plan": "30d", "expected_price": 40})
        p.evaluate("tgTest.finish('cancelled')")

    def test_reminder_option_does_not_enable_it_in_the_mini_app(self):
        with self.db:
            self.db.execute("INSERT INTO daruv_return_offer(user_id,last_seen) VALUES(?,?)",
                            (BOB, int(time.time())))
        p = self.open(BOB)
        self.plans(p)
        p.locator("[data-openbot=return]").click()
        self.assertEqual(p.evaluate("tgTest.links.at(-1)"), "https://t.me/test_daruv_bot?start=return")
        self.assertEqual(self.db.execute("SELECT notify FROM daruv_return_offer WHERE user_id=?", (BOB,)).fetchone()[0], 0)
        self.post.assert_not_called()

    def test_stars_invoice_cancel_retry_failure_and_pending(self):
        self.app.setting_set("price_7d", "41")
        p = self.open(scheme="dark", size=(320, 568))
        previous = self.user(ALICE)["plus_until"]
        self.plans(p)
        self.assertFalse(p.locator("#ov .trial").count())
        self.contains(p, '[data-buy="7d"] .pr', "41")
        result = self.pay(p, "7d")
        self.assertEqual(result.request.post_data_json, {"plan": "7d", "expected_price": 41})
        method, invoice = self.post.call_args.args
        self.assertEqual(
            (
                method,
                invoice["payload"],
                invoice["currency"],
                invoice["prices"][0]["amount"],
            ),
            ("createInvoiceLink", "daruv_plus:7d", "XTR", 41),
        )
        p.evaluate("tgTest.finish('cancelled')")
        self.contains(p, "#pay-state", "Оплата отменена")
        self.pay(p, "30d")
        p.evaluate("tgTest.finish('failed')")
        self.contains(p, "#pay-state", "Оплата не прошла")
        self.pay(p, "unlimited")
        p.evaluate("tgTest.finish('pending')")
        self.contains(p, "#pay-state", "Платёж обрабатывается")
        self.assertFalse(p.locator("[data-buy]:enabled").count())
        p.keyboard.press("Escape")
        self.plans(p)
        self.assertFalse(p.locator("[data-buy]:enabled").count())
        self.assertEqual(self.user(ALICE)["plus_until"], previous)
        self.assertEqual(self.post.call_count, 3)

    def test_late_payment_after_polling_and_unrelated_bonus_can_be_verified(self):
        p = self.open(BOB)
        self.plans(p)
        self.pay(p, "30d")
        p.evaluate("tgTest.finish('pending');paymentCheck++")  # End the automatic polling loop.
        self.contains(p, "#pay-state", "Платёж обрабатывается")
        with self.db:
            self.db.execute("UPDATE users SET plus_until=? WHERE user_id=?", (int(time.time()) + DAY, BOB))
        self.click_api(p, "#check-payment", "/api/me")
        self.contains(p, "#pay-state", "Ожидаем подтверждение")
        self.assertFalse(p.locator("[data-buy]:enabled").count())
        with self.db:
            self.db.execute("UPDATE users SET plus_until=?,stars_spent=50 WHERE user_id=?",
                            (int(time.time()) + 31*DAY, BOB))
        self.click_api(p, "#check-payment", "/api/me")
        p.locator("#ov .sheet").wait_for(state="detached")
        self.plans(p)
        self.assertEqual(p.locator("[data-buy]:enabled").count(), 3)
        self.post.assert_called_once()

    def test_paid_callback_requires_confirmation_from_server(self):
        p = self.open(BOB)
        self.plans(p)
        self.pay(p, "30d")
        with p.expect_response(self.origin + "/api/me") as fetch:
            p.evaluate("tgTest.finish('paid')")
        self.assertEqual(fetch.value.json()["plus"]["state"], "none")
        self.assertEqual(p.locator("#premium-status").text_content(), "Plus")
        self.assertEqual(self.user(BOB)["plus_until"], 0)
        # Reproduce the delayed bot update in the disposable database only.
        with self.db:
            self.db.execute(
                "UPDATE users SET plus_until=?,stars_spent=50 WHERE user_id=?",
                (int(time.time()) + 30 * DAY, BOB),
            )
        self.contains(p, "#premium-status", "Plus ✓")
        self.contains(p, "#me [data-pay]", "Продлить")
        self.assertFalse(p.locator("#ov .sheet").count())
        self.assertNotIn(("GET", "/api/chats"), self.requests)
        self.post.assert_called_once()

    def test_reprice_or_lifetime_access_blocks_an_outdated_invoice(self):
        p = self.open(size=(1280, 820))
        self.plans(p)
        self.app.setting_set("price_7d", "83")
        stale = self.click_api(p, '[data-buy="7d"]', "/api/invoice", 409)
        self.assertEqual(stale.json()["error"], "price_changed")
        self.contains(p, '[data-buy="7d"] .pr', "83")
        self.app.api_admin_action("grant", ALICE, -1)
        stale = self.click_api(p, '[data-buy="7d"]', "/api/invoice", 409)
        self.assertEqual(stale.json()["error"], "forever")
        self.contains(p, "#premium-status", "Plus ∞")
        self.contains(p, "#ov", "Plus навсегда")
        self.assertFalse(p.locator("[data-buy],#me [data-pay]").count())
        self.assertEqual(p.evaluate("tgTest.invoices"), [])
        self.post.assert_not_called()

    def test_invoice_transport_failure_can_retry_and_old_clients_are_blocked(self):
        p = self.open(sdk="delete Telegram.WebApp.openInvoice")
        self.plans(p)
        p.locator('[data-buy="7d"]').click()
        self.contains(p, "#toast", "Обнови Telegram")
        self.assertNotIn(("POST", "/api/invoice"), self.requests)
        self.post.assert_not_called()
        p = self.open()
        self.plans(p)
        self.post.side_effect = OSError("test-internal-error")
        self.click_api(p, '[data-buy="30d"]', "/api/invoice", 502)
        self.contains(p, "#pay-state", "Не удалось открыть счёт")
        self.assertNotIn("test-internal-error", p.locator("body").text_content())
        self.assertEqual(p.evaluate("tgTest.invoices"), [])
        self.post.side_effect = None
        self.pay(p, "30d")
        p.evaluate("tgTest.finish('cancelled')")

    def test_unavailable_profile_retries_pricing_without_guessing_prices(self):
        p = self.open()
        p.route(self.origin + "/api/me", lambda route: route.abort(), times=2)
        p.reload()
        self.ready(p)
        self.contains(p, "#me .notice", "Нет связи")
        self.assertTrue(p.locator("#history-pref").is_hidden())
        p.locator("#tabs [data-t=home]").click()
        p.locator("#p-home [data-pay]").click()
        self.contains(p, "#plans-loading", "Не удалось")
        self.assertFalse(p.locator("[data-buy]").count())
        self.click_api(p, "#ov [data-pay]", "/api/me")
        p.locator("[data-buy]").first.wait_for()
        self.assertTrue(p.locator("#history-pref").evaluate("btn=>!btn.hidden"))
        self.post.assert_not_called()

    def test_profile_and_admin_names_are_only_rendered_as_text(self):
        bad = '</h3><img src=x onerror="window.injected=true"> & <em>имя</em>'
        with self.db:
            self.db.execute(
                "UPDATE users SET username=?,full_name=? WHERE user_id=?",
                (bad, bad, ALICE),
            )
        p = self.open(size=(320, 568))
        self.assertEqual(p.locator("#me .nk").text_content(), "@" + bad)
        self.assertFalse(p.locator("#me img, #me em").count())
        self.assertFalse(p.evaluate("!!window.injected"))
        self.assertFalse(
            p.evaluate("""[localStorage,sessionStorage,document.body.innerText].some(
            source=>[Telegram.WebApp.initData,ME.media_token,'only-in-test-db'].some(
            secret=>secret && JSON.stringify(source).includes(secret)))""")
        )
        admin = self.open(ADMIN, size=(320, 568), sdk="delete Telegram.WebApp.showConfirm")
        self.open_admin(admin)
        row = admin.locator(f'#alist [data-user="{ALICE}"]')
        self.assertEqual(row.locator(".rn").text_content(), bad)
        row.click()
        admin.locator("[data-act=revoke]").click()
        self.assertEqual(admin.locator("#ov h3").text_content(), bad)
        self.assertIn(
            bad,
            admin.locator(".admin-confirm p").text_content(),
        )
        self.assertFalse(admin.locator("#ov img,#ov em,#alist img,#alist em").count())
        self.assertFalse(admin.evaluate("!!window.injected"))
        self.no_overflow(admin)

    def test_admin_search_extension_balance_and_delayed_confirmation(self):
        p = self.open(ADMIN, size=(320, 568), scheme="dark")
        self.open_admin(p)
        with p.expect_response(lambda r: "/api/admin/users?q=" in r.url) as result:
            p.locator("#aq").fill("ёлКИНА")
        self.assertEqual([u["id"] for u in result.value.json()["users"]], [ALICE])
        p.wait_for_function("document.querySelectorAll('#alist [data-user]').length === 1")
        p.locator(f'#alist [data-user="{ALICE}"]').click()
        self.no_overflow(p)
        before = self.user(ALICE)["plus_until"]
        self.click_api(p, '[data-act=grant][data-v="7"]', "/api/admin/action")
        self.assertEqual(self.user(ALICE)["plus_until"], before + 7 * DAY)
        for value in ("12,8", "1e2", "-1", "1000001", "0", "12.5"):
            p.locator("#amt").fill(value)
            p.locator("[data-act=add]").click()
            self.contains(p, "#toast", "целое число")
        p.locator("#amt").fill("14")
        p.locator("[data-act=sub]").click()
        self.contains(p, "#toast", "меньше")
        self.assertFalse(p.evaluate("tgTest.confirms.length"))
        self.assertEqual(self.requests.count(("POST", "/api/admin/action")), 1)
        p.locator("#amt").fill("5")
        self.click_api(p, "[data-act=add]", "/api/admin/action")
        self.contains(p, "#ov .mut", "баланс 18")
        p.locator("#amt").fill("7")
        p.locator("[data-act=sub]").click()
        self.assertIn("7", p.evaluate("tgTest.confirms.at(-1)"))
        p.evaluate("tgTest.answer(false)")
        self.assertEqual(self.user(ALICE)["balance"], 18)
        p.locator("[data-act=sub]").click()
        with p.expect_response(self.origin + "/api/admin/action"):
            p.evaluate("tgTest.answer(true)")
        self.contains(p, "#ov .mut", "баланс 11")
        self.assertEqual(self.user(ALICE)["balance"], 11)
        p.locator("[data-act=revoke]").click()
        p.keyboard.press("Escape")
        p.locator("#aback").click()
        p.evaluate("tgTest.answer(true)")
        self.assertEqual(self.user(ALICE)["plus_until"], before + 7 * DAY)
        self.assertEqual(self.requests.count(("POST", "/api/admin/action")), 3)
        self.assert_admin_cleared(p)

    def assert_admin_cleared(self, p):
        p.locator("#adm.on").wait_for(state="hidden")
        self.assertTrue(p.evaluate("AT === null"))
        self.assertEqual(p.locator("#aq").input_value(), "")
        for selector in (
            "#alist",
            "#astats",
            "#storage-card",
            "#amusic",
            "#abackuplist",
        ):
            self.assertEqual(p.locator(selector).text_content(), "", selector)

    def test_admin_without_native_confirm_can_cancel_or_confirm(self):
        p = self.open(ADMIN, size=(1280, 820), sdk="delete Telegram.WebApp.showConfirm")
        self.open_admin(p)
        p.locator(f'[data-user="{ALICE}"]').click()
        p.locator("[data-act=revoke]").click()
        p.locator("#admin-cancel").click()
        self.assertGreater(self.user(ALICE)["plus_until"], 0)
        self.assertNotIn(("POST", "/api/admin/action"), self.requests)
        p.locator("[data-act=revoke]").click()
        self.click_api(p, "#admin-confirm", "/api/admin/action")
        self.contains(p, "#ov .mut", "Plus выключен")
        self.assertEqual(self.user(ALICE)["plus_until"], 0)
        self.assertEqual(self.requests.count(("POST", "/api/admin/action")), 1)
        self.no_overflow(p)

    def test_admin_backup_is_downloaded_and_not_left_on_screen(self):
        p = self.open(ADMIN, size=(320, 568))
        self.open_admin(p)
        self.assertTrue(
            p.locator(".storage-metrics span").evaluate_all(
                "labels=>labels.length===3 && labels.every(s=>s.scrollWidth<=s.clientWidth+1)"
            )
        )
        with p.expect_download() as downloaded:
            response = self.click_api(p, "[data-backup-create]", "/api/admin/backup/create")
        name = response.json()["name"]
        self.assertEqual(downloaded.value.suggested_filename, name)
        with zipfile.ZipFile(downloaded.value.path()) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("database.sqlite3", archive.namelist())
            self.assertIn("manifest.json", archive.namelist())
        self.assertIn(("GET", "/api/admin/backup"), self.requests)
        self.click_api(p, "[data-backups]", "/api/admin/backups")
        self.contains(p, "#abackuplist .backup-row", name)
        self.no_overflow(p)
        p.evaluate("tgTest.goBack()")
        self.assert_admin_cleared(p)
        self.assertNotIn(name, p.evaluate("JSON.stringify([localStorage,sessionStorage])"))

    def test_admin_session_expiry_removes_personal_data(self):
        p = self.open(ADMIN)
        self.open_admin(p)
        with patch.object(self.app, "validate_init_data", return_value=None):
            p.locator("#aq").fill("alice")
            self.contains(p, "#me .empty", "Сеанс завершён")
        self.assert_admin_cleared(p)
        self.assertFalse(p.locator("#me [data-admin]").count())
        self.assertNotIn("Алиса Ёлкина", p.locator("body").text_content())

    def test_network_loss_keeps_draft_but_lost_access_removes_it(self):
        p = self.open(path="/", size=(320, 568))
        p.locator("#open-reply").click()
        p.locator("#home-text").fill("Личный черновик")
        p.route(self.origin + "/api/me", lambda route: route.abort(), times=1)
        p.evaluate("ME.media_expires=0;document.dispatchEvent(new Event('visibilitychange'))")
        self.contains(p, "#me .notice", "Нет связи")
        self.assertEqual(p.locator("#home-text").input_value(), "Личный черновик")
        with self.db:
            self.db.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
        p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.contains(p, "#me .empty", "Нужен /start")
        self.assertFalse(p.locator("#home-text").count())
        self.assertTrue(p.locator("#history-pref").is_hidden())
        self.assertFalse(daruv_auto.auto_mode(self.db, ALICE)["delayed"])

    def test_rejected_auto_reply_save_closes_editor_and_discards_draft(self):
        p = self.open(path="/")
        p.locator("#open-reply").click()
        p.locator("#home-text").fill("Доступ отозван")
        with self.db:
            self.db.execute("DELETE FROM settings WHERE key=?", (access_key(ALICE),))
        self.click_api(p, "#home-save", "/api/auto", 403)
        self.contains(p, "#me .empty", "Нужен /start")
        self.assertFalse(p.locator("#home-text").count())
        self.assertFalse(daruv_auto.auto_mode(self.db, ALICE)["delayed"])

    def test_expired_session_hides_private_reply(self):
        daruv_auto.save_delayed_reply(self.db, ALICE, "Личный автоответ")
        p = self.open(path="/")
        p.locator("#open-reply").click()
        self.assertEqual(p.locator("#home-text").input_value(), "Личный автоответ")
        # Simulate the periodic profile refresh after Telegram initData expires.
        with patch.object(self.app, "validate_init_data", return_value=None):
            p.evaluate("ME.media_expires=0;document.dispatchEvent(new Event('visibilitychange'))")
            self.contains(p, "#me .empty", "Сеанс завершён")
        self.assertFalse(p.locator("#home-text").count())
        self.assertNotIn("Личный автоответ", p.locator("body").text_content())


if __name__ == "__main__":
    unittest.main()
