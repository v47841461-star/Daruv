"""Public Mini App and Telegram widget. Exercise the actual inlined build with no external requests."""

import html
import random
import re
import shutil
import sys
import unittest
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import daruv_commands as commands
import daruv_preferences as prefs
import daruv_welcome as welcome
import miniappdaruv as app

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def clean(text):
    return (
        html.unescape(re.sub(r"<[^>]*>", "", text))
        .replace("\xa0", " ")
        .replace("\u202f", " ")
    )


@unittest.skipUnless(
    sync_playwright, "Install the development dependencies to test the Mini App"
)
class WebApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runner = sync_playwright().start()
        cls.addClassCleanup(runner.stop)
        cls.browser = runner.chromium.launch(executable_path=shutil.which("chromium"))
        cls.addClassCleanup(cls.browser.close)
        cls.markup = prefs.render_style_examples(app.MINI_APP_HTML)

    def setUp(self):
        self.errors = []
        self.network = []
        self.addCleanup(self.assertEqual, self.errors, [])

    def new(self, width=390, height=844, scheme="light", reduced=True):
        page = self.browser.new_page(
            viewport=dict(width=width, height=height),
            locale="ru-RU",
            color_scheme=scheme,
            reduced_motion="reduce" if reduced else "no-preference",
        )
        self.addCleanup(page.close)
        page.set_default_timeout(3900)
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        page.add_init_script("""Object.defineProperty(navigator,'clipboard',{value:{
            writeText:async text=>{window.copied=text}
        }});""")

        def stub(route):
            path = urlsplit(route.request.url).path
            if route.request.url == "http://localhost/":
                return route.fulfill(
                    content_type="text/html; charset=utf-8", body=self.markup
                )
            if path == "/hug.mp4":
                self.network.append(path)
                return route.fulfill(content_type="video/mp4", body=app.HUG_MP4)
            if path == "/props.webp":
                self.network.append(path)
                return route.fulfill(content_type="image/webp", body=app.PROPS_WEBP)
            if path in ("/mascot.webp", "/dice.webp"):
                self.network.append(path)
                return route.fulfill(
                    content_type="image/webp",
                    body=app.MASCOT_WEBP if "mascot" in path else app.DICE_WEBP,
                )
            if path.endswith("telegram-web-app.js"):
                return route.fulfill(content_type="text/javascript", body="/* Guest */")
            self.errors.append("Unexpected request " + path)
            route.abort()

        page.route("**/*", stub)
        page.goto("http://localhost/", wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        return page

    def open_tool(self, page, name):
        page.locator('[data-t="commands"]').click()
        page.locator("#q").fill("." + name)
        page.locator(".card:visible .command-open").filter(
            has=page.get_by_text("." + name, exact=True)
        ).first.click()
        page.locator('#ov [data-lab="' + name + '"]').click()

    def fits(self, page, css):
        boxes = page.locator(
            css
        ).evaluate_all("""els=>els.filter(e=>e.getClientRects().length&&
            e.scrollWidth>e.clientWidth+1).map(e=>[e.id,e.className,e.scrollWidth,e.clientWidth])""")
        self.assertEqual(boxes, [])

    def test_mobile_tablet_desktop_and_both_themes(self):
        for theme in ("light", "dark"):
            p = self.new(scheme=theme)
            self.assertEqual(p.locator("html").get_attribute("data-theme"), theme)
            for w, h in [
                (320, 568),
                (360, 700),
                (390, 844),
                (540, 720),
                (768, 1024),
                (844, 390),
                (1080, 760),
                (1440, 1000),
            ]:
                with self.subTest(width=w, theme=theme):
                    p.set_viewport_size(dict(width=w, height=h))
                    self.fits(
                        p,
                        "html,body,#p-home,.home-brand,.hello,.shortcuts,.tile,.creator,.hero-action,.tabs button",
                    )
                    self.assertTrue(p.locator("#tabs").is_visible())
                    self.assertTrue(p.locator("#wave").is_visible())
                    self.assertEqual(
                        p.locator("img").evaluate_all(
                            "els=>els.filter(e=>!e.naturalWidth).length"
                        ),
                        0,
                    )
                    for key in ["commands", "chats", "me", "home"]:
                        p.locator(f"[data-t={key}]").click()
                        self.fits(
                            p,
                            "html,body,#p-" + key + ",.catalog-head,#appearance button",
                        )
                        self.assertEqual(
                            p.locator("#tabs [aria-current=page]").get_attribute(
                                "data-t"
                            ),
                            key,
                        )
            p.close()
        self.assertFalse(self.network, "Reduced motion should not download animations")

    def test_practice_preview_matches_bot_and_changes_nothing_in_chats(self):
        for scheme, width, height in [("light", 320, 568), ("dark", 390, 844)]:
            with self.subTest(scheme=scheme):
                p = self.new(width, height, scheme)
                p.locator("[data-tour]").click()
                for draft in welcome.chat_examples()["drafts"]:
                    self.assertEqual(p.locator("#practice-in").inner_text(), welcome.INCOMING)
                    self.assertIn(draft["raw"], p.locator("#practice-note").inner_text())
                    for choice in ("cute", "funny"):
                        p.locator("[data-trial-style=" + choice + "]").click()
                        result = prefs.stylize(draft["raw"], choice)
                        self.assertEqual(p.locator("#practice-text").inner_text(), result)
                        p.locator("#practice-out").click()
                        self.assertEqual(p.evaluate("window.copied"), result)
                    p.locator("#practice-swap").click()
                p.locator("[data-trial-style=auto]").click()
                self.assertEqual(p.locator("#practice-in").inner_text(), welcome.AUTO_QUESTION)
                self.assertEqual(p.locator("#practice-text").inner_text(), welcome.AUTO)
                self.assertFalse(p.locator(".sheet").evaluate("el=>el.scrollWidth>el.clientWidth+1"))
                self.assertEqual(p.locator(".practice-choices [aria-pressed=true]").count(), 1)
                p.locator("#practice-apply").click()
                self.assertTrue(p.locator(".steps").is_visible())
                p.keyboard.press("Escape")
                self.assertTrue(p.locator("[data-tour]").evaluate("el=>el===document.activeElement"))
                self.assertEqual(self.network, [])

    def test_tour_navigation_guide_back_and_focus(self):
        p = self.new()
        p.locator("[data-tour]").click()
        p.locator("#more-demos").click()
        for example in (".layout Ghbdtn!", ".split 1500 4 10", ".quiz эмодзи"):
            self.assertEqual(
                p.locator(".tour-bubbles .demo-request").inner_text(), example
            )
            p.locator(".tour-actions [data-c]").click()
            self.assertEqual(p.evaluate("window.copied"), example)
            p.locator("#tour-next").click()
        self.assertTrue(p.locator("#p-commands").is_visible())
        p.locator(".command-tip [data-guide]").click()
        self.assertEqual(p.locator("#ov .steps section").count(), 3)
        p.keyboard.press("Escape")
        self.assertFalse(p.locator(".sheet").count())
        self.assertTrue(
            p.locator(".command-tip [data-guide]").evaluate(
                "e=>e===document.activeElement"
            )
        )
        p.locator("[data-t=home]").click()
        p.locator("[data-lab=quiz]").click()
        q = p.locator(".riddle").inner_text()
        p.locator("#answer").click()
        self.assertNotEqual(
            p.locator(".answer.revealed").inner_text(), "Показать ответ"
        )
        p.locator("#ov [data-lab=quiz]").click()
        self.assertNotEqual(q, p.locator(".riddle").inner_text())

    def test_share_preview_uses_the_seen_result_and_drops_stale_responses(self):
        p = self.new()
        p.evaluate("""() => {
            window.requests=[];window.presented=[];
            tg={isVersionAtLeast:()=>true,shareMessage:(id,done)=>{presented.push(id);done(false)}};
            INIT='test';ME={id:123};
            post=(path,body)=>new Promise(resolve=>{requests.push({path,body});window.finish=resolve});
        }""")
        p.locator("[data-lab=pick]").click()
        p.locator("#laboratory button").click()
        chosen = p.locator("#lab-out").inner_text()
        self.assertIn(chosen, ["Пицца", "суши"])
        self.assertEqual(p.evaluate("requests"), [])
        p.locator("#lab-share").click()
        self.assertEqual(p.evaluate("requests"), [
            {"path": "/api/prepare", "body": {"kind": "pick", "text": chosen}}
        ])
        self.assertTrue(p.locator("#lab-share").is_disabled())
        p.evaluate("finish({id:'selected'})")
        self.assertEqual(p.evaluate("presented"), ["selected"])
        p.locator("#ov [data-close]").click()
        p.locator("[data-lab=split]").click()
        p.locator("#lab-share").click()
        p.locator("#lab-amount").fill("4567")
        p.evaluate("finish({id:'old'})")
        self.assertEqual(p.evaluate("presented"), ["selected"])
        p.locator("#lab-share").click()
        p.locator("#ov [data-close]").click()
        p.evaluate("finish({id:'closed'})")
        self.assertEqual(p.evaluate("presented"), ["selected"])
        p.locator("[data-lab=hug]").click()
        p.locator("#lab-caption").fill("С тобой <3")
        p.locator("#hug-send").click()
        self.assertEqual(p.evaluate("requests.at(-1).body"), {"kind":"hug", "text":"С тобой <3"})
        p.evaluate("finish({id:'hug'})")
        self.assertEqual(p.evaluate("presented"), ["selected", "hug"])

    def test_hug_player_loads_on_demand_and_copies_without_sending(self):
        p = self.new(width=320, height=610, scheme="dark")
        p.locator("[data-lab=hug]").click()
        self.assertTrue(p.locator("#hug-video").evaluate("v=>v.paused && v.muted && v.playsInline"))
        self.assertNotIn("/hug.mp4", self.network)
        self.assertTrue(p.locator("#hug-send").is_hidden())
        p.locator("#hug-copy").click()
        p.wait_for_function("window.copied === '.hug'")
        text = "<b>Я рядом!</b>"
        p.locator("#lab-caption").fill("  " + text)
        p.locator("#hug-copy").click()
        self.assertEqual(p.evaluate("window.copied"), ".hug " + text)
        self.assertEqual(p.locator("#ov b").count(), 0)
        p.locator("#hug-play").click()
        p.wait_for_function("document.querySelector('#hug-video').currentTime > 0")
        self.assertIn("/hug.mp4", self.network)
        p.locator("#hug-play").click()
        self.assertTrue(p.locator("#hug-video").evaluate("v=>v.paused"))
        p.locator("#ov [data-close]").click()
        self.assertFalse(p.locator("video").count())

    def test_catalog_search_favorites_and_escaping(self):
        p = self.new()
        p.locator("[data-t=commands]").click()
        names = p.evaluate("items.map(it=>it.name)")
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), 60)
        self.assertIn(".photo", names)
        self.assertIn(".spam", names)
        self.assertIn(".dl", names)
        self.assertNotRegex(p.locator("body").inner_text().lower(), r"vpn|впн")
        self.assertNotRegex(" ".join(p.locator("a[href]").evaluate_all("els=>els.map(e=>e.href)")).lower(), r"vpn|впн|vote")
        for phrase,target in (("Как разделить счёт с друзьями?", ".split"), ("e;by", ".split"),
                              ("СКИНУТЬСЯ", ".split"), ("тик ток скачать", ".dl"),
                              ("Случайный выбор", ".pick"), ("битый текст", ".layout"),
                              ("какое время в Токио?", ".time"), ("часовые пояса", ".meet"), ("сердце", ".hug")):
            p.locator("#q").fill(phrase)
            self.assertIn(target,p.locator(".card:visible .cn").all_inner_texts())
        p.locator("#q").fill("СЧЕТ ЧАЕВ")
        self.assertIn(".split", p.locator(".card:visible .cn").all_inner_texts())
        p.locator(".card:visible .command-open").first.click()
        p.locator(".pin").click()
        p.locator(".sheet .example").first.click()
        self.assertTrue(p.evaluate("window.copied").startswith(".split"))
        p.keyboard.press("Escape")
        p.locator("#clear-search").click()
        p.locator("[data-cat=saved]").click()
        self.assertEqual(p.locator(".card:visible .cn").all_inner_texts(), [".split"])
        p.reload(wait_until="networkidle")
        p.locator("#pins button").click()
        self.assertEqual(p.locator(".pin").get_attribute("aria-pressed"), "true")
        p.locator(".pin").click()
        p.keyboard.press("Escape")
        self.assertTrue(p.locator("#pinned").is_hidden())
        p.locator("[data-t=commands]").click()
        p.locator("#q").fill(".photo")
        p.locator("[data-switch]").click()
        self.assertEqual(p.locator(".card:visible .cn").all_inner_texts(), [".photo"])
        p.locator("#q").fill("<img src=x onerror=alert(1)>")
        self.assertEqual(p.locator("#missing img").count(), 0)
        self.assertTrue(p.locator("#missing").is_visible())

    def test_every_example_sheet_and_style_art(self):
        p = self.new(320, 600, scheme="dark")
        issues = p.evaluate("""()=>{
          const issues=[];
          for (const it of items){
            describeCommand(it.i);
            const el=document.querySelector('.sheet'),samples=el.querySelectorAll('.example');
            if(!samples.length||!el.querySelector('h3').textContent.includes(it.name)
             ||Array.from(samples).some(n=>!n.dataset.c)
             ||el.scrollWidth>el.clientWidth+1||el.textContent.includes('undefined'))issues.push(it.name);
          }
          closeSheet();return issues
        }""")
        self.assertEqual(issues, [])
        p.locator(".tile[data-style-open]").click()
        self.assertEqual(p.locator(".style-art").count(), 12)
        self.assertTrue(
            p.locator(".style-art").first.evaluate(
                "e=>getComputedStyle(e).backgroundImage.startsWith('url(\"data:image/webp')"
            )
        )
        self.fits(p, ".sheet,.style-choice")
        p.locator(".style-choice").nth(2).click()
        self.assertIn("Telegram", p.locator("#toast").inner_text())

    def test_split_tips_rounding_and_command_parity(self):
        p = self.new()
        p.locator("[data-lab=split]").click()
        self.assertIn("412,50", p.locator("#lab-out").inner_text())
        rng = random.Random(606)
        inputs = [
            ("1,25", "02", "29,20"),
            ("1", "100", "3"),
            ("0,01", "3", "0"),
            ("1 201,01", "3", "2.1"),
        ]
        inputs.extend(
            (
                str(Decimal(rng.randrange(1, 10**9)) / 100),
                str(rng.randint(1, 100)),
                str(Decimal(rng.randrange(10_001)) / 100),
            )
            for _ in range(250)
        )
        rows = p.evaluate(
            """data=>data.map(([amount,n,tip])=>{
         $('lab-amount').value=amount;$('lab-people').value=n;$('lab-tip').value=tip;
         $('lab-tip').dispatchEvent(new Event('input',{bubbles:true}));
         return [$('lab-out').textContent,$('lab-cmd').dataset.c]
        })""",
            inputs,
        )
        for out, cmd in rows:
            self.assertTrue(cmd.startswith(".split "), out)
            result = clean(commands._split(cmd[7:]))
            for line in clean(out).splitlines():
                self.assertIn(line, result)
        p.locator("#lab-people").fill("0")
        self.assertTrue(p.locator("#lab-copy").is_hidden())
        self.assertTrue(p.locator("#lab-cmd").is_hidden())

    def test_split_debt_exact_cents_and_add_remove(self):
        p = self.new(320, 568)
        p.locator("[data-lab=split]").click()
        p.locator("[data-lab=debt]").click()
        self.assertIn("Маша → Аня · 600,00", p.locator("#lab-out").inner_text())
        p.locator("#add-row").click()
        new = p.locator("#lab-list .lab-line").last.locator("input")
        new.first.fill("аНя")
        self.assertTrue(p.locator("#lab-copy").is_hidden())
        new.first.fill("Гость 4")
        new.last.fill("15,21")
        cmd = p.locator("#lab-cmd").get_attribute("data-c")
        result = clean(commands._debts(cmd[6:]))
        self.assertIn("Гость 4", result)
        for line in (
            clean(p.locator("#lab-out").inner_text()).split("\n\n")[0].splitlines()
        ):
            self.assertIn(line, result)
        p.locator("#lab-list [data-remove]").last.click()
        self.assertEqual(p.locator("#lab-list .lab-line").count(), 3)
        p.locator("#lab-copy").click()
        self.assertIn("Маша → Аня", p.evaluate("window.copied"))
        rng = random.Random(77)
        inputs = [
            [rng.randint(0, 40) for _ in range(rng.randint(2, 20))] for _ in range(1000)
        ]
        self.assertEqual(
            p.evaluate("values=>values.map(settlements)", inputs),
            [[list(row) for row in commands._settlements(paid)] for paid in inputs],
        )
        self.fits(p, ".sheet,.lab-line,#lab-out,#lab-cmd")
        self.assertNotRegex(
            p.evaluate("JSON.stringify(localStorage)"), "Маша|Аня|600,00"
        )

    def test_meeting_dst_skipped_repeated_days_and_city_labels(self):
        p = self.new(320, 590)
        p.locator("[data-lab=meet]").click()
        p.locator("#meet-date").fill("2026-03-29")
        p.locator("#meet-clock").fill("02:30")
        p.locator(".cities select").first.select_option(label="Берлин")
        self.assertIn("такого времени нет", p.locator("#lab-out").inner_text())
        p.locator("#meet-date").fill("2026-10-25")
        self.assertIn("дважды", p.locator("#lab-out").inner_text())
        p.locator("#meet-clock").fill("03:30")
        self.assertTrue(p.locator("#lab-copy").is_visible())
        cities = p.evaluate("Object.keys(cityZones)")
        self.assertGreaterEqual(len(cities), 64)
        cases = [
            [day, "23:50", [city, "Москва" if city != "Москва" else "Дели"]]
            for city in cities
            for day in ("2026-01-15", "2026-07-15")
        ]
        for (day, time, pair), (out, cmd) in zip(
            cases, p.evaluate("cases=>cases.map(c=>meetingResult(...c))", cases)
        ):
            with self.subTest(day=day, city=pair[0]):
                result = clean(commands._meeting(cmd[6:], datetime.now(UTC)))
                for line in out.splitlines():
                    if line:
                        self.assertIn(line, result)
        p.locator("#add-row").click()
        self.assertEqual(p.locator(".cities select").count(), 4)
        self.fits(p, ".sheet,.lab-line,.date-fields")

    def test_local_teams_pick_layout_focus_and_percent(self):
        p = self.new()
        p.locator("[data-lab=pick]").click()
        p.locator("#lab-options").fill("Борщ, БОРЩ")
        self.assertIn("повтор", p.locator("#lab-out").inner_text())
        p.locator("#lab-options").fill("Борщ, суши")
        p.locator("#laboratory button").click()
        self.assertIn(p.locator("#lab-out").inner_text(), ["Борщ", "суши"])
        p.locator("[data-lab=teams]").click()
        p.locator("#laboratory button").click()
        self.assertTrue(p.locator("#lab-copy").is_visible())
        for name in ("Аня", "Лёша", "Стас"):
            self.assertEqual(p.locator("#lab-out").inner_text().count(name), 1)
        p.keyboard.press("Escape")
        p.locator("[data-lab=layout]").click()
        p.locator("#lab-text").fill("Ghbdtn! @user https://t.me/daruv_bot #тест")
        self.assertEqual(
            p.locator("#lab-out").inner_text(),
            "Привет! @user https://t.me/daruv_bot #тест",
        )
        p.keyboard.press("Escape")
        self.open_tool(p, "focus")
        p.locator("#focus-time").fill("23:55")
        self.assertIn("00:20 (+1 дн.)", p.locator("#lab-out").inner_text())
        p.keyboard.press("Escape")
        self.open_tool(p, "pct")
        self.assertIn("1 861,50", clean(p.locator("#lab-out").inner_text()))

    def test_gesture_sliders_motion_and_inline_intent(self):
        p = self.new(reduced=False)
        p.evaluate(
            """()=>{document.documentElement.classList.remove('lite');initMascot()}"""
        )
        p.wait_for_function(
            "document.querySelector('.mascot').classList.contains('play')"
        )
        self.assertIn("/mascot.webp", self.network)
        self.assertNotIn("/dice.webp", self.network)
        # WebKit re-rasterizes each blur during the wave. Keep the optical effect
        # on the floating bar without compositing each stationary card again.
        self.assertTrue(p.locator("#p-home .tile, #p-home .tool-stack").evaluate_all(
            "els=>els.length>0&&els.every(e=>getComputedStyle(e).backdropFilter==='none')"
        ))
        self.assertEqual(p.locator(".mascot").evaluate("e=>getComputedStyle(e).filter"), "none")
        self.assertIn("blur", p.locator("#tabs").evaluate("e=>getComputedStyle(e).backdropFilter"))

        def drag(selector, first, last):
            a = p.locator(selector).nth(first).bounding_box()
            b = p.locator(selector).nth(last).bounding_box()
            p.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
            p.mouse.down()
            p.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=12)
            p.mouse.up()

        drag("#tabs button", 0, 3)
        self.assertTrue(p.locator("#p-me").is_visible())
        drag("#appearance button", 0, 2)
        self.assertEqual(p.locator("html").get_attribute("data-theme"), "dark")
        p.locator("[data-mode=light]").click()
        self.assertEqual(p.locator("html").get_attribute("data-theme"), "light")
        p.evaluate("""()=>{ME={inline:true};window.sent=[];tg={isVersionAtLeast:()=>true,
        switchInlineQuery:(...args)=>sent.push(args)};setTab('home')}""")
        p.locator("[data-lab=split]").click()
        self.assertEqual(p.evaluate("sent"), [])
        p.locator("#lab-share").click()
        self.assertEqual(
            p.evaluate("sent"), [[".split 1500 4 10%", ["users", "groups"]]]
        )

    def test_native_split_widget_ranges_and_copy(self):
        p = self.new()
        for width in (200, 260, 300, 390, 600):
            p.set_viewport_size(dict(width=width, height=605))
            p.goto("about:blank")
            p.set_content(
                "<script>window.TelegramWidget={copyText(t){window.valueCopy=t}}</script>"
                + app.SPLIT_WIDGET_HTML
            )
            self.assertIn("412,50", p.locator("#share").inner_text())
            self.fits(p, "body,html,#pad,.row")
            p.evaluate("""()=>{for(const key of '9999999,99')Array.from(document.querySelectorAll('#pad button'))
               .find(n=>n.textContent===key).click();
              for(let i=0;i<101;i++){document.getElementById('more').click();document.getElementById('extra').click()}}""")
            self.assertEqual(p.locator("#tip").inner_text(), "100%")
            self.assertEqual(p.locator("#people").inner_text(), "100")
            self.fits(p, "body,html,#pad,.row")
            p.locator("#copy").click()
            self.assertIn("19999999,98", p.evaluate("window.valueCopy"))


if __name__ == "__main__":
    unittest.main()
