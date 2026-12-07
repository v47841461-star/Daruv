import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zlib

import daruv_style_legacy as prefs
from daruv_corpus_reader import lookup
from tools.index_style_corpus import SCHEMA

class FullCorpusTests(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.file=Path(work.name)/"test.sqlite"
        self.source="Закинь голосовуху до 08:00 07.12.2026"
        self.expected="Пришли, пожалуйста, голосовуху до 08:00 07.12.2026"
        with sqlite3.connect(self.file) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO stem VALUES (1,'закинь голосовуху')")
            db.execute("INSERT INTO slot VALUES ('до 08:00 07.12.2026',1,0)")
            line="\t".join((self.source,self.source,self.expected,"Пришли голосовуху до 08:00 07.12.2026"))+"\n"
            db.execute("INSERT INTO payload VALUES (1,1,?)",(zlib.compress(line.encode()),))

    def test_reads_real_columns_from_active_store(self):
        with patch("daruv_corpus_reader.active_path",return_value=self.file):
            self.assertEqual(prefs.stylize(self.source+"!", "cute"), self.expected+"!")
            self.assertEqual(prefs.stylize(self.source, "cold"), "Пришли голосовуху до 08:00 07.12.2026")
            self.assertEqual(prefs.stylize(self.source+"?", "cute"),self.source+"?")
            self.assertEqual(prefs.stylize("Срочно, "+self.source, "cute"),"Срочно, "+self.source)
            self.assertEqual(prefs.stylize("Тупой", "cute"),"Тупой")
            self.assertEqual(prefs.stylize(self.source, "natural"),self.source)

    def test_rejects_bad_store_and_missing_lines(self):
        self.assertIsNone(lookup(self.file,self.source.replace("08:00","09:00"),"cute"))
        with sqlite3.connect(self.file) as db:
            db.execute("UPDATE payload SET chunk = ?", (b"wrong",))
        self.assertIsNone(lookup(self.file,self.source,"cute"))
