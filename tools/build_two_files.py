#!/usr/bin/env python3
"""Build a Daruv deployment ZIP with only bot.py and miniappdaruv.py."""

from __future__ import annotations

import argparse
import ast
from base64 import b85encode
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "daruv_access",
    "daruv_ai",
    "daruv_corpus_reader",
    "daruv_downloads",
    "daruv_miniapp_server",
    "daruv_newcomers",
    "daruv_preferences",
    "daruv_rules",
    "daruv_storage",
    "daruv_style_bank",
    "daruv_style_context",
    "daruv_style_legacy",
    "daruv_style_lexicon",
    "daruv_style_slang",
)
STYLE_ASSET = "daruv_style_bank.tsv.gz"
TOKEN = re.compile(rb"(?<![A-Za-z0-9])\d{7,14}:[A-Za-z0-9_-]{30,}")

BOOTSTRAP = '''"""Daruv Mini App and its packaged Python modules.

Run bot.py for the bot and Mini App together. The embedded bundle is generated
from the repository sources, including the Mini App HTML and style data.
"""
from base64 import b85decode
import importlib
from importlib.abc import MetaPathFinder, SourceLoader
from importlib.util import spec_from_loader
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

'''


LOADER = '''
class _EmbeddedModule(SourceLoader):
    def __init__(self, path, archive):
        self.path = path
        self.archive = archive

    def get_filename(self, fullname):
        return str(self.path)

    def get_data(self, path):
        try:
            return self.archive.read(Path(path).name)
        except KeyError:
            raise OSError("File not in Daruv package") from None


class _DaruvBundle(MetaPathFinder):
    def __init__(self):
        self.archive = ZipFile(BytesIO(b85decode(_BUNDLE)))
        self.module_names = frozenset(_MODULE_NAMES)
        self.root = Path(__file__).resolve().parent

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.module_names:
            return None
        loader = _EmbeddedModule(self.root / (fullname + ".py"), self.archive)
        return spec_from_loader(fullname, loader)


if __name__ == "__main__":
    sys.modules["miniappdaruv"] = sys.modules[__name__]
sys.meta_path.insert(0, _DaruvBundle())


def start_background_server(*args, **kwargs):
    server = importlib.import_module("daruv_miniapp_server")
    return server.start_background_server(*args, **kwargs)


if __name__ == "__main__":
    importlib.import_module("daruv_miniapp_server").run_server()
'''


def source(path: Path) -> bytes:
    data = path.read_bytes()
    if TOKEN.search(data):
        raise SystemExit(f"Possible hardcoded Telegram credential in {path.name}. Aborting release.")
    return data


def write_member(archive: ZipFile, name: str, data: bytes) -> None:
    member = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    member.external_attr = 0o644 << 16
    archive.writestr(member, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def build(root: Path, destination: Path) -> None:
    bot = source(root / "bot.py").decode("utf-8")
    bootstrap_anchor = "import daruv_ai\n"
    if bot.count(bootstrap_anchor) != 1:
        raise SystemExit("bot.py import changed; update the two-file builder.")
    bot = bot.replace(bootstrap_anchor, "import miniappdaruv  # Load bundled Daruv modules.\n"+bootstrap_anchor, 1)
    bot = bot.replace("        import daruv_miniapp_server\n\n"
                      "        miniapp_server = daruv_miniapp_server.start_background_server()",
                      "        miniapp_server = miniappdaruv.start_background_server()", 1)
    if "miniapp_server = miniappdaruv.start_background_server()" not in bot:
        raise SystemExit("Mini App startup changed; update the two-file builder.")
    bot = bot.replace("Файл daruv_miniapp_server.py не найден рядом с ботом","Встроенный Mini App недоступен")

    server = source(root / "daruv_miniapp_server.py").decode("utf-8")
    assignments = [node for node in ast.parse(server).body
                   if isinstance(node,ast.AnnAssign) and getattr(node.target,"id",None)=="MINI_APP_HTML"]
    if len(assignments)!=1:
        raise SystemExit("Expected one embedded HTML template.")
    template = assignments[0]
    server_lines = server.splitlines(keepends=True)
    visible_html = "".join(server_lines[template.lineno-1:template.end_lineno])
    server_lines[template.lineno-1:template.end_lineno] = ["from miniappdaruv import MINI_APP_HTML\n"]
    bundle = BytesIO()
    with ZipFile(bundle, "w") as archive:
        for module in MODULES:
            name = module+".py"
            data = source(root / name)
            if module=="daruv_miniapp_server":
                data = "".join(server_lines).encode()
            if module=="daruv_style_bank":
                asset_read = b"ASSET.read_bytes()"
                if data.count(asset_read)!=1:
                    raise SystemExit("Style bank loading changed; update the two-file builder.")
                data = data.replace(asset_read, b"__loader__.get_data(str(ASSET))")
            compile(data, name, "exec")
            write_member(archive, name, data)
        write_member(archive, STYLE_ASSET, (root / STYLE_ASSET).read_bytes())
    encoded = b85encode(bundle.getvalue())
    rows = "\n".join(f"    {encoded[i:i+100]!r}" for i in range(0,len(encoded),100))
    miniapp = f"{BOOTSTRAP}{visible_html}\n_MODULE_NAMES = {MODULES!r}\n_BUNDLE = (\n{rows}\n)\n{LOADER}"
    compile(bot,"bot.py","exec")
    compile(miniapp,"miniappdaruv.py","exec")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w") as archive:
        write_member(archive, "bot.py",bot.encode())
        write_member(archive, "miniappdaruv.py",miniapp.encode())


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    args=parser.parse_args()
    build(ROOT,args.archive)
