"""Optional offline UI test for consent pages.

Run python tests/test_backend_browser.py with Playwright and Chromium installed.
Uses synthetic video and coordinates. The browser never requests real devices
or a real location and no network request can leave the test application.
"""

import shutil
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

_SIMULATE = """
const canvas=document.createElement('canvas');
canvas.width=300;
canvas.height=400;
const brush=canvas.getContext('2d');
let frame=0;
setInterval(()=>{
  brush.fillStyle='#24232a';
  brush.fillRect(0,0,300,400);
  brush.fillStyle='#ff478d';
  brush.fillRect(frame++%250,177,50,50);
},60);
window.cameraRequests=[];
window.fakeTracks=[];
window.locationRequests=0;
Object.defineProperty(navigator, "mediaDevices",{value:{
  getSupportedConstraints:()=>({facingMode:true}),
  enumerateDevices:async ()=>[{kind:'videoinput'}, {kind:'videoinput'}],
  getUserMedia:async opts=>{
    window.cameraRequests.push(opts);
    if(window.denyCamera)throw new DOMException('denied','NotAllowedError');
    const stream=canvas.captureStream(10),track=stream.getVideoTracks()[0];
    window.fakeTracks.push(track);
    track.getSettings=()=>({facingMode:opts.video.facingMode.ideal});
    return stream;
  }
}});
Object.defineProperty(navigator, "geolocation",{value:{
  getCurrentPosition:cb=>{
    window.locationRequests++;
    setTimeout(()=>cb({coords:{latitude:0.25,longitude:0.5,accuracy:25}}),30)
  }
}});
"""


def check_themes(page, origin):
    expected = {
        "dark": ["rgb(9, 9, 12)", "rgb(252, 249, 252)", "rgb(49, 14, 32)"],
        "light": ["rgb(255, 243, 248)", "rgb(33, 27, 42)", "rgb(255, 255, 255)"],
    }
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        for width, height in ((320, 568), (390, 844), (1280, 720)):
            page.set_viewport_size({"width": width, "height": height})
            for path in (
                "access",
                "rules",
                "photo/photo_testtoken",
                "geo/geo_testtoken",
                "geo/expiredtesttoken",
            ):
                page.goto(origin + "/" + path)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (path, width)
                assert page.locator("h1").is_visible()
                assert page.evaluate("!window.cameraRequests.length&&!window.locationRequests")
                colors = page.evaluate("""[
                    getComputedStyle(document.documentElement).backgroundColor,
                    getComputedStyle(document.querySelector('h1')).color,
                    getComputedStyle(document.querySelector('.btn')).color
                ]""")
                assert colors == expected[theme], (path, width, theme, colors)

    # An explicit app choice overrides the OS. Auto follows changes to the
    # system without restarting a camera or making a location request.
    for system, saved, theme in (
        ("dark", "light", "light"),
        ("light", "dark", "dark"),
        ("light", "bad", "light"),
        ("dark", "auto", "dark"),
    ):
        page.emulate_media(color_scheme=system)
        page.evaluate("value=>localStorage.setItem('daruv:theme',value)", saved)
        page.goto(origin + "/photo/photo_testtoken")
        assert page.locator("html").get_attribute("data-theme") == theme
        assert page.locator("html").evaluate("e=>getComputedStyle(e).backgroundColor") == expected[theme][0]
        assert page.evaluate("!window.cameraRequests.length&&!window.locationRequests")
    page.emulate_media(color_scheme="light")
    page.locator("html[data-theme=light]").wait_for()
    page.evaluate("localStorage.removeItem('daruv:theme')")

    denied = page.context.new_page()
    denied.add_init_script(
        "Object.defineProperty(window,'localStorage',{get(){throw new DOMException('denied','SecurityError')}})"
    )
    denied.emulate_media(color_scheme="dark")
    denied.goto(origin + "/geo/geo_testtoken")
    assert denied.locator("html").get_attribute("data-theme") == "dark"
    assert denied.locator("#start").is_visible()
    denied.close()

    fallback = page.context.browser.new_context(java_script_enabled=False, color_scheme="dark")
    fallback.route("**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort())
    no_script = fallback.new_page()
    no_script.goto(origin + "/photo/photo_testtoken")
    assert no_script.locator("html").get_attribute("data-theme") is None
    assert no_script.locator("html").evaluate("e=>getComputedStyle(e).backgroundColor") == expected["dark"][0]
    assert no_script.locator("noscript").is_visible()
    assert no_script.locator("#start").is_hidden()
    fallback.close()


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from playwright.sync_api import sync_playwright
    from test_backend_http import ALICE, PEER, load_test_server

    with tempfile.TemporaryDirectory() as tmp:
        app = load_test_server(Path(tmp))
        with closing(app.db_connect()) as db, db:
            db.execute("INSERT INTO users(user_id,username,plus_until) VALUES(?, 'demo',-1)", (ALICE,))
            db.executemany(
                "INSERT INTO pk_share_links VALUES(?,?,?,?,?,0)",
                [(f"{kind}_testtoken", ALICE, PEER, kind, int(time.time())) for kind in ("photo", "geo")],
            )
        with (
            patch.object(app, "urlopen", side_effect=AssertionError("Network disabled")) as external,
            patch.object(app, "tg_send_photo_bytes") as send_photo,
            patch.object(app, "tg_send_location") as send_location,
            patch.object(app, "tg_send_message"),
            sync_playwright() as playwright,
        ):
            server = app.start_background_server("127.0.0.1", 0)
            origin = f"http://127.0.0.1:{server.server_port}"
            try:
                browser = playwright.chromium.launch(headless=True, executable_path=shutil.which("chromium"))
                context = browser.new_context(is_mobile=True, reduced_motion="reduce")
                context.route(
                    "**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort()
                )
                page = context.new_page()
                page.add_init_script(_SIMULATE)
                page.set_default_timeout(12_000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                check_themes(page, origin)
                page.emulate_media(color_scheme="dark")
                page.set_viewport_size({"width": 320, "height": 568})
                page.goto(origin + "/photo/photo_testtoken")
                page.evaluate("window.denyCamera=true")
                page.locator("#start").click()
                page.locator("#status.error").wait_for()
                assert "Доступ запрещён" in page.locator("#status").inner_text()
                assert page.locator("#start").is_visible()
                page.evaluate("window.denyCamera=false;window.cameraRequests=[]")
                page.locator("#start").click()
                page.locator("#switch-camera").wait_for()
                assert page.locator("#feed.mirror").is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#switch-camera").click()
                page.locator("#feed:not(.mirror)").wait_for()
                assert page.evaluate("window.fakeTracks[0].readyState==='ended'")
                assert page.evaluate("window.cameraRequests.map(r=>r.video.facingMode.ideal)") == [
                    "user",
                    "environment",
                ]
                assert page.evaluate("window.cameraRequests.every(r=>r.audio===false)")
                page.locator("#capture").click()
                page.locator("#photo").wait_for()
                assert page.evaluate("window.fakeTracks.every(track=>track.readyState==='ended')")
                page.keyboard.press("Escape")
                assert page.locator("#start").is_visible()
                assert page.locator("#photo").get_attribute("src") is None
                send_photo.assert_not_called()
                page.set_viewport_size({"width": 360, "height": 640})
                for kind, delivery in (("photo", send_photo), ("geo", send_location)):
                    page.emulate_media(color_scheme="light" if kind == "photo" else "dark")
                    url = f"{origin}/{kind}/{kind}_testtoken"
                    page.goto(url)
                    for step, action in enumerate(("start", "start", "retry")):
                        page.locator("#" + action).click()
                        if kind == "photo":
                            page.locator("#capture").click()
                        page.locator("#send").wait_for()
                        delivery.assert_not_called()
                        assert page.locator("#cancel").is_visible()
                        assert page.locator("#switch-camera").is_hidden()
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        if step == 0:
                            page.locator("#cancel").click()
                            assert page.locator("#start").is_visible()
                            assert page.locator("#photo").get_attribute("src") is None
                            assert page.locator("#map").get_attribute("href") is None
                    page.locator("#send").click()
                    page.locator("#card[data-stage=success]").wait_for()
                    delivery.assert_called_once()
                    assert page.goto(url).status == 410
                assert not errors, errors
                external.assert_not_called()
                browser.close()
            finally:
                server.shutdown()
                server.server_close()
    print(
        "Passed: light and dark public pages, saved theme and script-free OS fallback, no automatic capture, "
        "blocked permissions, camera switching, "
        "preview, cancel, retry and one-time consent"
    )


if __name__ == "__main__":
    main()
