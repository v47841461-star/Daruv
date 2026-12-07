"""The large, reproducible lexicon is actively used by the production stylist."""
import gzip
import unittest

import daruv_style_legacy as prefs
import daruv_style_bank as bank
from tools.build_style_bank import build


class StyleBankTests(unittest.TestCase):
    def test_release_asset_is_reproducible_unique_and_about_twenty_mb(self):
        raw, count = build()
        self.assertEqual(raw, gzip.decompress(bank.ASSET.read_bytes()))
        self.assertEqual(len(bank._load()), count)
        self.assertGreaterEqual(count, 100*294)
        self.assertGreaterEqual(len(raw), 20_000_000)
        self.assertLess(len(raw), 20_010_000)

    def test_keeps_the_object_deadline_and_request(self):
        self.assertIn(("скинь скриншот завтра"), bank._load())
        self.assertEqual(prefs.stylize("Скинь скриншот завтра!", "cute"),
                         "Пришли, пожалуйста, скриншот завтра!")
        self.assertEqual(prefs.stylize("Перепроверь макет сегодня", "cold"),
                         "Перепроверь макет сегодня")
        self.assertEqual(prefs.stylize("Отправлю файл после обеда.", "funny"),
                         "Закину файл после обеда.")

    def test_extends_to_unlisted_arguments_without_guessing_synonyms(self):
        self.assertEqual(prefs.stylize("Покажи мохнатого попугая", "gentle"),
                         "Если не трудно, покажи мохнатого попугая")
        self.assertIn("не отправляй", prefs.stylize("Не отправляй фото", "funny").casefold())
        self.assertEqual(prefs.stylize("проверь @Alex", "cold"), "проверь @Alex")
        self.assertEqual(prefs.stylize(".dl https://example.com", "cute"),
                         ".dl https://example.com")

    def test_slang_and_explicit_raw_style(self):
        self.assertEqual(prefs.stylize("Бро, это имба. Я ору!", "bold_raw"),
                         "Это охуенно. Я, блядь, не могу, это смешно!")
        self.assertIn("не пашет", prefs.stylize("нихуя не работает", "funny"))
        self.assertEqual(prefs.stylize("Что за хуйня?", "cold"), "Что это такое?")
        self.assertEqual(prefs.stylize("Я заебалась", "kind"), "Я без сил")
        self.assertEqual(prefs.stylize("Это круто!", "natural"), "Это круто!")
        self.assertNotIn("ху", prefs.stylize("Это круто!", "bold"))
        self.assertEqual(prefs.stylize("Срочно, пожар!", "bold_raw"), "Срочно, пожар!")
        self.assertEqual(prefs.stylize('Это имба! "Я ору"', "bold_raw"), 'Это имба! "Я ору"')
        self.assertEqual(prefs.stylize("Ты заебал", "bold_raw"), "Ты заебал")

    def test_slang_objects_questions_and_recipient_survive(self):
        self.assertEqual(prefs.stylize("Закинь голосовуху после стрима", "cute"),
                         "Пришли, пожалуйста, голосовуху после стрима")
        self.assertEqual(prefs.stylize("Можешь мне показать фото завтра?", "cute"),
                         "Можешь мне показать, пожалуйста, фото завтра?")
        self.assertEqual(prefs.stylize("Можешь мне показать фото завтра?", "bold_raw"),
                         "Можешь мне показать фото завтра?")

    def test_unknown_vocabulary_in_known_context_is_preserved(self):
        self.assertEqual(prefs.stylize("Можешь мне расшифровать хроматограмму?", "cute"),
                         "Можешь, пожалуйста, мне расшифровать хроматограмму?")
        self.assertEqual(prefs.stylize("Нихуя не врубаюсь в квантовую гармонику!", "kind"),
                         "Совсем не могу вникнуть в квантовую гармонику!")
        self.assertEqual(prefs.stylize("Если честно, спектрофотометр завис.", "confident"),
                         "Скажу прямо: спектрофотометр завис.")
        self.assertEqual(prefs.stylize("Биолюминесценция", "funny"), "Биолюминесценция")
