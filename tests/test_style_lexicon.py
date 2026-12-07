"""Regression cases for meaning, punctuation, and the size of the offline phrasebook."""
import unittest

import daruv_style_legacy as prefs
from daruv_style_lexicon import PHRASES


class StyleLexiconTests(unittest.TestCase):
    def test_curated_coverage(self):
        self.assertGreaterEqual(len(PHRASES.strip().splitlines()), 90)
        self.assertGreaterEqual(len(prefs.LEXICON), 270)
        self.assertEqual(len(prefs.STYLE_COLUMN),10)
        for key in prefs.STYLES:
            self.assertTrue(prefs.stylize("Подожди немного",key))

    def test_collocations_match_longest_and_have_distinct_tones(self):
        self.assertEqual(prefs.stylize("Спасибо за помощь! До завтра.", "bold"),
                         "Респект за помощь! Завтра увидимся.")
        self.assertEqual(prefs.stylize("Как прошёл день?", "lazy"), "Как день прошёл?")
        self.assertEqual(prefs.stylize("Проверю сейчас.", "cold"), "Проверю.")
        self.assertEqual(prefs.stylize("Мне не нравится.", "cold"), "Мне не нравится.")
        self.assertIn("хорошо понимаю", prefs.stylize("Я хорошо понимаю ответ.", "bold"))

    def test_protected_constructs_stay_literal_and_nothing_is_translated(self):
        sample = "Привет! @Daruv https://example.com/Hello sample@example.org «не спеши» `x=2` #тест"
        for style in prefs.STYLE_COLUMN:
            result = prefs.stylize(sample, style)
            for item in ("@Daruv","https://example.com/Hello","sample@example.org","«не спеши»","`x=2`","#тест"):
                self.assertIn(item,result,(style,item))
            self.assertEqual(prefs.stylize("https://example.com/ABC",style),"https://example.com/ABC")
            self.assertEqual(prefs.stylize("Short English message",style),"Short English message")
            self.assertEqual(prefs.stylize("/start",style),"/start")
            self.assertEqual(prefs.stylize("Срочно, мне плохо",style),"Срочно, мне плохо")

    def test_does_not_invent_replacements_for_unknown_words(self):
        text = "Загадочный флакон лежит на второй полке"
        for mode in ("cute","kind","gentle","bold","smart","confident","beautiful","cold","lazy"):
            self.assertIn(text,prefs.stylize(text,mode),mode)
        self.assertEqual(prefs.stylize(text,"funny").casefold(),text.casefold())
        self.assertEqual(prefs.stylize(text,"natural"),text)

    def test_examples_that_used_to_get_only_decorations(self):
        for incoming, bold, cute in [
            ("Здарвоо", "Йо", "Приветик"),
            ("Че как там?", "Ну как ты?", "Как ты там?"),
            ("Хаха!", "Я ору!", "Хи-хи!"),
            ("Ну ок", "Ну окей", "Окей, хорошо"),
            ("Ну ладно", "Да ладно уж", "Ну ладненько"),
            ("Хаха пошли", "Хаха, погнали", "Хи-хи, пойдём"),
        ]:
            with self.subTest(incoming=incoming):
                self.assertEqual(prefs.stylize(incoming,"bold"), bold)
                self.assertEqual(prefs.stylize(incoming,"cute"), cute)
        for text in ("Я", "Я какую", "Или от", "Тварь", "Тупой", "Ты тупой", "Аэродинамика"):
            for mode in prefs.STYLES:
                self.assertEqual(prefs.stylize(text,mode), text, (mode,text))
