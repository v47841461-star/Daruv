import re
import unittest
from unittest.mock import patch

from daruv_preferences import INLINE, PAIRS, RAW_PREFIXES, STYLES, stylize

class VisualStyles(unittest.TestCase):
    def test_each_style_preserves_every_original_word(self):
        source="  Завтра беру квитанцию! 12.04.2027 в 13:15.\nНе забуду.  "
        for key in STYLES:
            with self.subTest(key=key):
                output=stylize(source,key)
                content=output.casefold()
                for mark in INLINE.get(key, ()):
                    content=content.replace(" "+mark+" ", " ")
                self.assertIn(source.strip().casefold(), content)
                self.assertTrue(output.startswith("  "))
                self.assertTrue(output.endswith("  "))
                if key != "bold_raw":
                    self.assertNotRegex(output.casefold(),r"бля[дт]?")
                if key == "natural":
                    self.assertEqual(source,output)

    def test_matches_user_example_and_keeps_mood(self):
        self.assertIn("смЕшНоЕ",stylize("Смешное","funny"))
        self.assertTrue(any(x in stylize("Милое","cute") for x in ("♡","💕")))
        self.assertEqual(stylize("Тихо здесь","cold"),"тихо здесь")
        self.assertTrue(stylize("Это сильно","bold_raw").startswith(RAW_PREFIXES))

    def test_safe_and_unmodified_by_dictionary(self):
        for text in ("/start", ".dl text","Срочно, пожар","https://example.com/","привет @other",
                     "слово \"Цитата\"", "http://example.com посмотри", "Блять, это сильно"):
            self.assertEqual(stylize(text,"bold_raw"),text)
        with patch("daruv_corpus_reader.lookup", side_effect=AssertionError("not a live dependency")):
            result=stylize("Встретимся 08.12.2026 в 10:00","funny")
        self.assertIn("08.12.2026 в 10:00",result.casefold())

    def test_decorations_vary_without_randomly_changing_the_words(self):
        patterns={stylize(f"смешное {i}","funny").split()[0] for i in range(30)}
        self.assertGreaterEqual(len(patterns),2)
        self.assertEqual(stylize("смешное 5","funny"),stylize("смешное 5","funny"))

    def test_accents_are_inside_eligible_phrases_without_splitting_negation(self):
        src="Это смешное сообщение"
        funny=stylize(src,"funny")
        self.assertRegex(funny,"смЕшНоЕ [✦☆✧] соОбЩеНиЕ")
        self.assertRegex(stylize(src,"cute"),"смешное (♡|୨୧) сообщение")
        msg=stylize("Завтра один чек не нужен", "funny").casefold()
        self.assertIn("не нужен",msg)
