"""Generate a standalone offline demo with the real UI, animations and temporary sample data."""

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import daruv_preferences as prefs
import miniappdaruv as web


def data_uri(mime, data):
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


def render():
    page = prefs.render_style_examples(web.MINI_APP_HTML)

    def replace(src, dest):
        nonlocal page
        if page.count(src) != 1:
            raise RuntimeError(f"Update preview template for {src[:72]!r}")
        page = page.replace(src, dest, 1)

    def block(start, end, content):
        replace(page[page.index(start) : page.index(end, page.index(start))], content)

    replace(
        '<script defer src="https://telegram.org/js/telegram-web-app.js"></script>', ""
    )
    replace(
        "<title>Daruv</title>",
        """<title>Daruv · Интерактивное демо</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'">
<style>
#choose-profile{min-height:36px;min-width:42px}
#choose-profile:after{content:"⌄";padding-left:2px}
#home-title small{display:inline-block;font-size:10px;letter-spacing:0;font-weight:800;vertical-align:middle;border:1px solid var(--line);border-radius:24px;padding:3px 6px;color:var(--pink-deep)}
@media(max-width:383px){#home-title small{display:block;width:fit-content;line-height:1;padding:0 6px}#choose-profile{min-height:24px}#p-home .premium.has-offer{padding-inline:9px}}
@media(max-width:435px){.premium.has-offer [data-icon=shine]{display:none}.premium.has-offer>span{font-size:13px}#p-home .premium.has-offer{padding-inline:11px}}
@media(max-width:352px){#p-home .premium.has-offer{padding-inline:8px}}
.preview-option{display:grid;grid-template-columns:1fr auto;align-items:center;text-align:left;gap:3px 8px;padding:14px 16px;margin-top:8px;width:100%;border-radius:20px;background:var(--ice);box-shadow:var(--frost)}
.preview-option small{font-weight:550;grid-column:1}.preview-option svg{grid-column:2;grid-row:1/3;color:var(--pink-deep)}
</style>""",
    )
    replace(
        '<h1 id="home-title">Daruv</h1>',
        '<h1 id="home-title">Daruv <small><button aria-haspopup="dialog" id="choose-profile" aria-label="Сценарии демо">Демо</button></small></h1>',
    )
    replace('href="/partners"', 'href="#chat"')
    replace(
        "Партнёрка Daruv</b><small>Для авторов видео · 5 ₽ за 1 000 просмотров",
        "Демо переписки</b><small>Выбери ответ и посмотри, что получится",
    )
    replace("const hugClip='/hug.mp4';", "const hugClip='"+data_uri("video/mp4", web.HUG_MP4)+"';")
    models = {
        url: data_uri("image/webp", data)
        for url, data in (
            ("/mascot.webp", web.MASCOT_WEBP),
            ("/dice.webp", web.DICE_WEBP),
            ("/props.webp", web.PROPS_WEBP),
        )
    }
    replace(
        "const spriteCache={};",
        "const spriteCache={},embedded=" + json.dumps(models) + ";",
    )
    replace("img.src=url;", "img.src=embedded[url];")
    replace(
        """el.style.backgroundImage='url("'+url+'")';""",
        """el.style.backgroundImage='url("'+embedded[url]+'")';""",
    )
    replace("function avatar(name,id,src){", "function avatar(name,id,src){src=null;")
    block(
        "var tg=window.Telegram",
        "/* Catalog entries:",
        "var tg,INIT='demo',ME=null,TAB='home',FILT='base',CHATS=null;\n",
    )
    block(
        "async function post(path,body){",
        "function au()",
        (ROOT / "tools" / "demo.js").read_text(encoding="utf-8") + "\n",
    )
    block(
        "function launchTelegram(url){",
        "function guide(){",
        "function launchTelegram(){offlineTip()}\n",
    )
    replace("tg=window.Telegram?.WebApp;", "tg=undefined;")
    replace("daruv:pins:", "daruv:demo:pins:")
    replace('<h1 id="chats-title">Чаты</h1>', '<h1 id="chats-title">Демо-чаты</h1>')
    replace(
        "<title>Daruv · Интерактивное демо</title>",
        "<title>Daruv · Интерактивное демо</title>\n<!--\n"
        + (ROOT / "web/Manrope-OFL.txt").read_text(encoding="utf-8").replace("--", "—")
        + "\n-->",
    )
    return page


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist/Daruv-preview.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render(), encoding="utf-8")
