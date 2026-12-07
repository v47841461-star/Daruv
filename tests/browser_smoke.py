"""Optional visual/interaction smoke test; all network responses are synthetic.

Run after `python -m playwright install chromium`: python tests/browser_smoke.py
No Telegram account, production database or real payment is used.
"""

import ast
import json
import os
import sys
from pathlib import Path
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from daruv_preferences import render_style_examples
OUTPUT = ROOT / "docs" / "preview"


def html_source():
    tree = ast.parse((ROOT / "daruv_miniapp_server.py").read_text())
    return render_style_examples(ast.literal_eval(next(n.value for n in tree.body if isinstance(n, ast.AnnAssign)
                                 and isinstance(n.target, ast.Name) and n.target.id == "MINI_APP_HTML")))


def run():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    markup = html_source()
    now = int(time.time())
    me = {
        "id": 8716189150, "name": "Демо профиль", "username": "daruv_demo", "photo": "",
        "connected": True, "referrals": 2,
        "plus": {"state": "active", "days": 14, "until": now + 14 * 86400},
        "balance": 240, "chats": 2, "bot": "daruv_bot", "admin": True,
        "prices": {"7d": 99, "30d": 249, "unlimited": 799}, "music": None,
    }
    chats = [{"id": 100, "name": "Демо чат", "username": "demo", "del": 1,
              "last": {"t": "Всё готово, посмотри новый дизайн", "k": "text", "ts": now, "d": 0, "o": 0}},
             {"id": 200, "name": "Тестовая переписка", "username": "", "del": 0,
              "last": {"t": "Спасибо!", "k": "text", "ts": now - 3600, "d": 0, "o": 1}}]
    requests = []
    failures = []
    peer_empty = [False]

    def route(request_route):
        request = request_route.request
        parsed = urlparse(request.url)
        path = parsed.path
        requests.append((request.method, path))
        if parsed.hostname == "telegram.org":
            return request_route.fulfill(body="", content_type="application/javascript")
        if parsed.hostname != "daruv.test":
            return request_route.abort()
        if path == "/":
            return request_route.fulfill(body=markup, content_type="text/html")
        if path == "/api/me":
            data = me
        elif path in ("/api/shop/open", "/api/feedback"):
            data = {"ok": True}
        elif path == "/api/bonus/redeem":
            data = {"status": "granted"}
        elif path == "/api/preferences":
            field = request.post_data_json
            data = me.setdefault("preferences", {"style": "natural", "sound": False})
            data[field["key"]] = field["value"]
        elif path == "/api/peer":
            data = {**chats[0], "bio": "Тест профиля" if not peer_empty[0] else ""}
        elif path == "/api/auto":
            data = {"afk": False, "mode": {"text": "", "delayed": False}}
        elif path == "/api/chats":
            data = {"locked": False, "chats": chats}
        elif path == "/api/chat":
            data = {"messages": [
                {"id": 1, "o": 0, "k": "text", "t": "Привет! Это тестовый чат.", "f": False, "ts": now - 100, "d": 0, "e": 0},
                {"id": 2, "o": 1, "k": "text", "t": "Проверяем новый Daruv", "f": False, "ts": now - 70, "d": 0, "e": 0},
                {"id": 3, "o": 0, "k": "text", "t": "Тест удалённого сообщения", "f": False, "ts": now - 40, "d": 1, "e": 0},
            ]}
        elif path == "/api/admin/users":
            data = {"stats": {"users": 12, "connected": 10, "plus": 3, "stars": 1490},
                    "users": [{"id": 123, "name": "Тестовый пользователь", "username": "demo", "balance": 20,
                               "spent": 99, "connected": True, "plus": {"state": "none"}}]}
        elif path == "/api/admin/storage":
            data = {"configured_for_persistence": True, "database_exists": True, "integrity": "ok",
                    "users": 12, "active_subscriptions": 3, "custom_photos": 6, "latest_backup": now,
                    "backup_count": 4, "music": False, "needs_backup": False, "warning": None}
        elif path == "/api/admin/backups":
            data = {"files": [{"name": "daruv_20261205_120000_12345678.zip", "size_mb": 1.2,
                               "created": "05.12.2026 12:00 UTC", "timestamp": now}], "interval_hours": 24}
        elif path == "/api/admin/backup/create":
            data = {"name": "daruv_20261205_120000_12345678.zip"}
        elif path == "/api/admin/backup":
            return request_route.fulfill(body=b"synthetic-download-fixture", content_type="application/octet-stream")
        elif path == "/api/invoice":
            data = {"link": "https://t.me/$TEST_INVOICE_NEVER_OPENED"}
        elif path == "/api/avatar":
            return request_route.fulfill(status=404, body="")
        else:
            failures.append(f"Unexpected API route: {request.method} {path}")
            return request_route.fulfill(status=404, body='{"error":"fixture_missing"}', content_type="application/json")
        return request_route.fulfill(body=json.dumps(data, ensure_ascii=False), content_type="application/json")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN"), headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                      has_touch=True, locale="ru-RU", reduced_motion="reduce")
        context.route("**/*", route)
        context.add_init_script("""window.Telegram={WebApp:{initData:'SYNTHETIC_TEST_ONLY',initDataUnsafe:{user:{id:8716189150,first_name:'Демо'}},
            ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},disableVerticalSwipes(){},
            HapticFeedback:{impactOccurred(){},notificationOccurred(){},selectionChanged(){}},
            BackButton:{show(){},hide(){},onClick(){}},
            openInvoice(url,callback){window.lastInvoice=url;callback('cancelled')},
            openTelegramLink(url){window.lastTelegramLink=url},openLink(url){window.lastLink=url},
            showConfirm(text,callback){callback(false)}}};""")
        page = context.new_page()
        page.on("pageerror", lambda exc: failures.append(str(exc)))
        page.goto("https://daruv.test/", wait_until="networkidle")
        page.locator("#open-reply").click()
        page.locator("#home-text").fill("Скоро вернусь")
        page.locator("#home-save").click()
        page.locator("#home-text").wait_for(state="detached")
        dock = page.locator("#tabs").bounding_box()
        x, y = dock["x"] + dock["width"] / 6, dock["y"] + dock["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dock["width"] / 3, y, steps=8)
        page.mouse.up()
        page.locator('#tabs [data-t="chats"][aria-current="page"]').wait_for()
        page.locator('#tabs [data-t="home"]').click()
        page.locator(".card").first.wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Horizontal overflow at 390px"
        page.screenshot(path=str(OUTPUT / "commands-mobile.png"), full_page=False)

        page.locator('#seg [data-f="base"]').click()
        for command in [".troll", ".haha", ".dox", ".snos", ".fake"]:
            page.locator("#q").fill(command)
            assert page.locator(".card").count() == 1, f"Free search missing {command}"
        page.locator('.command-open').first.click()
        assert "typing" in page.locator(".card").inner_text()
        assert "voice" in page.locator(".card").inner_text()
        assert "video" in page.locator(".card").inner_text()
        page.locator('#seg [data-f="plus"]').click()
        assert page.locator(".card").count() == 0, "Free .fake appears in Plus"
        page.locator("#q").fill(".snow")
        for tier in ["base", "plus"]:
            page.locator(f'#seg [data-f="{tier}"]').click()
            assert page.locator(".card").count() == 0, "Removed effect visible"
        page.locator('#seg [data-f="base"]').click()
        page.locator("#q").fill("")

        page.locator('#tabs [data-t="chats"]').click()
        page.locator('[data-chat="100"]').wait_for()
        page.screenshot(path=str(OUTPUT / "chats-mobile.png"), full_page=False)
        page.locator('[data-chat="100"]').click()
        page.locator('#view.on').wait_for()
        page.locator("#view").get_by_text("Тест удалённого сообщения", exact=True).wait_for()
        page.locator("#peer-open").click()
        dialog = page.get_by_role("dialog",name="Профиль собеседника")
        dialog.get_by_text("Тест профиля",exact=True).wait_for()
        assert dialog.locator(".peer-bio").count() == 1
        assert dialog.locator(".peer-identity .av").count() == 1
        dialog.get_by_role("button",name="К переписке").click()
        assert page.locator("#view.on").count() == 1
        page.locator("#peer-open").click()
        dialog.get_by_text("Тест профиля",exact=True).wait_for()
        page.set_viewport_size({"width":320,"height":700})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(OUTPUT / "peer-mobile.png"),full_page=False)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width":390,"height":844})
        peer_empty[0] = True
        page.locator("#peer-open").click()
        dialog.get_by_role("button",name="К переписке").wait_for()
        assert dialog.locator(".peer-bio").count() == 0
        assert dialog.get_by_text("Описание недоступно").count() == 0
        dialog.get_by_role("button",name="К переписке").click()
        page.locator("#back").click()

        page.locator('#tabs [data-t="me"]').click()
        page.locator("[data-pay]").first.wait_for()
        assert page.locator("#me .pf.glass").count() == 1
        assert page.locator("#me .stats .stat").count() == 2
        page.screenshot(path=str(OUTPUT / "profile-mobile.png"), full_page=False)
        page.locator("[data-pay]").first.click()
        page.locator("[data-buy]").first.wait_for()
        assert page.locator("[data-buy]").count() == 3, "Missing payment plan"
        for width in (390, 320):
            page.set_viewport_size({"width": width, "height": 844})
            actions = page.locator(".plan-actions .btn")
            first, second = [actions.nth(n).bounding_box() for n in range(2)]
            assert first and second and second["y"] - (first["y"] + first["height"]) >= 8
            assert abs(first["width"] - second["width"]) <= 1
            right_edges = [round(x["x"] + x["width"], 1)
                           for x in (p.bounding_box() for p in page.locator(".plan .pr").all())]
            assert all(edge == right_edges[0] for edge in right_edges), right_edges
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("[data-buy]").first.click()
        page.wait_for_function("window.lastInvoice !== undefined")
        page.keyboard.press("Escape")

        page.locator("[data-admin]").first.click()
        page.locator("#storage-card").get_by_text("Пользователей", exact=True).wait_for()
        page.screenshot(path=str(OUTPUT / "admin-mobile.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Admin horizontal overflow"
        page.locator("#aback").click()

        page.locator('#home-style-open').click()
        assert page.locator('#style-input, #style-copy').count() == 0
        page.locator('[data-style-choice="funny"]').get_by_text("Здарова! Спасибо, выручил, ответ будет в следующей серии.",exact=True).wait_for()
        page.locator('[data-style-choice="funny"]').click()
        page.locator('[data-style-choice="funny"][aria-pressed="true"]').wait_for()
        assert me["preferences"]["outgoing_style"] == "funny"
        page.locator('[data-style-choice="bold_raw"]').get_by_text("Дерзкий с матом", exact=True).wait_for()
        page.locator('[data-style-choice="bold_raw"]').click()
        page.locator('[data-style-choice="bold_raw"][aria-pressed="true"]').wait_for()
        assert me["preferences"]["outgoing_style"] == "bold_raw"
        page.locator('#style-reset').click()
        page.locator('[data-style-choice="natural"][aria-pressed="true"]').wait_for()
        assert me["preferences"]["outgoing_style"] == "natural"
        page.keyboard.press("Escape")

        me["plus"] = {"state": "none"}  # Check the free-account CTA after the paid checks.
        page.locator('#tabs [data-t="home"]').click()
        page.emulate_media(reduced_motion="no-preference")
        page.evaluate("""() => {
            const node = document.querySelector('#shell');
            function touch(type, x) {
                const p = new Touch({identifier: 1, target: node, clientX: x, clientY: 210});
                node.dispatchEvent(new TouchEvent(type,
                    {bubbles: true, touches: type === 'touchend' ? [] : [p], changedTouches: [p]}));
            }
            touch('touchstart', 275);
            touch('touchmove', 190);
            if (getComputedStyle(document.querySelector('#p-home')).transform !== 'none') {
                throw new Error('Current tab moves before swipe release');
            }
            touch('touchend', 145);
        }""")
        page.locator('#tabs [data-t="chats"][aria-current="page"]').wait_for()
        assert page.locator('#p-chats').evaluate("e => getComputedStyle(e).animationName") == "none"
        page.wait_for_timeout(350)  # let the synthetic click-suppression window end
        page.locator('#tabs [data-t="me"]').click()
        page.get_by_role('button', name='Купить Daruv Plus', exact=True).wait_for()

        page.locator('#tabs [data-t="home"]').click()
        page.set_viewport_size({"width": 320, "height": 700})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Horizontal overflow at 320px"
        page.locator("#q").fill(".fake")
        page.locator('.command-open').first.click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Expanded card overflow at 320px"
        page.screenshot(path=str(OUTPUT / "commands-narrow.png"), full_page=False)
        mark = page.get_by_role('button', name='Логотип Daruv', exact=True)
        for _ in range(6):
            mark.click()
        assert not any('/api/bonus/redeem' in str(req) for req in requests)
        mark.click()
        page.get_by_text('Пасхалка найдена! +1 день Daruv Plus', exact=True).wait_for()
        assert sum('/api/bonus/redeem' in str(req) for req in requests) == 1
        assert not failures, failures
        print(json.dumps({"status": "passed", "requests": len(requests), "javascript_errors": failures,
                          "screenshots": str(OUTPUT), "browser": browser.version}, ensure_ascii=False))
        browser.close()


if __name__ == "__main__":
    run()
