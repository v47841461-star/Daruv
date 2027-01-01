"""Offline browser checks for the creator dashboard and manual payout flow.

Run with python tests/test_partners_ui.py. The HTTP server, signed test launches
and SQLite data are local. No message, real payment or external request is sent.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __package__:
    from .test_backend_http import ADMIN, ALICE, BOB, launch, load_test_server
else:
    from test_backend_http import ADMIN, ALICE, BOB, launch, load_test_server

import daruv_partners as partners

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipIf(
    sync_playwright is None or shutil.which("chromium") is None, "Requires Playwright and Chromium"
)
class PartnerDashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.app = load_test_server(Path(temp.name))
        for name in ("_queue_promo_notice", "urlopen"):
            mock = patch.object(cls.app, name)
            cls.addClassCleanup(mock.stop)
            setattr(cls, name, mock.start())
        cls.server = cls.app.start_background_server("127.0.0.1", 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        # The API builds referral URLs at request time. Keep that setting in
        # sync with the synthetic name baked into this local server's HTML.
        self.enterContext(patch.dict(os.environ, {"BOT_USERNAME": self.app.BOT_USERNAME}))
        self.db = self.app.db_connect()
        self.addCleanup(self.db.close)
        self.errors = []
        self.api = []
        self.urlopen.reset_mock()
        with self.db as db:
            for table in (
                "promo_clips",
                "promo_cash",
                "promo_audit",
                "promo_authors",
                "promo_traffic",
                "promo_credits",
                "promo_weeks",
                "users",
            ):
                db.execute(f"DELETE FROM {table}")
            db.executemany(
                "INSERT INTO users(user_id,username) VALUES (?,?)", [(ALICE, "demo"), (BOB, "other")]
            )

    def tearDown(self):
        self.urlopen.assert_not_called()
        self.assertEqual(self.errors, [])

    def open_page(
        self, uid=ALICE, path="/partners", *, session=False, system="light", telegram=None, preference=None
    ):
        token = launch(uid) if uid else ""
        page = self.browser.new_page(
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
            color_scheme=system,
            viewport={"width": 390, "height": 844},
        )
        self.addCleanup(page.close)
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: self.errors.append(str(error)))

        def offline(route):
            req = route.request
            if not req.url.startswith(self.origin + "/"):
                if req.url != "https://telegram.org/js/telegram-web-app.js":
                    self.errors.append(f"Unexpected network request: {req.url}")
                return route.abort()
            if req.url.startswith(self.origin + "/api/"):
                self.api.append((req.method, req.url))
                if not token or req.headers.get("x-init") != token or token in req.url:
                    self.errors.append("Missing or misplaced credentials")
            route.continue_()

        page.route("**/*", offline)
        page.add_init_script(
            """
            Object.defineProperty(navigator, 'clipboard', {value:{
              writeText: async text => window.copied = text
            }});
            window.chromeColors = {};
            window.Telegram = {WebApp:{
              onEvent(type,callback) { if (type === 'themeChanged') window.themeChanged = callback; },
              setHeaderColor(value) { window.chromeColors.header = value; },
              setBackgroundColor(value) { window.chromeColors.background = value; },
              setBottomBarColor(value) { window.chromeColors.bottom = value; },
              ready(){},expand(){},BackButton:{show(){},onClick(f){window.pressBack = f}}
            }};
        """
            + ("sessionStorage.setItem('daruv-init'," if session else "window.Telegram.WebApp.initData=(")
            + json.dumps(token)
            + ");window.Telegram.WebApp.colorScheme="
            + json.dumps(telegram)
            + ";"
            + ("localStorage.setItem('daruv:theme'," + json.dumps(preference) + ");" if preference else "")
        )
        page.goto(self.origin + path, wait_until="domcontentloaded")
        self.ready(page)
        return page

    def ready(self, page):
        page.wait_for_selector("#reload[aria-busy=false]", state="attached")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def tab(self, page, name):
        page.locator(f".dock [data-page='{name}']").click()
        page.locator(f"#{name}").wait_for()
        self.ready(page)

    def reload(self, page):
        with page.expect_response(self.origin + "/api/partners"):
            page.locator("#reload").click()
        self.ready(page)

    def post(self, page, selector="#apply", status=200):
        with page.expect_response(lambda response: response.request.method == "POST") as result:
            page.locator(selector).click()
        self.ready(page)
        self.assertEqual(result.value.status, status)
        return result.value.request.post_data_json

    def snapshot(self, uid=ALICE):
        return partners.dashboard(self.db, uid, ADMIN)

    def publish(self, number=1, uid=ALICE):
        partners.act(
            self.db,
            {"id": uid},
            ADMIN,
            {
                "op": "submit",
                "banner": 1,
                "url": f"https://youtu.be/{number:011d}",
                "terms": 2,
                "rules": True,
            },
        )
        return self.snapshot(uid)["clips"][0]

    def verify(self, clip, views):
        partners.act(
            self.db,
            {"id": ADMIN},
            ADMIN,
            {
                "op": "verify",
                "id": clip["id"],
                "revision": clip["revision"],
                "views": views,
            },
        )

    def test_guest_banner_timing_and_offline_tools(self):
        page = self.open_page(None, "/partners?rules")
        self.assertTrue(page.locator("#rules").is_visible())
        page.evaluate("window.pressBack()")
        self.assertTrue(page.locator("#heroAction a").get_attribute("href").endswith("start=partner"))
        self.assertTrue(page.locator("#personal").is_hidden())
        self.assertTrue(page.locator("#team").is_hidden())
        page.locator("#banners summary").click()
        self.assertEqual(page.locator("#files a").count(), 5)
        with page.expect_download() as download:
            page.locator("#files a").first.click()
        self.assertEqual(download.value.suggested_filename, "Daruv-1.mp4")
        self.assertGreater(download.value.path().stat().st_size, 1_000)
        page.locator("#clock summary").click()
        for mins, secs, expected in (
            (1, 5, "00:27 – 00:33"),
            (1, 6, "00:27 – 00:33\n01:00 – 01:06"),
            (0, 7, "00:00,5 – 00:06,5"),
            (0, 5, ""),
            (90, 1, ""),
        ):
            page.locator("#minutes").fill(str(mins))
            page.locator("#seconds").fill(str(secs))
            self.assertEqual(page.locator("#timecodes").text_content(), expected)
            self.assertEqual(page.locator("#copyTime").is_visible(), bool(expected))
        page.locator("#seconds").fill("0")
        self.assertEqual(len(page.locator("#timecodes").text_content().splitlines()), 90)
        page.locator("#copyTime").click()
        self.assertEqual(page.evaluate("window.copied"), page.locator("#timecodes").text_content())
        page.locator("#chat-examples summary").click()
        buttons = page.locator("#chat-examples [data-copy]")
        self.assertEqual(buttons.count(), 2)
        buttons.first.click()
        self.assertEqual(page.evaluate("window.copied"), ".layout Ghbdtn!")
        self.assertEqual(self.api, [])

    def test_chat_examples_copy_by_keyboard_in_both_themes_without_sending(self):
        page = self.open_page(None)
        page.set_viewport_size({"width": 320, "height": 568})
        page.locator("#chat-examples summary").press("Enter")
        page.wait_for_function("""() =>
            document.querySelector('#chat-examples button:last-child').getBoundingClientRect().bottom <=
            document.querySelector('.dock').getBoundingClientRect().top""")
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            self.assert_theme(page, theme)
            self.assert_contrast(page, "#chat-examples .copy-label")
            self.assert_contrast(page, "#chat-examples code")
            for command in (".layout Ghbdtn!", ".обнять Я рядом"):
                button = page.get_by_role("button", name="Скопировать " + command)
                self.assertEqual(button.locator("code").inner_text(), command)
                self.assertGreaterEqual(button.bounding_box()["height"], 44)
                button.press("Enter")
                self.assertEqual(page.evaluate("window.copied"), command)
                self.assertEqual(page.locator("#notice").inner_text(), "Команда скопирована")
            self.ready(page)
        self.assertEqual(self.api, [])

    def test_copying_chat_example_keeps_partner_link_and_returns_to_home(self):
        page = self.open_page()
        page.locator("#chat-examples summary").click()
        page.locator("#chat-examples button").last.click()
        self.assertEqual(page.evaluate("window.copied"), ".обнять Я рядом")
        page.locator("#personal").click()
        self.assertEqual(page.evaluate("window.copied"), self.snapshot()["url"])
        self.assertFalse(any(method == "POST" for method, _ in self.api))
        # Keep the home page inert. Only its origin, path and handoff are relevant here.
        page.route(self.origin + "/", lambda r: r.fulfill(content_type="text/html", body="<title>Daruv</title>"))
        page.evaluate("window.pressBack()")
        page.wait_for_url(self.origin + "/")
        self.assertEqual(page.url, self.origin + "/")
        self.assertTrue(page.evaluate("sessionStorage.getItem('daruv-init')===window.Telegram.WebApp.initData"))

    def test_command_can_be_copied_manually_when_clipboard_is_unavailable(self):
        page = self.open_page()
        page.evaluate("""() => {
            navigator.clipboard.writeText = async () => { throw Error('denied') };
            document.execCommand = () => false;
            window.prompt = (title, text) => { window.manual = text; return null };
        }""")
        page.locator("#chat-examples summary").click()
        page.get_by_role("button", name="Скопировать .обнять Я рядом").click()
        self.assertEqual(page.evaluate("window.manual"), ".обнять Я рядом")
        self.assertTrue(page.locator("#notice").is_hidden())
        self.assertFalse(any(method == "POST" for method, _ in self.api))

    def test_mobile_author_can_correct_rejected_clip_without_duplicating_it(self):
        author = self.open_page(telegram="dark")
        author.set_viewport_size({"width": 320, "height": 568})
        referral = self.snapshot()["url"]
        self.assertTrue(referral.startswith(f"https://t.me/{self.app.BOT_USERNAME}?start=da_"))
        author.locator("#personal").click()
        self.assertEqual(author.evaluate("window.copied"), referral)
        author.locator("#heroAction button").click()
        author.locator("#url").fill("https://www.tiktok.com/@demo")
        author.locator("#banner").select_option("2")
        author.locator("#agree").check()
        self.post(author, "#submitAction button", 400)
        self.assertIn("/video/", author.locator("#submitProblem").inner_text())
        self.assertEqual(self.snapshot()["clips"], [])
        path = "/@demo/video/0123456789012345678"
        author.locator("#url").fill("https://www.tiktok.com" + path + "?source=example")
        author.locator("#agree").check()
        self.post(author, "#submitAction button")
        clip = self.snapshot()["clips"][0]
        self.assertEqual(clip["url"], "https://tiktok.com" + path)
        admin = self.open_page(ADMIN)
        admin.locator("#team").click()
        self.assertIn(referral, admin.locator("#pending").inner_text())
        admin.locator("[data-op=decline]").click()
        reason = "Уточни номер баннера"
        admin.locator("#reason").fill(reason)
        self.post(admin)
        self.reload(author)
        self.assertIn(reason, author.locator("#videos").inner_text())
        author.get_by_role("button", name="Исправить и подать снова").click()
        self.assertEqual(author.locator("#url").input_value(), clip["url"])
        self.assertEqual(author.locator("#banner").input_value(), "2")
        self.assertFalse(author.locator("#agree").is_checked())
        author.locator("#banner").select_option("4")
        author.locator("#agree").check()
        self.post(author, "#submitAction button")
        (updated,) = self.snapshot()["clips"]
        self.assertEqual((updated["id"], updated["state"], updated["banner"]), (clip["id"], "pending", 4))
        self.assertNotIn(reason, author.locator("#videos").inner_text())

    def test_publication_review_returned_withdrawal_and_second_request(self):
        author = self.open_page(session=True)
        self.assertIsNone(author.evaluate("sessionStorage.getItem('daruv-init')"))
        author.locator("#personal").click()
        self.assertEqual(author.evaluate("window.copied"), self.snapshot()["url"])
        author.locator("#heroAction button").click()
        author.locator("#url").fill("https://youtu.be.example.invalid/path")
        author.locator("#banner").select_option("3")
        author.locator("#agree").check()
        author.locator("#submitAction button").click()
        self.assertIn("HTTPS", author.locator("#submitProblem").text_content())
        self.assertFalse(self.snapshot()["clips"])
        video = "https://youtu.be/01234567890"
        author.locator("#url").fill(video)
        self.assertFalse(author.locator("#agree").is_checked())
        author.locator("#clipForm [data-page=rules]").click()
        self.assertTrue(author.locator("#rules").is_visible())
        author.evaluate("window.pressBack()")
        self.assertEqual(author.locator("#url").input_value(), video)
        author.locator("#agree").check()
        self.assertEqual(
            self.post(author, "#submitAction button"),
            {"op": "submit", "url": video, "banner": 3, "terms": 2, "rules": True},
        )
        self.assertIn("На проверке", author.locator("#videos").inner_text())
        admin = self.open_page(ADMIN)
        admin.locator("#team").click()
        admin.locator("[data-op=verify]").click()
        admin.locator("#count").fill("10000")
        self.assertEqual(self.post(admin), {"op": "verify", "id": 1, "revision": 0, "views": 10000})
        self.reload(author)
        self.tab(author, "cash")
        for revision in (0, 1):
            author.locator("[data-op=withdraw]").click()
            self.assertEqual(
                self.post(author),
                {"op": "withdraw", "version": 5000, "amount": 5000, "cash_revision": revision},
            )
            self.assertTrue(author.locator("[data-op=withdraw]").is_hidden())
            self.reload(admin)
            if not revision:
                admin.locator("[data-op=return]").click()
                admin.locator("#reason").fill("Уточните данные получателя")
                self.assertEqual(self.post(admin)["op"], "return")
            else:
                admin.locator("[data-op=paid]").click()
                admin.locator("#apply").click()
                self.assertTrue(admin.locator("#modal").is_visible())
                self.assertEqual(self.snapshot()["held"], 5000)
                admin.locator("#sent").check()
                self.assertEqual(self.post(admin), {"op": "paid", "id": 2, "amount": 5000, "confirmed": True})
            self.reload(author)
        self.assertEqual(self.snapshot()["paid"], 5000)
        self.assertEqual(self.snapshot()["available"], 0)
        self.assertIn("Уточните данные", author.locator("#payments").inner_text())
        self.assertEqual(sum(method == "POST" for method, _ in self.api), 6)

    def test_recheck_partial_credit_and_weekly_stop(self):
        clip = self.publish()
        self.verify(clip, 39_400)
        with self.db:
            self.db.execute("UPDATE promo_clips SET submitted=submitted-86401")
        author = self.open_page()
        self.tab(author, "clips")
        author.locator("[data-op=renew]").click()
        self.assertEqual(self.post(author), {"op": "renew", "id": 1, "revision": 1})
        admin = self.open_page(ADMIN)
        admin.locator("#team").click()
        admin.locator("[data-op=verify]").click()
        admin.locator("#count").fill("40400")
        self.assertIn("Сверх фонда 400", admin.locator("#field").inner_text())
        admin.locator("#apply").click()
        self.assertTrue(admin.locator("#modal").is_visible())
        self.assertEqual(self.snapshot()["remaining"], 600)
        admin.locator("#partial").check()
        self.assertEqual(self.post(admin)["views"], 40_400)
        self.reload(author)
        self.assertEqual(self.snapshot()["eligible"], 40_000)
        self.assertIn("Остальные не оплачиваются", author.locator("#videos .reason").inner_text())
        author.locator("#clipAction button").click()
        self.assertTrue(author.locator("#clipForm").is_hidden())
        self.assertIn("МСК", author.locator("#quota").inner_text())
        self.tab(author, "cash")
        self.assertTrue(author.locator("[data-op=withdraw]").is_visible())

    def test_malicious_text_rendered_inert_and_revoked_session_clears_data(self):
        self.publish()
        bad = '<img src=x onerror="window.injected=true">'
        with self.db:
            self.db.execute("UPDATE users SET username=? WHERE user_id=?", (bad, ALICE))
            self.db.execute("UPDATE promo_clips SET url=?,handle=?", ("javascript:alert(1)", bad))
        page = self.open_page(ADMIN)
        page.locator("#team").click()
        page.locator("#statistics summary").click()
        page.locator("#authors .card").first.wait_for()
        self.assertIn(bad, page.locator("#authors").inner_text())
        self.assertEqual(page.locator("#admin img,#pending a").count(), 0)
        page.locator("[data-op=decline]").click()
        page.locator("#reason").fill(bad)
        self.post(page)
        author = self.open_page()
        self.tab(author, "clips")
        self.assertIn(bad, author.locator("#videos").inner_text())
        self.assertEqual(author.locator("#videos img, #videos a").count(), 0)
        for client in (page, author):
            self.assertFalse(client.evaluate("Boolean(window.injected)"))
            client.route("**/api/partners", lambda route: route.fulfill(status=401, body=""))
            self.reload(client)
            self.assertTrue(client.locator("#team").is_hidden())
            self.assertTrue(client.locator("#personal").is_hidden())
            self.assertNotIn(bad, client.locator("body").text_content())
            self.assertIn("Сеанс завершён", client.locator("#access").inner_text())

    def test_uncertain_payout_does_not_repeat_a_committed_action(self):
        self.verify(self.publish(), 10000)
        page = self.open_page()
        self.tab(page, "cash")
        page.locator("[data-op=withdraw]").click()
        page.evaluate("window.pressBack()")
        self.assertTrue(page.locator("#modal").is_hidden())
        self.assertEqual(self.snapshot()["held"], 0)
        page.locator("[data-op=withdraw]").click()

        # Simulate a dropped response after the server processed the request.
        # The browser must not submit again until the user can check the history.
        def lose_response(route):
            response = route.fetch()
            self.assertEqual(response.status, 200)
            route.abort()

        page.route("**/api/partners", lose_response, times=1)
        page.locator("#apply").click()
        page.locator("#access").wait_for()
        self.assertIn("перед повтором", page.locator("#access").inner_text())
        self.assertTrue(page.locator("[data-op=withdraw]").is_hidden())
        self.assertEqual(self.snapshot()["held"], 5000)
        self.reload(page)
        self.assertIn("На проверке", page.locator("#payments").inner_text())
        self.assertEqual(len(self.snapshot()["cash"]), 1)

    def test_daily_quota_disables_all_submissions_and_uses_server_time(self):
        for i in range(1, 16):
            self.publish(i)
        page = self.open_page()
        page.locator("#heroAction button").click()
        self.assertTrue(page.locator("#clipForm").is_hidden())
        self.assertIn("15 заявок", page.locator("#quota").text_content())
        self.assertIn("МСК", page.locator("#quota").text_content())
        with self.db:
            self.db.execute("UPDATE promo_audit SET stamp=stamp-86401 WHERE id=1")
        self.reload(page)
        self.assertTrue(page.locator("#clipForm").is_visible())
        self.assertIn("1 из 15", page.locator("#quota").text_content())

    def test_changed_balance_requires_new_confirmation(self):
        self.verify(self.publish(), 10000)
        page = self.open_page()
        self.tab(page, "cash")
        page.locator("[data-op=withdraw]").click()
        self.verify(self.publish(2), 4000)
        self.post(page, status=400)
        self.assertIn("Баланс изменился", page.locator("#access").inner_text())
        self.assertTrue(page.locator("[data-op=withdraw]").is_hidden())
        self.assertFalse(self.snapshot()["cash"])
        self.reload(page)
        page.locator("[data-op=withdraw]").click()
        self.assertIn("70 ₽", page.locator("#desc").inner_text())
        self.assertEqual(self.post(page)["amount"], 7000)

    def assert_theme(self, page, expected):
        page.wait_for_function("mode => document.documentElement.dataset.theme === mode", arg=expected)
        color = "#09090c" if expected == "dark" else "#fff4fa"
        self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).colorScheme"), expected)
        self.assertEqual(page.locator('meta[name="theme-color"]').get_attribute("content"), color)
        self.assertEqual(
            page.evaluate("window.chromeColors"), {"header": color, "background": color, "bottom": color}
        )

    def assert_contrast(self, page, selector):
        # Check text against solid backgrounds and both stops of button/dialog
        # gradients. Composite translucent stops over the root surface.
        ratios = page.locator(selector).first.evaluate(r"""node => {
          const css = getComputedStyle(node);
          const numbers = s => s.match(/[\d.]+/g).map(Number);
          const paper = numbers(getComputedStyle(document.documentElement).backgroundColor);
          function luminance(color) {
            const linear = color.slice(0,3).map((v,i) => {
              const alpha = color[3] ?? 1;
              const channel = (alpha * v + (1 - alpha) * paper[i]) / 255;
              return channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4;
            });
            return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2];
          }
          const ink = luminance(numbers(css.color));
          const stops = css.backgroundImage.match(/rgba?\([^)]+\)/g) || [css.backgroundColor];
          return stops.map(stop => {
            const backing = luminance(numbers(stop));
            return (Math.max(backing,ink) + .05) / (Math.min(backing,ink) + .05);
          });
        }""")
        self.assertGreaterEqual(min(ratios), 4.5, selector)

    def test_public_page_follows_system_and_profile_override(self):
        page = self.open_page(None, system="dark", telegram="light")
        self.assert_theme(page, "dark")  # no signed Telegram launch
        self.assert_contrast(page, "#heroAction .primary")
        page.emulate_media(color_scheme="light")
        self.assert_theme(page, "light")
        self.assert_contrast(page, "#heroAction .primary")
        page.evaluate("""() => {
          localStorage.setItem('daruv:theme','dark');
          dispatchEvent(new Event('pageshow'));
        }""")
        self.assert_theme(page, "dark")
        page.evaluate("""() => {
          localStorage.setItem('daruv:theme','light');
          dispatchEvent(new StorageEvent('storage',{key:'daruv:theme'}));
        }""")
        page.emulate_media(color_scheme="dark")
        self.assert_theme(page, "light")
        page.evaluate("""() => {
          localStorage.setItem('daruv:theme','auto');
          dispatchEvent(new StorageEvent('storage',{key:'daruv:theme'}));
        }""")
        self.assert_theme(page, "dark")
        self.assertEqual(self.api, [])

    def test_telegram_auto_and_manual_themes_keep_unsent_forms(self):
        page = self.open_page(telegram="dark", system="light", preference="auto")
        self.assert_theme(page, "dark")
        page.locator("#heroAction button").click()
        page.locator("#url").fill("https://youtu.be/01234567890")
        page.locator("#banner").select_option("2")
        for selector in ("#url", "#banner", "#submitAction .primary"):
            self.assert_contrast(page, selector)
        page.evaluate("Telegram.WebApp.colorScheme='light'; window.themeChanged()")
        self.assert_theme(page, "light")
        page.emulate_media(color_scheme="dark")
        self.assert_theme(page, "light")
        page.evaluate("localStorage.setItem('daruv:theme','dark'); window.themeChanged()")
        self.assert_theme(page, "dark")
        self.assertEqual(page.locator("#url").input_value(), "https://youtu.be/01234567890")
        self.assertEqual(page.locator("#banner").input_value(), "2")
        self.assertEqual(len(self.api), 1)
        manual = self.open_page(telegram="dark", system="dark", preference="light")
        self.assert_theme(manual, "light")

    def test_dark_admin_dialog_and_status_contrast(self):
        self.publish()
        page = self.open_page(ADMIN, telegram="light", system="light", preference="dark")
        self.assert_theme(page, "dark")
        page.locator("#team").click()
        page.locator("#statistics summary").click()
        self.assert_contrast(page, "#lookup")
        self.assert_contrast(page, "#pending .status")
        page.locator("[data-op=verify]").click()
        for selector in ("#modal", "#count", "#apply", "#cancel"):
            self.assert_contrast(page, selector)
        page.locator("#count").fill("12345")
        page.evaluate("Telegram.WebApp.colorScheme='light'; window.themeChanged()")
        self.assert_theme(page, "dark")
        self.assertEqual(page.locator("#count").input_value(), "12345")
        page.locator("#cancel").click()
        self.assertEqual(self.snapshot()["views"], 0)

    def test_telegram_bridge_receives_only_public_download_links(self):
        # Localhost serves the page above. This extra test needs a secure URL
        # for Telegram's downloadFile, so fulfill even the document in memory.
        page = self.browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
        self.addCleanup(page.close)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.set_default_timeout(10_000)
        page.route("**/*", lambda route: route.abort())
        page.route(
            "https://test.invalid/partners?banners",
            lambda route: route.fulfill(content_type="text/html", body=self.app.PARTNER_BYTES),
        )
        page.add_init_script("""
            window.Telegram = {WebApp:{
              isVersionAtLeast: version => version === '8.0',
              downloadFile: value => window.lastFile = value,
              openTelegramLink: value => window.lastLink = value
            }};
        """)
        page.goto("https://test.invalid/partners?banners")
        self.ready(page)
        page.locator("#files a").last.click()
        self.assertEqual(
            page.evaluate("window.lastFile"),
            {"url": "https://test.invalid/Daruv-5.mp4", "file_name": "Daruv-5.mp4"},
        )
        page.locator("#heroAction a").click()
        self.assertEqual(
            page.evaluate("window.lastLink"), f"https://t.me/{self.app.BOT_USERNAME}?start=partner"
        )
        self.assertEqual(page.url, "https://test.invalid/partners?banners")

    def test_history_pages_and_mobile_layout(self):
        now = int(time.time())
        with self.db:
            self.db.executemany(
                "INSERT INTO promo_clips(id,owner,url,clip,banner,submitted) VALUES (?,?,?,?,1,?)",
                ((i, ALICE, f"https://youtu.be/{i:011d}", f"yt:{i:011d}", now) for i in range(1, 102)),
            )
            self.db.execute("INSERT INTO promo_credits SELECT id,0,0 FROM promo_clips")
            self.db.executemany(
                "INSERT INTO promo_cash(owner,amount,requested,state) VALUES (?,5000,?,'returned')",
                ((ALICE, now) for _ in range(101)),
            )
        page = self.open_page()
        for width, height in ((320, 568), (360, 780), (415, 896), (768, 1024), (1280, 720)):
            page.set_viewport_size({"width": width, "height": height})
            for section in ("overview", "clips", "cash", "rules"):
                self.tab(page, section)
                for box in page.locator(".dock button").all():
                    self.assertGreaterEqual(box.bounding_box()["width"], 44)
        for section, target in (("clips", "#videos"), ("cash", "#payments")):
            self.tab(page, section)
            self.assertEqual(page.locator(target + " article").count(), 100)
            with page.expect_response(self.origin + f"/api/partners?{section}_before=2"):
                page.locator(target + " [data-lock=more]").click()
            self.ready(page)
            labels = page.locator(target + " h3").all_text_contents()
            self.assertEqual(len(labels), 101)
            self.assertEqual(len(set(labels)), 101)
            self.assertTrue(page.locator(target + " [data-lock=more]").is_hidden())
        self.assertFalse(any(method == "POST" for method, _ in self.api))


if __name__ == "__main__":
    unittest.main()
