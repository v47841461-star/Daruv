"""Inline cards are generated locally and never include sensitive commands."""

import unittest
from xml.etree import ElementTree as ET

import daruv_inline as inline


class InlineCards(unittest.TestCase):
    def test_all_examples_and_aliases_can_be_previewed(self):
        for _, syntax, alias, _, examples, _ in inline.CATALOG:
            for example in [*examples, alias]:
                with self.subTest(command=example):
                    results = inline.suggestions(example)
                    self.assertEqual(len(results), 1)
                    card = results[0]
                    self.assertEqual(card.title, syntax)
                    self.assertTrue(1 <= len(card.description) <= 105)
                    self.assertLessEqual(len(card.id.encode()), 64)
                    self.assertEqual(card.input_message_content.parse_mode, "HTML")
                    self.assertTrue(card.input_message_content.link_preview_options.is_disabled)
                    ET.fromstring(f"<message>{card.input_message_content.message_text}</message>")

    def test_hug_inline_video_and_safe_text_fallback(self):
        card = inline.suggestions(".обнять Я <3", public_url="https://daruv.example/app?private=1")[0]
        self.assertEqual(card.type, "mpeg4_gif")
        self.assertEqual(card.mpeg4_url, "https://daruv.example/hug.mp4")
        self.assertEqual(card.thumbnail_url, "https://daruv.example/hug-cover.jpg")
        self.assertIn("Я &lt;3", card.caption)
        self.assertNotIn("private", card.model_dump_json())
        for base in ("", "http://example.test", "https://user:pass@example.test"):
            result = inline.suggestions(".hug", public_url=base)[0]
            self.assertEqual(result.type, "article")
            self.assertIn("Обнимаю!", result.input_message_content.message_text)
        self.assertFalse(inline.suggestions(".hug " + "x" * 101))

    def test_typing_prefix_is_not_a_search_in_hidden_instructions(self):
        self.assertEqual(len(inline.suggestions("")), len(inline.DEFAULTS))
        self.assertEqual(len(inline.suggestions(".")), len(inline.DEFAULTS))
        for text, expected in ((".дол", "debt"), ("счет", "split"), ("часовые пояса", "meet"),
                               ("пОДеЛИТЬ на команды", "teams"), ("раскладка", "layout")):
            with self.subTest(text=text):
                result = inline.suggestions(text)
                self.assertTrue(result[0].title.startswith("." + expected))
        self.assertEqual(len(inline.suggestions(".дол")), 1)
        self.assertFalse(inline.suggestions(".личный"))
        self.assertFalse(inline.suggestions(".calc 1/0"))
        self.assertFalse(inline.suggestions(".quote " + "а" * 256))

    def test_spoiler_answer_and_live_text_stay_out_of_keyboard(self):
        secret = "Не показывай на кнопке"
        card = inline.suggestions(".спойлер " + secret)[0]
        self.assertIn(secret, card.input_message_content.message_text)
        self.assertNotIn(secret, card.description)
        self.assertNotIn(secret, card.title)
        self.assertNotIn(secret, card.reply_markup.model_dump_json())
        self.assertIn("Скрытый текст", inline.suggestions(".spoiler")[0].description)
        quiz = inline.suggestions(".quiz логика")[0]
        answer = ET.fromstring(f"<m>{quiz.input_message_content.message_text}</m>").findtext("tg-spoiler")
        self.assertTrue(answer)
        self.assertNotIn(answer, quiz.description)

    def test_inline_has_no_private_tools_or_provider_actions(self):
        for private in ("pass", "пароль", "tr", "tts", "stt", "dl", "photo", "geo", "save", "mute", "spam"):
            with self.subTest(command=private):
                self.assertEqual(inline.suggestions("." + private + " закрытые данные"), [])
        button = inline.choose_chat(".quiz")
        self.assertTrue(button.allow_user_chats)
        self.assertTrue(button.allow_group_chats)
        self.assertFalse(button.allow_channel_chats)

    def test_user_markup_escaped_and_example_reuse_is_neutral(self):
        result = inline.suggestions(".quote <b>слова & символы</b>")[0]
        self.assertIn("&lt;b&gt;слова &amp; символы&lt;/b&gt;", result.input_message_content.message_text)
        self.assertIn("Текстовая цитата", result.description)
        self.assertNotIn("слова", result.reply_markup.model_dump_json())
