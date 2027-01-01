"""A catalog entry is a contract for search, the Mini App, and the printed guide."""

import re
import unittest

import daruv_catalog as catalog
import daruv_commands as tools
from tools import commands as guide


class CatalogContract(unittest.TestCase):
    def test_unique_and_searchable_in_both_languages(self):
        names = set()
        keys = set()
        for category, syntax, alias, hint, examples, tier in catalog.CATALOG:
            name = syntax.split()[0]
            keys.add(name[1:])
            self.assertIn(category, guide.SECTIONS)
            self.assertIn(tier, (0, 1))
            self.assertTrue(hint.strip() and examples)
            self.assertRegex(alias, r"^\.[а-яё]+$")
            for token in (name, alias):
                self.assertNotIn(token, names)
                names.add(token)
                matches = catalog.find(token.upper())
                self.assertEqual([x[1] for x in matches], [syntax])
            for example in examples:
                self.assertIn(example.split()[0], (name, alias))
        self.assertFalse((set(catalog.SEARCH_HINTS) | set(catalog.CAPTIONS)) - keys)
        self.assertTrue({".photo", ".фото", ".spam", ".спам", ".hug", ".обнять"} <= names)
        self.assertEqual(len(keys), 60)
        self.assertEqual(sum(r[5] for r in catalog.CATALOG), 10)

    def test_search_covers_home_actions_layout_and_question_forms(self):
        for phrase, target in (
            ("Как разделить счёт с друзьями?", ".split"),
            ("e;by", ".split"),
            ("Кто кому должен?", ".debt"),
            ("Поделить на команды", ".teams"),
            ("Случайный выбор", ".pick"),
            ("битый текст", ".layout"),
            ("какое время в Токио?", ".time"),
            ("скачать видео из тик тока", ".dl"),
            ("хочу обнять", ".hug"),
            ("СКИНУТЬСЯ", ".split"),
        ):
            with self.subTest(phrase=phrase):
                result = [r[1].split()[0] for r in catalog.find(phrase)]
                self.assertEqual(result[:1], [target])
        for phrase in ("", "  ", ".", ".ужин", "💗", "?", ".split 1500 4 10"):
            self.assertEqual(catalog.find(phrase), [])
        for name, title in catalog.CAPTIONS.items():
            self.assertIn("." + name, [r[1].split()[0] for r in catalog.find(title)])

    def test_guide_matches_the_public_menu_and_all_visible_commands(self):
        document = (guide.ROOT / "COMMANDS.md").read_text(encoding="utf-8")
        self.assertEqual(guide.render(), document)
        self.assertEqual(document.count("| База |"), 50)
        self.assertEqual(document.count("| Plus |"), 10)
        self.assertNotRegex(document.lower(), r"впн|vpn|голосование")
        self.assertEqual(
            set(re.findall(r"^\| `/(\w+)`", document, re.M)),
            set(catalog.PRIVATE_COMMANDS),
        )
        for key, example in guide.EXAMPLES.items():
            alias, _, text = example.partition(" ")
            if key in tools.ALIASES:
                self.assertEqual(tools.ALIASES[key], tools.ALIASES[alias])
                self.assertTrue(tools.render(tools.ALIASES[alias], text))
        self.assertIn("Лиза", tools.render("teams", "2 Лиза, Аня, Лёша, Юра"))
