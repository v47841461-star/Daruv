"""Daruv web assets. Build the portable two-file edition with tools/build.py."""
import base64
import importlib
import json
import sys
from pathlib import Path

import daruv_catalog
import daruv_commands
import daruv_welcome

VERSION = "2027.1.2"


def _resource(name: str) -> bytes:
    return (Path(__file__).resolve().parent / "web" / name).read_bytes()


def _web(name: str) -> str:
    return _resource(name).decode("utf-8")


SPLIT_WIDGET_HTML = _web("split.widget.html")
MASCOT_WEBP = _resource("mascot.webp")
PROPS_WEBP = _resource("props.webp")
FONT_CSS = ("@font-face{font-family:Manrope;font-display:swap;font-weight:200 800;"
            "src:url(data:font/woff2;base64," + base64.b64encode(_resource("manrope.woff2")).decode("ascii") + ") format('woff2')}")
DICE_WEBP = _resource("dice.webp")
HUG_MP4 = _resource("hug.mp4")
HUG_COVER = _resource("hug-cover.jpg")
LOGO_DATA = "data:image/png;base64," + base64.b64encode(_resource("logo.png")).decode("ascii")
_city_zones = json.dumps({label: zone for zone, label in daruv_commands._CITIES.values()},
                         ensure_ascii=False).replace("<", r"\u003c")
_hints = json.dumps({"terms": daruv_catalog.SEARCH_HINTS, "skip": daruv_catalog.IGNORED,
                     "captions": daruv_catalog.CAPTIONS, "chatOnly": sorted(daruv_catalog.CHAT_ONLY)},
                    ensure_ascii=False).replace("<", r"\u003c")
_practice = json.dumps(daruv_welcome.chat_examples(), ensure_ascii=False).replace("<", r"\u003c")
_catalog = json.dumps(daruv_catalog.CATALOG, ensure_ascii=False).replace("<", r"\u003c")
MINI_APP_HTML = (_web("index.html")
                 .replace("__DARUV_VERSION__", VERSION)
                 .replace("/*__THEME_JS__*/", _web("theme.js"))
                 .replace("/*__APP_CSS__*/", FONT_CSS + _web("app.css") + _web("theme.css"))
                 .replace("/*__APP_JS__*/", _web("app.js"))
                 .replace("/*__MOTION__*/", _web("motion.js"))
                 .replace("/*__LABS__*/", _web("labs.js"))
                 .replace("/*__CITY_ZONES__*/{}", _city_zones)
                 .replace("/*__PLANS__*/", _web("plans.js"))
                 .replace("/*__HISTORY__*/", _web("history.js"))
                 .replace("/*__TOOLS__*/[]", _catalog)
                 .replace("/*__PRACTICE__*/{}", _practice)
                 .replace("/*__SEARCH_HINTS__*/{}", _hints)
                 .replace("__HUG_COVER__", "data:image/jpeg;base64," + base64.b64encode(HUG_COVER).decode("ascii"))
                 .replace("__DIE__", base64.b64encode(_resource("die.webp")).decode("ascii")))
for _art in ("daruv", "bubble", "gift", "wand", "film", "styles"):
    _data = base64.b64encode(_resource(_art + ".webp")).decode("ascii")
    MINI_APP_HTML = MINI_APP_HTML.replace("__ART_" + _art + "__", "data:image/webp;base64," + _data)
PARTNERS_HTML = _web("partners.html").replace("/*__FONT__*/", FONT_CSS)


def start_background_server(*args, **kwargs):
    server = importlib.import_module("daruv_miniapp_server")
    return server.start_background_server(*args, **kwargs)


if __name__ == "__main__":
    if sys.argv[1:2] == ["storage"]:
        sys.argv.pop(1)
        importlib.import_module("daruv_storage").main()
    else:
        importlib.import_module("daruv_miniapp_server").run_server()
