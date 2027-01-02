"""Rebuild both editions. The portable check runs without a checkout on sys.path."""

import os
import shutil
import site
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import build, preview

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class Release(unittest.TestCase):
    def test_isolated_portable_distribution(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            output = directory / "only-two-files"
            build.build(output)
            self.assertEqual(
                sorted(f.name for f in output.iterdir()), ["bot.py", "miniappdaruv.py"]
            )
            first = (output / "miniappdaruv.py").read_bytes()
            build.build(output)
            self.assertTrue(first == (output / "miniappdaruv.py").read_bytes())
            script = r"""
import os
from pathlib import Path
import sys
import site
# -I disables PYTHONPATH and the user site, including aiogram on user installations.
site.addsitedir(sys.argv[2])
directory = Path(sys.argv[1])
sys.path.insert(0,str(directory))
import bot, miniappdaruv as web
import daruv_commands as tools
import daruv_miniapp_server as server
import daruv_storage as storage
import daruv_inline
from http.client import HTTPConnection

assert Path(bot.__file__).parent == directory
assert Path(tools.__file__).parent == directory
assert Path(tools.__file__).exists() is False
assert web._bundle.archive.testzip() is None
assert not any(f.lower().endswith(('.env','.db','.sqlite','.log','.tsv.gz')) for f in web._bundle.archive.namelist())
assert all(t in bot.FREE_ALIASES for t in ('.hug','.обнять','.split','.meet'))
assert '412,50' in tools.render('split','1500 4 10')
assert 'Я рядом' in tools.render('hug', 'Я рядом')
assert tools._quote_font_data().startswith(b'wOF2')
if __import__('importlib.util').util.find_spec('PIL'):
    card=bot.render_quote_png("С наступающим!")
    assert card and card.startswith(b'\x89PNG')
assert '.hug' in web.MINI_APP_HTML and '__ART_' not in web.MINI_APP_HTML
assert '.split' in web.SPLIT_WIDGET_HTML
assert 'sampleAccount' not in web.MINI_APP_HTML
assert web.VERSION == server.VERSION
assert f"Daruv v{web.VERSION}" in web.MINI_APP_HTML
assert "__DARUV_VERSION__" not in web.MINI_APP_HTML
bot.MINIAPP_URL = "https://app.example.org/"
assert bot.miniapp_launch_url() == f"https://app.example.org?v={web.VERSION}"
assert bot.miniapp_launch_url("commands") == f"https://app.example.org?tab=commands&v={web.VERSION}"
bot.db.upsert_user(1001)
bot.db.set_connection(1001,'local',True)
assert bot.db.try_use_trial(1001)
assert bot.db.get_user(1001)['trial_until'] > 0
assert bot.CHAT_BUILD == "Чат · компактное меню"
for uid in (1001, bot.ADMIN_ID):
    text, kb, photo = bot.build_main_menu(uid)
    assert photo is None
    assert [[b.text for b in row] for row in kb.inline_keyboard] == [["Команды", "Меню"]]
bot.db.upsert_user(1002)
text, kb, photo = bot.build_onboarding_screen(1002)
assert photo is None and "Ты где?" in text
assert [[b.text for b in row] for row in kb.inline_keyboard] == [["Мило ♡", "Смешно"], ["Ещё"]]
assert bot.STORAGE.db_path.parent == Path(os.environ["DARUV_DATA_DIR"])
assert server.STORAGE.db_path == bot.STORAGE.db_path
try:
    web.start_background_server('127.0.0.1',0)
    raise AssertionError('The real service must require a configured token')
except RuntimeError as err:
    assert "BOT_TOKEN" in str(err)
server.BOT_TOKEN = "offline-test-fixture"
def local_only(event, args):
    if event=="socket.connect" and args[1][0]!="127.0.0.1":
        raise RuntimeError("external connection attempted")
sys.addaudithook(local_only)
httpd = web.start_background_server('127.0.0.1',0)
try:
    for path in ('/','/healthz','/partners','/logo.png','/Daruv-2.mp4','/hug.mp4','/props.webp'):
        client=HTTPConnection('127.0.0.1',httpd.server_port,timeout=6)
        client.request('GET',path)
        resp=client.getresponse()
        data=resp.read()
        client.close()
        assert resp.status==200 and data, path
        if path == '/': assert data==server.HTML_BYTES
        if path == '/healthz':
            import json
            assert json.loads(data)['version'] == web.VERSION
        if path.endswith('.mp4'): assert data[4:8]==b'ftyp'
finally:
    httpd.shutdown()
    httpd.server_close()
    bot.db.conn.close()
assert storage.create_backup(bot.STORAGE,force=True).is_file()
"""
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": root,
                "BOT_TOKEN": "",
                "BOT_USERNAME": "integration_test_bot",
                "DARUV_AUTO_INSTALL": "0",
                "DARUV_ALLOW_NEW_DATABASE": "1",
                "DARUV_DATA_DIR": str(directory / "persistent"),
                "DARUV_ADMIN_ID": "999",
                "DB_PATH": "daruv.db",
                "MINIAPP_URL": "https://preview.invalid",
            }
            result = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    "-c",
                    script,
                    str(output),
                    site.getusersitepackages(),
                ],
                cwd=root,
                env=env,
                capture_output=True,
                check=False,
                timeout=60,
                text=True,
            )
            self.assertEqual(
                result.returncode, 0, (result.stderr + result.stdout)[-1400:]
            )

    def test_outdated_companion_is_detected_before_opening_storage(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            shutil.copyfile(build.ROOT / "bot.py", directory / "bot.py")
            (directory / "miniappdaruv.py").write_text("# previous edition", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", "bot.py", "--check"], cwd=directory,
                env={"PATH": os.environ.get("PATH", ""), "DARUV_AUTO_INSTALL": "0"},
                capture_output=True, timeout=15, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Обнови bot.py и miniappdaruv.py вместе", result.stderr)
            self.assertFalse((directory / "data").exists())

    @unittest.skipUnless(
        sync_playwright and shutil.which("chromium"), "Chromium and Playwright required"
    )
    def test_standalone_preview_has_no_remote_dependencies(self):
        html = preview.render()
        self.assertNotIn("telegram-web-app.js", html[:2000])
        errors = []
        requests = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
            try:
                page = browser.new_page(
                    viewport={"width": 320, "height": 620},
                    locale="ru-RU",
                    reduced_motion="reduce",
                )
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on(
                    "console",
                    lambda m: (
                        errors.append(m.text[:150]) if m.type == "error" else None
                    ),
                )
                page.set_default_timeout(5000)

                def handle(route):
                    if route.request.url == "http://localhost/":
                        return route.fulfill(
                            content_type="text/html; charset=utf-8", body=html
                        )
                    requests.append(route.request.url[:124])
                    return route.abort()

                page.route("**/*", handle)
                page.goto("http://localhost/")
                page.locator("#me .pf").wait_for(state="attached")
                self.assertIn("Демо", page.locator("#home-title").inner_text())
                self.assertEqual(page.evaluate("document.body.scrollWidth"), 320)
                for mode in ("return", "start", "trial"):
                    page.locator("#choose-profile").click()
                    page.locator(f"[data-preview={mode}]").click()
                    if mode == "return":
                        page.locator(".return-price").wait_for()
                        self.assertIn("40 ★", page.locator(".return-price").inner_text())
                        page.locator("[data-buy='30d']").click()
                        self.assertIn("демо", page.locator("#toast").inner_text())
                    if mode == "start":
                        page.locator("#practice-in").wait_for()
                        self.assertIn("Ты где?", page.locator("#practice-in").inner_text())
                    if mode != "trial":
                        page.keyboard.press("Escape")
                    self.assertEqual(page.locator("#reply-state").inner_text(), "Выключен")
                    self.assertEqual(page.evaluate("document.body.scrollWidth"), 320)
                page.locator("[data-t=chats]").click()
                page.locator("[data-chat]").first.click()
                page.locator("#msgs .b").first.wait_for()
                self.assertIn("412,50", page.locator("#msgs").inner_text())
                page.keyboard.press("Escape")
                page.locator("[data-t=me]").click()
                page.locator("[data-mode=dark]").click()
                self.assertEqual(
                    page.locator("html").get_attribute("data-theme"), "dark"
                )
                page.locator("[data-t=home]").click()
                page.locator("[data-lab=hug]").click()
                page.locator("#hug-play").click()
                page.locator("#hug-play[aria-label='Остановить анимацию']").wait_for()
                progressed = page.locator("#hug-video").evaluate("""video=>new Promise(resolve=>{
                    if(video.currentTime>0)return resolve(true);
                    video.addEventListener('timeupdate',()=>resolve(video.currentTime>0),{once:true});
                    setTimeout(()=>resolve(false),4000)
                })""")
                self.assertTrue(progressed)
                self.assertTrue(page.locator("#hug-send").is_hidden())
                self.assertFalse(errors, errors)
                self.assertFalse(requests, requests)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
