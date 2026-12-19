"""Checks that the packaged Mini App runs with no loose runtime modules."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from test_miniapp_storage import initialize_bot_schema
import daruv_storage as storage
from tools.build_two_files import build


ROOT = Path(__file__).resolve().parents[1]
SMOKE = r'''
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys
import urllib.request

import miniappdaruv
import daruv_storage
import daruv_style_bank

assert Path(daruv_storage.__file__).parent == Path.cwd()
bank = daruv_style_bank._load()
assert type(bank).__name__ == 'Bank'
server = miniappdaruv.start_background_server('127.0.0.1', 0)
try:
    host = 'http://127.0.0.1:' + str(server.server_port)
    with urllib.request.urlopen(host + '/healthz',timeout=5) as response:
        assert json.load(response) == {'status':'ok','app':'daruv'}
    with urllib.request.urlopen(host + '/',timeout=5) as response:
        assert response.headers.get_content_type() == 'text/html'
        rendered = response.read()
        app = importlib.import_module('daruv_miniapp_server')
        assert rendered == app.HTML_BYTES
        assert sha256(app.MINI_APP_HTML.encode()).hexdigest() == sys.argv[1]
    with urllib.request.urlopen(host + '/logo.png',timeout=5) as response:
        assert response.read().startswith(b'\x89PNG')
    path = daruv_storage.resolve_storage_paths().db_path
    assert path.is_file()
finally:
    server.shutdown()
    server.server_close()
'''


class TwoFileBundleTests(unittest.TestCase):
    def test_exact_package_and_http_with_existing_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            runtime = work / "runtime"
            runtime.mkdir()
            archive = work / "Daruv.zip"
            build(ROOT,archive)
            with ZipFile(archive) as release:
                self.assertEqual(release.namelist(),["bot.py","miniappdaruv.py"])
                release.extractall(runtime)
            data = work / "data"
            paths = storage.resolve_storage_paths(project_dir=ROOT,environ={"DATA_DIR":str(data)})
            initialize_bot_schema(paths)
            existing_database = paths.db_path.stat().st_ino
            source = (ROOT / "daruv_miniapp_server.py").read_text()
            import ast
            tree = ast.parse(source)
            html = next(ast.literal_eval(n.value) for n in tree.body
                        if isinstance(n,ast.AnnAssign) and getattr(n.target,"id",None)=="MINI_APP_HTML")
            env = {"PATH":os.environ.get("PATH",""),"DATA_DIR":str(data),"DB_PATH":"daruv.db",
                   "DARUV_REQUIRE_EXISTING_DB":"1","BOT_TOKEN":"fixture-not-a-telegram-token",
                   "PORT":"0","PYTHONDONTWRITEBYTECODE":"1"}
            p = subprocess.run([sys.executable,"-c",SMOKE,sha256(html.encode()).hexdigest()],
                               cwd=runtime,env=env,capture_output=True,text=True,timeout=35)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)
            self.assertEqual(paths.db_path.stat().st_ino,existing_database)
            self.assertEqual(sorted(p.name for p in runtime.iterdir()),["bot.py","miniappdaruv.py"])
