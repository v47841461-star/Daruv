"""The large, reproducible lexicon is actively used by the production stylist."""
import gzip
import unittest

import daruv_preferences as prefs
import daruv_style_bank as bank
from tools.build_style_bank import build


class StyleBankTests(unittest.TestCase):
    def test_release_asset_is_reproducible_unique_and_about_three_mb(self):
        raw, count = build()
        self.assertEqual(raw, gzip.decompress(bank.ASSET.read_bytes()))
        self.assertEqual(len(bank._load()), count)
        self.assertGreaterEqual(count, 100*294)
        self.assertGreaterEqual(len(raw), 3_000_000)
        self.assertLess(len(raw), 3_010_000)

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
        self.assertEqual(prefs.stylize("проверь @Alex", "cold"), "проверь @Alex.")
        self.assertEqual(prefs.stylize(".dl https://example.com", "cute"),
                         ".dl https://example.com")
