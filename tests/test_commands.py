"""Offline command catalog, Telegram routing, animation and download tests."""

import asyncio
import importlib.util
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import daruv_commands as tools
import daruv_voice as voice

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 30, 22, 0, tzinfo=UTC)


class LocalCommands(unittest.TestCase):
    def test_every_visible_example_is_valid_and_has_an_alias(self):
        self.assertEqual(len(tools.ALIASES), 2 * len(tools.CATALOG))
        for category, syntax, alias, description, examples, plus in tools.CATALOG:
            self.assertIn(category, ("tools", "txt", "fun"))
            self.assertEqual(plus, 0)
            self.assertTrue(description)
            name = syntax.split()[0][1:]
            self.assertEqual(tools.ALIASES[alias], name)
            self.assertTrue(examples)
            for example in examples:
                with self.subTest(example=example):
                    cmd, _, value = example.partition(" ")
                    self.assertEqual(tools.ALIASES[cmd], name)
                    html = tools.render(name, value, now=NOW, rng=random.Random(1))
                    self.assertTrue(html)
                    self.assertLessEqual(len(html.encode("utf-16-le")), 7800)
                    ET.fromstring(f"<telegram>{html}</telegram>")

    def test_safe_calc(self):
        for expression, expected in (
            ("0.1 + 0.2", "0.3"), ("-3^2", "-9"), ("(2,5 + 1,5) × 2", "8"),
            ("sqrt(16)+2^3", "12"), ("round(1.234, 2)", "1.23"),
            ("5:2", "2.5"), ("-8//3", "-3"), ("-8 % 3", "1"),
            ("sin(π/2)", "1"), ("(1/3)*3", "1"), ("2^-3", "0.125"),
            ("log(8, 2)", "3"), ("1e-3", "0.001"), ("1−2", "-1"),
            ("1,5 + round(2.125, 2)", "3.62"), ("round(3,14159; 2)", "3.14"),
            ("round(log(100,10)+1,25; 2)", "3.25"), ("log(0,5; 2)", "-1"),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(tools.safe_calc(expression), expected)

    def test_calculator_rejects_non_arithmetic_and_bounds_resources(self):
        for raw in (
            "", "1/0", "√", "1+" * 80 + "1", "10^10^10", "(2**150)**150",
            "sqrt(-1)", "true+2", "pi.__class__", 'open("x")', "(1,2,3)", "[1,2]",
            "1j+1", "1e999", "(-1)^0.5", "round(1, 1000000000000)", "abs()",
            "1 # comment", "123456789012345678901234567890", "10^(-900)", "log(0)",
            "1;2", "sqrt(1;2)", "round(1;2;3)",
        ):
            with self.subTest(raw=raw), self.assertRaises(tools.UsageError):
                tools.safe_calc(raw)

    def test_split_tip_rounding_and_total(self):
        result = tools.render("split", "1500 4 10%")
        self.assertIn("412,50", result)
        self.assertIn("1 650,00", result)
        self.assertIn("1 чел. × 333,34\n2 чел. × 333,33", tools.render("split", "1000 3"))
        self.assertIn("0,06", tools.render("split", "0,05 1 10"))
        self.assertIn("90,25", tools.render("pct", "9.75% 100"))
        self.assertIn("1 192", tools.render("pct", "20 % 1 490 ₽"))
        self.assertIn("55,00", tools.render("split", "100 2 10 %"))
        for raw in ("10 0", "5 -4", "0 3", "nan 4", "1e8 4", "6 4 101", "30 5 -1", "1,005 2", "1 4 2 3"):
            with self.subTest(raw=raw), self.assertRaises(tools.UsageError):
                tools.render("split", raw)

    def test_debts_conserve_every_cent(self):
        rng = random.Random(7003)
        for _ in range(1500):
            paid = [rng.randint(0, 100_000_000) for _ in range(rng.randint(2, 20))]
            original = sum(paid)
            transfers = tools._settlements(paid)
            self.assertLess(len(transfers), len(paid))
            for debtor, creditor, amount in transfers:
                self.assertGreater(amount, 0)
                self.assertNotEqual(debtor, creditor)
                paid[debtor] += amount
                paid[creditor] -= amount
            self.assertEqual(sum(paid), original)
            self.assertLessEqual(max(paid)-min(paid), 1)
        self.assertIn("Лиза → Аня · <b>450,00</b>", tools.render("debt", "Аня 900 | Лев 450 | Лиза 0"))
        self.assertIn("в расчёте", tools.render("debt", "Аня 0 | Лев 0"))
        for raw in ("Лев 45", "Коля 30|КОЛЯ 20", "Аня -1 | Ира 2", "Аня | Ира 4", "Аня 2 | \u200bЯ 1"):
            with self.subTest(raw=raw), self.assertRaises(tools.UsageError):
                tools.render("debt", raw)

    def test_receipts_preserve_thousands_and_reject_ambiguous_boundaries(self):
        for sep in (" ", "\u00a0", "\u202f"):
            with self.subTest(separator=sep):
                total = tools.render("debt", f"Аня 1{sep}500,75 ₽ | Лев 0")
                self.assertIn("Общие расходы · 1 500,75", total)
                self.assertIn("Лев → Аня · <b>750,37</b>", total)
                self.assertIn("550,00", tools.render("split", f"1{sep}500 ₽ 3 10%"))
        self.assertIn("Гость 2", tools.render("debt", "Гость 2 = 1 500 | Лев = 0"))
        self.assertIn("550,00", tools.render("split", "1 500 3 10%"))
        self.assertIn("Всего <b>1,03</b>", tools.render("split", "1 500 3%"))
        for command, text in (
            ("split", "1 500 3"),
            ("split", "1,005 ₽ 2"),
            ("debt", "Аня 1 000 000 000 000 | Лев 0"),
            ("debt", "Аня 1 20 | Лев 0"),
        ):
            with self.subTest(text=text), self.assertRaises(tools.UsageError):
                tools.render(command, text)

    def test_cities_with_dst_repeated_and_missing_hour(self):
        winter = tools.render("meet", "31.12.2026 19:00 Москва | Лондон | Токио")
        self.assertIn("16:00</b> · Лондон", winter)
        self.assertIn("01:00</b> · Токио · пт, 01.01.2027", winter)
        self.assertIn("17:00</b> · Лондон", tools.render("meet", "01.07.2026 19:00 Москва | Лондон"))
        self.assertIn("00:30", tools.render("meet", "19:00 UTC | UTC+5:30"))
        self.assertEqual(tools.local_time("в Новой Зеландии", NOW)[0].hour, 11)
        self.assertEqual(tools.local_time("UTC-04:30", NOW)[0].minute, 30)
        self.assertEqual(tools.local_time("в Питере", NOW)[1], "Санкт-Петербург")
        self.assertEqual(tools.local_time("в Астане", NOW)[1], "Астана")
        # Destination hour repeats, the offset tells callers which instance.
        first = tools.render("meet", "01.11.2026 05:30 UTC | Нью-Йорк")
        second = tools.render("meet", "01.11.2026 06:30 UTC | Нью-Йорк")
        self.assertIn("01:30</b> · Нью-Йорк", first)
        self.assertIn("01:30</b> · Нью-Йорк", second)
        self.assertIn("UTC-4", first)
        self.assertIn("UTC-5", second)
        for raw in (
            "08.03.2026 02:30 Нью-Йорк | Москва", "01.11.2026 01:30 Нью-Йорк | Москва",
            "28:60 Москва | UTC", "19:00 Москва | UTC+14:30", "20:00 UTC | Mars",
            "12:30 UTC", "29.02.2025 19:00 Москва | Токио",
        ):
            with self.subTest(raw=raw), self.assertRaises(tools.UsageError):
                tools.render("meet", raw, now=NOW)

    def test_calendar_and_focus(self):
        self.assertIn("1 дн.", tools.render("days", "01.01", now=NOW))
        self.assertIn("29.02.2028", tools.render("days", "29.02", now=NOW))
        self.assertIn("2 дн.", tools.render("days", "28.02.2024 01.03.2024"))
        self.assertIn("26 лет", tools.render("age", "25.12.2000", now=NOW))
        self.assertIn("2026", tools.render("year", now=NOW))
        near_midnight = datetime(2026, 12, 31, 20, 59, 59, tzinfo=UTC)
        self.assertIn("1 сек.", tools.render("year", now=near_midnight))
        self.assertIn("00:20 (+1 дн.)", tools.render("focus", "23:30 2х40 10"))
        self.assertNotIn("пауз", tools.render("focus", "12:00 1x30"))
        for name, value in [("age", "01.01.3030"), ("days", "31.11"), ("focus", "20:00 0x10 5")]:
            with self.assertRaises(tools.UsageError):
                tools.render(name, value, now=NOW)

    def test_units(self):
        for raw, expected in (
            ("72 км/ч м/с", "20 м/с"), ("1,5ч в мин", "90 мин"), ("0 C F", "32 °F"),
            ("32 F C", "0 °C"), ("0 K C", "-273,15 °C"), ("1 GB MB", "1 000 МБ"),
            ("1 GiB MiB", "1 024 МиБ"), ("1 миля м", "1 609,344 м"),
            ("1 миля м", "1 миля"), ("5 футов дюймы", "60 дюймов"),
            ("1,5 л мл", "1 500 мл"), ("6 соток м2", "600 м²"),
            ("1 га км²", "0,01 км²"), ("1 ч с", "3 600 с"), ("32 F С", "0 °C"),
        ):
            with self.subTest(raw=raw):
                self.assertIn(expected, tools.render("convert", raw))
        for invalid in ("1 кг м", "-1 K C", "100 C", "13 рыб шаурма"):
            with self.assertRaises(tools.UsageError):
                tools.render("convert", invalid)

    def test_text_replies_and_markup(self):
        self.assertEqual(tools.render("layout", reply="Ghbdtn!"), "Привет!")
        self.assertEqual(tools.render("layout", "Руддщ", reply="ignored"), "Hello")
        self.assertEqual(tools.render("layout", "Ghbdtn @username https://t.me/abc"),
                         "Привет @username https://t.me/abc")
        self.assertEqual(tools.render("clean", "   Как  дела  ?\n\n\n  Ок   !"), "Как дела?\n\nОк!")
        self.assertEqual(tools.render("translit", "Щука и ёжик"), "Shchuka i yozhik")
        self.assertIn("Слов · 2", tools.render("words", "Санкт-Петербург радует!"))
        self.assertEqual(tools.render("list", "Ключи, деньги, ключи").count("▫️"), 2)
        self.assertEqual(tools.render("list", "Чай,2 булочки, 1,5 л воды").count("▫️"), 3)
        self.assertIn(tools.render("pick", "1,5 или 2,5"), ("🎯 Выбираю <b>1,5</b>", "🎯 Выбираю <b>2,5</b>"))
        self.assertEqual(tools.render("morse", "SOS"), "<code>... --- ...</code>")
        bits = tools.render("bin", "Привет").removeprefix("<code>").removesuffix("</code>")
        self.assertEqual(tools.render("bin", bits), "<code>Привет</code>")
        family = "👩‍👩‍👧"
        bits = ET.fromstring(tools.render("bin", family)).text
        self.assertEqual(tools.render("bin", bits), f"<code>{family}</code>")
        self.assertEqual(len(tools.render("bin", "a" * 432)), 3900)
        with self.assertRaises(tools.UsageError):
            tools.render("bin", "a" * 433)
        for name in ("clean", "list", "quote", "story", "spoiler", "rate", "clap"):
            res = tools.render(name, "<i>Вася & Петя</i>")
            self.assertIn("&lt;i&gt;", res)
            ET.fromstring(f"<result>{res}</result>")
        for name, text in (("quote", "Я"*281), ("bin", "00000000"), ("bin", "Да"*150),
                           ("spoiler", "😀"*2100), ("clean", "&"*1500), ("list", "a"*4200)):
            with self.assertRaises(tools.UsageError):
                tools.render(name, text)

    def test_roman_roundtrip(self):
        for n in range(1, 4000):
            roman = tools._roman_value(n)
            self.assertEqual(tools.render("rom", roman), f"{roman} = <b>{n}</b>")
        for invalid in ("IIII", "XXXX", "MIM", "0", "4000"):
            with self.assertRaises(tools.UsageError):
                tools.render("rom", invalid)

    def test_quote_card_uses_brand_font_and_preserves_paragraphs(self):
        import base64

        from PIL import Image, ImageFont

        self.assertEqual(tools._quote_font_data(), (ROOT / "web/manrope.woff2").read_bytes())
        sample = "Главный план на сегодня — успеть пожить."
        fake_font = SimpleNamespace(getlength=len)
        lines = tools._quote_lines("Снова в пути\n\nПоделись новостью", fake_font, 8)
        self.assertEqual(lines[:3], ["Снова", "в пути", ""])
        self.assertEqual(" ".join(" ".join(lines).split()), "Снова в пути Поделись новостью")
        logo = "data:image/png;base64," + base64.b64encode((ROOT / "web/logo.png").read_bytes()).decode()
        for text, author in (("", ""), (" ", ""), ("\u200b", ""), ("Привет", "Имя\nДругое"),
                             ("А" * 281, ""), ("Привет 🫶", "")):
            with self.subTest(text=text, author=author):
                self.assertIsNone(tools.quote_card(text, logo, author))
        with patch.object(ImageFont, "truetype", side_effect=OSError("no fonts")):
            self.assertIsNone(tools.quote_card(sample, logo))
        card = tools.quote_card(sample, logo)
        if card is None:
            self.skipTest("FreeType has no compatible font")
        with Image.open(BytesIO(card)) as result:
            self.assertEqual(result.format, "PNG")
            self.assertEqual(result.width, 1080)
            self.assertGreaterEqual(result.height, 510)
            self.assertLessEqual(result.height, 1100)

    def test_teams_no_repetition_and_fun(self):
        names = [f"Гость-{i:02d}" for i in range(17)]
        output = tools.render("teams", "4", reply="\n".join(names), rng=random.Random(35))
        for name in names:
            self.assertEqual(output.count(name), 1)
        self.assertEqual(sorted(line.count("Гость-") for line in output.splitlines()[1:]), [4, 4, 4, 5])
        self.assertIn("спойлер", tools.render("quiz", "эмодзи"))
        self.assertIn("<tg-spoiler>", tools.render("quiz", "логика"))
        for name, raw in (("teams", "3 А | Б"), ("pick", "A"), ("teams", "2 А | А"),
                          ("rand", "2.3"), ("roll", "0d5"), ("roll", "17d0"), ("quiz", "нет")):
            with self.assertRaises(tools.UsageError):
                tools.render(name, raw)


class CommandRouting(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        script = Path(root.name) / "bot.py"
        shutil.copyfile(ROOT / "bot.py", script)
        spec = importlib.util.spec_from_file_location("_commands_test_bot", script)
        cls.app = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.app
        cls.addClassCleanup(sys.modules.pop, spec.name)
        with patch.dict(os.environ, {
            "DARUV_DATA_DIR": root.name, "DB_PATH": "daruv.db", "BACKUP_DIR": "backups",
            "DARUV_ALLOW_NEW_DATABASE": "1", "DARUV_REQUIRE_EXISTING_DB": "0", "LEGACY_DB_PATH": "",
            "DARUV_AUTO_INSTALL": "0", "BOT_TOKEN": "", "MINIAPP_URL": "", "DARUV_ADMIN_ID": "999",
        }):
            spec.loader.exec_module(cls.app)
        cls.db = cls.app.db
        cls.addClassCleanup(cls.db.conn.close)
        assert cls.app.STORAGE.db_path.parent == Path(root.name).resolve()

    def setUp(self):
        self.uid = 6701
        self.peer = 8702
        self.business = "business"
        self.bot = AsyncMock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=28)
        self.app.PACK_COOLDOWN.clear()
        with self.db.conn:
            for table in ("users", "dl_usage", "daruv_activity"):
                self.db.conn.execute(f"DELETE FROM {table}")
        self.db.upsert_user(self.uid, "friend", "Миша")
        self.db.set_connection(self.uid, self.business, True)

    def message(self, text, *, dm=False, reply=None):
        return SimpleNamespace(
            text=text, reply_to_message=reply, business_connection_id=None if dm else self.business,
            chat=SimpleNamespace(id=self.uid if dm else self.peer, type="private", username="peer", full_name="Лиза"),
            from_user=SimpleNamespace(id=self.uid, username="friend", full_name="Миша", is_bot=False),
            message_id=25, has_protected_content=False, sender_business_bot=None, answer=AsyncMock(),
        )

    def test_aliases_and_commands_dont_collide(self):
        combined = set(self.app.PACK_ALIASES) | set(self.app.FREE_EFFECT_ALIASES) | set(self.app.DL_ALIASES)
        self.assertTrue(set(self.app.FREE_ALIASES).isdisjoint(combined))
        for alias in self.app.FREE_ALIASES:
            raw = self.app.normalize_dot_command(f". {alias[1:].upper()} 1 2")
            self.assertEqual(self.app.split_owner_command(raw), (alias, "1 2"))
            self.assertFalse(self.app.is_plus_command(alias))
            self.assertTrue(self.app._is_private_tool(self.message(raw, dm=True)))
        self.assertEqual(self.app.split_owner_command(".mute10m"), (".mute", "10m"))
        self.assertEqual(self.app.split_owner_command(".ttstory"), (".ttstory", ""))
        for raw in ("", ".calc.exe", ".стоп", ".фото", ".dl ссылка", ".ремонт"):
            self.assertFalse(self.app._is_private_tool(self.message(raw, dm=True)))

    async def test_private_usage_only_after_delivery(self):
        message = self.message(".calc 4 + 1", dm=True)
        with patch.object(self.app, "check_user_subscriptions", AsyncMock(return_value=(True, []))):
            await self.app.private_free_command(self.message(".split 7", dm=True), self.bot)
            self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM daruv_activity").fetchone()[0], 0)
            await self.app.private_free_command(message, self.bot)
        self.assertEqual(self.bot.send_message.await_args.kwargs["text"], "= <b>5</b>")
        self.assertNotIn("business_connection_id", self.bot.send_message.await_args.kwargs)
        count = self.db.conn.execute(
            "SELECT COUNT(*) FROM daruv_activity WHERE user_id=? AND stage='used_tool'", (self.uid,)
        ).fetchone()[0]
        self.assertEqual(count, 1)

    async def test_private_gate_and_maintenance(self):
        message = self.message(".quiz", dm=True)
        with patch.object(self.app, "check_user_subscriptions", AsyncMock(return_value=(False, []))), \
                patch.object(self.app, "build_sub_gate_screen", return_value=("Подпишись", None, None)), \
                patch.object(self.app, "render_screen", AsyncMock()) as render:
            await self.app.private_free_command(message, self.bot)
            render.assert_awaited_once()
            self.bot.send_message.assert_not_awaited()
        with patch.object(self.app, "is_maintenance_blocked", return_value=True):
            await self.app.private_free_command(message, self.bot)
            message.answer.assert_awaited_once()
            self.bot.send_message.assert_not_awaited()

    async def test_business_owner_routes_to_connected_chat(self):
        with patch.object(self.app, "ensure_business_access", AsyncMock(return_value=True)):
            await self.app.on_business_message(self.message(".раскладка Ghbdtn!"), self.bot)
        self.bot.delete_business_messages.assert_awaited_once()
        args = self.bot.send_message.await_args.kwargs
        self.assertEqual(args["chat_id"], self.peer)
        self.assertEqual(args["business_connection_id"], self.business)
        self.assertEqual(args["text"], "Привет!")

    async def test_owner_only_password_and_private_usage_hint(self):
        result = await self.app.handle_free_command(
            self.bot, self.message(".pass 24"), self.uid, self.business, self.peer, "pass", "24", "",
        )
        self.assertTrue(result)
        args = self.bot.send_message.await_args.kwargs
        self.assertEqual(args["chat_id"], self.uid)
        self.assertNotIn("business_connection_id", args)
        self.assertTrue(args["protect_content"])
        secret = args["reply_markup"].inline_keyboard[0][0].copy_text.text
        self.assertEqual(len(secret), 24)
        self.assertIn(f"<tg-spoiler>{secret}</tg-spoiler>", args["text"])
        self.assertNotIn("<code>", args["text"])
        self.assertFalse(await self.app.handle_free_command(
            self.bot, self.message(".calc nope"), self.uid, self.business, self.peer, "calc", "nope", "",
        ))
        self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)
        self.assertIn(".calc ", self.bot.send_message.await_args.args[1])
        self.assertNotIn("nope", self.bot.send_message.await_args.args[1])

    async def test_hug_in_private_and_business_uses_one_cached_animation(self):
        self.bot.id = 333
        self.bot.send_animation.return_value = SimpleNamespace(animation=SimpleNamespace(file_id="reusable"))
        reply = self.message("Только для меня")
        reply.has_protected_content = True
        async def send(bc=None, arg=""):
            return await self.app.handle_free_command(self.bot, self.message(".hug", reply=reply),
                                                      self.uid, bc, self.peer if bc else self.uid, "hug", arg, "")
        with patch.dict(self.app._HUG_FILES, clear=True):
            self.assertTrue(await send())
            first = self.bot.send_animation.await_args.kwargs
            self.assertNotIn("business_connection_id", first)
            self.assertTrue(first["animation"].data[4:8] == b"ftyp")
            self.assertIn("Обнимаю!", first["caption"])
            self.assertNotIn(reply.text, first["caption"])
            self.assertTrue(await send(self.business, "<3 & я"))
            second = self.bot.send_animation.await_args.kwargs
            self.assertEqual(second["animation"], "reusable")
            self.assertEqual(second["business_connection_id"], self.business)
            self.assertEqual(second["chat_id"], self.peer)
            self.assertIn("&lt;3 &amp; я", second["caption"])
            self.bot.send_message.assert_not_awaited()
            self.bot.send_animation.side_effect = self.app.TelegramBadRequest(method=None, message="not allowed")
            self.assertTrue(await send(self.business))
            self.assertIn("Обнимаю!", self.bot.send_message.await_args.kwargs["text"])
            self.assertFalse(await send(self.business, "я" * 101))
            self.assertEqual(self.bot.send_animation.await_count, 3)
            self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)

    async def test_quotes_and_protected_replies(self):
        reply = self.message("Чай с лимоном")
        query = self.message(".quote", reply=reply)
        reply.has_protected_content = True
        result = await self.app.handle_free_command(
            self.bot, query, self.uid, self.business, self.peer, "quote", "", "",
        )
        self.assertFalse(result)
        self.bot.send_photo.assert_not_awaited()
        reply.has_protected_content = False
        with patch.object(self.app, "render_quote_png", return_value=None):
            await self.app.handle_free_command(self.bot, query, self.uid, self.business, self.peer, "quote", "", "")
        self.assertEqual(self.bot.send_message.await_args.kwargs["text"], "<blockquote>Чай с лимоном</blockquote>")
        self.assertIsNone(self.app.render_quote_png("🌸"))
        card = self.app.render_quote_png("Проверяем Дарув")
        if card:
            from PIL import Image
            image = Image.open(BytesIO(card))
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.width, 1080)
            self.assertGreaterEqual(image.height, 510)

    async def test_animated_message_escapes_edits_and_stops(self):
        with patch.object(asyncio, "sleep", AsyncMock()):
            await self.app.run_spam_effect(self.bot, self.business, self.peer, "Я <3 & чипсы!")
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_count, 3)
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["text"], "Я &lt;3 &amp; чипсы!")
        for call in self.bot.edit_message_text.await_args_list:
            self.assertEqual(call.kwargs["message_id"], 28)
            self.assertEqual(call.kwargs["business_connection_id"], self.business)
        self.bot.reset_mock()
        key = (self.uid, self.peer)
        await self.app.handle_free_effect(
            self.bot, self.message(".spam"), self.uid, self.business, self.peer, "spam", "", "",
        )
        effect = self.app.ACTIVE_FX_TASKS[key]
        await asyncio.sleep(0)
        with patch.object(self.app, "ensure_business_access", AsyncMock(return_value=True)), \
                patch.object(self.app, "send_temp_business_notice", AsyncMock()):
            await self.app.on_business_message(self.message(".stop"), self.bot)
            await asyncio.gather(effect, return_exceptions=True)
        self.assertTrue(effect.cancelled())
        self.assertNotIn(key, self.app.ACTIVE_FX_TASKS)
        self.bot.edit_message_text.assert_not_awaited()
        await self.app.handle_free_effect(
            self.bot, self.message(".spam"), self.uid, self.business, self.peer, "spam", "", "",
        )
        self.assertNotIn(key, self.app.ACTIVE_FX_TASKS)
        self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)

    async def test_stopping_a_new_effect_cannot_cancel_its_replacement(self):
        key = (self.uid, self.peer)
        self.app._register_fx_task(*key, asyncio.sleep(20))
        first = self.app.ACTIVE_FX_TASKS[key]
        self.app._register_fx_task(*key, asyncio.sleep(20))
        second = self.app.ACTIVE_FX_TASKS[key]
        await asyncio.gather(first, return_exceptions=True)
        self.assertTrue(first.cancelled())
        self.assertIs(self.app.ACTIVE_FX_TASKS[key], second)
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
        self.assertNotIn(key, self.app.ACTIVE_FX_TASKS)

    async def test_haha_uses_one_message_plus_reaction(self):
        self.app.HAHA_STICKERS["list"] = ["fun"]
        with patch.object(asyncio, "sleep", AsyncMock()):
            await self.app.run_haha_effect(self.bot, self.business, self.peer, self.uid, 28)
        self.bot.send_message.assert_awaited_once()
        self.bot.set_message_reaction.assert_awaited_once()
        self.bot.send_sticker.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["text"].count("ХА"), 20)

    def test_recognize_supported_shared_urls(self):
        pick = self.app._dl_find_link
        self.assertEqual(pick("Смотри «vm.tiktok.com/abc/»"), ("https://vm.tiktok.com/abc/", "tiktok"))
        self.assertEqual(pick("https://example.com", "https://youtu.be/demo!"), ("https://youtu.be/demo", "youtube"))
        self.assertEqual(pick("https://www.PINTEREST.COM/pin/21")[1], "pinterest")
        for raw in ("https://tiktok.com.example.com", "https://name@youtube.com/x", "http://@youtu.be/a",
                    "https://user:pass@vm.tiktok.com/x", "https://example.com/foo/tiktok.com/bar/",
                    "https://youtube.com:4343/foo", "https://www.youtube.com\\foo", "javascript:youtu.be/y"):
            self.assertIsNone(pick(raw))
        addresses = [(None, None, None, None, ("127.0.0.1", 80))]
        with patch.object(self.app.socket, "getaddrinfo", return_value=addresses), self.assertRaises(ValueError):
            self.app._dl_check_public("https://tiktok.com")

    def test_public_carousel_order_errors_and_opt_in(self):
        post = {"imagePost": {"images": [
            {"imageURL": {"urlList": [f"https://example.com/{n}.jpeg"]}} for n in (3, 1, 2)
        ]}}
        def page():
            data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": post}}}}
            return '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">' + json.dumps(data) + "</script>"
        self.assertEqual(self.app._dl_tiktok_photos(page()), [f"https://example.com/{n}.jpeg" for n in (3, 1, 2)])
        post["privateItem"] = True
        with self.assertRaises(ValueError):
            self.app._dl_tiktok_photos(page())
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"DARUV_TIKWM": "0"}), \
                patch.object(self.app, "_dl_fetch", return_value=(b"", "text/html")) as fetch:
            self.assertEqual(self.app._dl_photo_fallback("https://vm.tiktok.com/abc/", "tiktok", folder), [])
            self.assertEqual(fetch.call_count, 1)
            with patch.dict(os.environ, {"DARUV_TIKWM": "1"}):
                self.app._dl_photo_fallback("https://vm.tiktok.com/abc/?secret=123#token", "tiktok", folder)
            self.assertIn("tikwm.com", fetch.call_args.args[0])
            self.assertNotIn("secret", fetch.call_args.args[0])
            self.assertNotIn("token", fetch.call_args.args[0])

    async def test_carousel_one_album_one_quota_charge(self):
        def run(url, service, folder):
            self.assertEqual(service, "tiktok")
            return [("photo", str(Path(folder)/f"fake{n}.png")) for n in range(3)]
        with patch.object(self.app, "_dl_run", side_effect=run):
            await self.app.handle_download(self.bot, self.uid, self.peer, self.business, ".dl", "vm.tiktok.com/demo/")
        self.bot.send_media_group.assert_awaited_once()
        self.bot.send_photo.assert_not_awaited()
        media = self.bot.send_media_group.await_args.kwargs["media"]
        self.assertEqual(len(media), 3)
        self.assertTrue(media[0].caption and not media[1].caption)
        self.assertEqual(self.app.dl_used_today(self.uid), 1)
        self.assertNotIn(self.uid, self.app.DL_BUSY)
        self.bot.delete_business_messages.assert_awaited_once()

    def test_tiktok_fallback_real_slide_formats_and_order(self):
        from PIL import Image

        def picture(color, fmt):
            out = BytesIO()
            Image.new("RGB", (32, 32), color).save(out, fmt)
            return out.getvalue()

        Image.init()
        urls = [f"https://cdn.example.org/{n}" for n in (5, 2, 3, 4, 2, 1)]
        item = {"imagePost": {"images": [{"imageURL": {"urlList": [url]}} for url in urls]}}
        post = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"statusCode": 0, "itemInfo": {"itemStruct": item}}}}
        page = f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">{json.dumps(post)}</script>'
        link = "https://vm.tiktok.com/demo/"
        responses = {
            link: (page.encode(), "text/html"),
            urls[0]: (picture("red", "PNG"), "image/png"),
            urls[1]: (picture("green", "WEBP" if "WEBP" in Image.SAVE else "JPEG"), "image/webp"),
            urls[2]: (b"<html>login</html>", "image/jpeg"),
            urls[3]: (picture("black", "PNG"), "text/html"),
            urls[-1]: (picture("blue", "JPEG"), "image/jpeg"),
        }
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(self.app, "_dl_fetch", side_effect=lambda url, limit: responses[url]) as fetch:
            assets = self.app._dl_photo_fallback(link, "tiktok", folder)
            self.assertEqual(fetch.call_count, len(responses))
            self.assertEqual([kind for kind, path in assets], ["photo"] * 3)
            for idx, (_, path) in enumerate(assets):
                with Image.open(path) as slide:
                    self.assertEqual(slide.format, "JPEG")
                    pixel = slide.getpixel((4, 4))
                    self.assertEqual(pixel.index(max(pixel)), idx)

    def test_video_downloader_configures_supplied_ffmpeg_and_rejects_private_posts(self):
        link = "https://vm.tiktok.com/demo/"
        engine = MagicMock()

        def download(urls):
            engine.call_args.args[0]["match_filter"]({"availability": "private"})

        engine.return_value.__enter__.return_value.download.side_effect = download
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict(sys.modules, {"yt_dlp": SimpleNamespace(YoutubeDL=engine)}), \
                patch.object(self.app, "_pk_ffmpeg", return_value="/test/bin/ffmpeg"), \
                patch.object(self.app, "_dl_check_public"), patch.object(self.app, "_dl_fetch") as fetch:
            self.assertEqual(self.app._dl_run(link, "tiktok", folder), [])
            engine.return_value.__enter__.return_value.download.assert_called_once_with([link])
            fetch.assert_not_called()
        # Keep assertions outside the plugin callback. The bot deliberately
        # catches downloader exceptions and should not mask a test failure.
        options = engine.call_args.args[0]
        self.assertEqual(options["ffmpeg_location"], "/test/bin/ffmpeg")
        self.assertIsNotNone(options["match_filter"]({"availability": "private"}))
        self.assertIsNotNone(options["match_filter"]({"is_live": True}))
        self.assertIsNotNone(options["match_filter"]({"duration": 901}))
        self.assertIsNone(options["match_filter"]({"availability": "public", "duration": 31}))

    async def test_disconnecting_during_download_aborts_delivery_and_quota(self):
        started = threading.Event()
        release = threading.Event()

        def download(url, service, folder):
            started.set()
            release.wait(timeout=4)
            return [("photo", str(Path(folder) / "not-delivered.jpg"))]

        with patch.object(self.app, "_dl_run", side_effect=download):
            task = asyncio.create_task(self.app.handle_download(
                self.bot, self.uid, self.peer, self.business, ".dl", "vm.tiktok.com/demo/",
            ))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                self.db.set_connection(self.uid, None, False)
            finally:
                release.set()
                await task
        self.assertEqual(self.app.dl_used_today(self.uid), 0)
        self.assertNotIn(self.uid, self.app.DL_BUSY)
        self.bot.send_photo.assert_not_awaited()
        self.bot.send_media_group.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()  # the initial status only

    async def test_private_download_ignores_protected_or_external_reply(self):
        reply = self.message("https://vm.tiktok.com/demo/", dm=True)
        command = self.message(".dl", dm=True, reply=reply)
        with patch.object(self.app, "check_user_subscriptions", AsyncMock(return_value=(True, []))), \
                patch.object(self.app, "_dl_run") as download:
            reply.has_protected_content = True
            await self.app.on_private_download(command, self.bot)
            reply.has_protected_content = False
            reply.chat.id += 1
            await self.app.on_private_download(command, self.bot)
            download.assert_not_called()

    async def test_failed_download_never_costs_quota(self):
        with patch.object(self.app, "_dl_run", side_effect=ValueError("too big")):
            await self.app.handle_download(self.bot, self.uid, self.uid, None, ".dl", "https://youtu.be/example")
        self.assertEqual(self.app.dl_used_today(self.uid), 0)
        self.assertNotIn(self.uid, self.app.DL_BUSY)
        self.assertIn("лимит", self.bot.send_message.await_args.args[1])

    async def test_too_busy_and_exhausted_users_do_not_queue(self):
        with patch.object(self.app, "_dl_run") as download:
            with patch.object(self.app, "DL_MAX_PENDING", 0):
                await self.app.handle_download(self.bot, self.uid, self.uid, None, ".dl", "https://youtu.be/a")
            for _ in range(self.app.DL_FREE_PER_DAY):
                self.app.dl_count(self.uid)
            with patch.object(self.app, "send_upsell", AsyncMock()) as upsell:
                await self.app.handle_download(self.bot, self.uid, self.uid, None, ".dl", "https://youtu.be/a")
                upsell.assert_awaited_once()
            download.assert_not_called()

    async def use_plus(self, name, arg, reply=None):
        self.db.grant_plus(self.uid, 1)
        await self.app.handle_pack_command(
            self.bot, self.message(f".{name} {arg}", reply=reply),
            self.uid, self.business, self.peer, name, arg, "Лиза",
        )

    def recording(self, *, duration=17, size=8):
        reply = self.message(None)
        reply.voice = SimpleNamespace(file_id="test-file", duration=duration, file_size=size)
        reply.audio = reply.video_note = None
        return reply

    async def test_paid_gate_before_provider_request(self):
        message = self.message(".tr en привет", dm=True)
        with patch.object(self.app, "check_user_subscriptions", AsyncMock(return_value=(True, []))), \
                patch.object(voice, "translate", AsyncMock()) as provider:
            await self.app.private_plus_command(message, self.bot)
        self.assertIn("Plus", message.answer.await_args.args[0])
        provider.assert_not_awaited()

    async def test_voice_provider_only_receives_selected_text(self):
        with patch.object(self.app, "_pk_have", return_value=None), \
                patch.object(voice, "translate", AsyncMock(return_value="Hello <there> & you")) as provider:
            await self.use_plus("tr", "английский Привет", self.message("Личное"))
            provider.assert_awaited_once_with("Привет", "en")
            result = self.bot.send_message.await_args.kwargs
            self.assertTrue(result["disable_web_page_preview"])
            self.assertIn("Hello &lt;there&gt; &amp; you", result["text"])
            self.assertEqual(result["business_connection_id"], self.business)
            self.assertFalse(result["reply_parameters"].allow_sending_without_reply)
            provider.reset_mock()
            protected = self.message("Нельзя копировать")
            protected.has_protected_content = True
            await self.use_plus("tr", "en", protected)
            protected.has_protected_content = False
            protected.chat.id += 1
            await self.use_plus("tr", "en", protected)
            provider.assert_not_awaited()
            self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)

    async def test_private_tts_mp3_fallback_without_ffmpeg(self):
        self.db.grant_plus(self.uid, 1)
        message = self.message(".голос en Hey!", dm=True)
        with patch.object(self.app, "check_user_subscriptions", AsyncMock(return_value=(True, []))), \
                patch.object(self.app, "_pk_have", return_value=None), \
                patch.object(self.app, "_pk_ffmpeg", return_value=None), \
                patch.object(voice, "synthesize", AsyncMock(return_value=b"MP3")) as provider:
            await self.app.private_plus_command(message, self.bot)
            provider.assert_awaited_once_with("Hey!", "en")
        sent = self.bot.send_voice.await_args.kwargs
        self.assertNotIn("business_connection_id", sent)
        self.assertEqual(sent["chat_id"], self.uid)
        self.assertEqual(sent["voice"].filename, "voice.mp3")
        self.assertEqual(sent["voice"].data, b"MP3")

    async def test_stt_validates_before_downloading_and_respects_size_on_wire(self):
        with patch.object(self.app, "_pk_have", return_value=None), \
                patch.object(self.app, "_pk_ffmpeg", return_value="/test/ffmpeg"), \
                patch.object(voice, "recognize", return_value="Текст") as recognize:
            await self.use_plus("stt", "unknown", self.recording())
            await self.use_plus("stt", "", self.recording(duration=76))
            await self.use_plus("stt", "", self.recording(size=voice.MAX_FILE_BYTES+1))
            self.bot.download.assert_not_awaited()

            async def download(file_id, destination, timeout):
                self.assertEqual(file_id, "test-file")
                self.assertEqual(timeout, 30)
                destination.write(b"12345")
                destination.write(b"67890")

            self.bot.download.side_effect = download
            with patch.object(voice, "MAX_FILE_BYTES", 8):
                await self.use_plus("stt", "", self.recording(size=None))
            recognize.assert_not_called()
            self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)
            await self.use_plus("stt", "немецкий", self.recording())
            recognize.assert_called_once_with(b"1234567890", "/test/ffmpeg", "de")
            self.assertIn("Текст", self.bot.send_message.await_args.kwargs["text"])
            self.assertFalse(self.app._LANGUAGE_BUSY)

    async def test_optional_voice_dependencies_fail_privately(self):
        with patch.object(self.app, "_pk_have", return_value="missing"):
            for name, args, reply in (("tr", "Привет", None), ("tts", "Привет", None), ("stt", "", self.recording())):
                await self.use_plus(name, args, reply)
                self.assertEqual(self.bot.send_message.await_args.args[0], self.uid)
                self.assertNotIn("business_connection_id", self.bot.send_message.await_args.kwargs)
        self.bot.download.assert_not_awaited()
        self.bot.send_voice.assert_not_awaited()

    async def test_no_provider_concurrency_for_same_owner_or_delivery_after_disconnect(self):
        wait = asyncio.Event()
        entered = asyncio.Event()

        async def provider(text, language):
            entered.set()
            await wait.wait()
            return "Перевод"

        with patch.object(self.app, "_pk_have", return_value=None), \
                patch.object(voice, "translate", AsyncMock(side_effect=provider)) as translate:
            original = asyncio.create_task(self.use_plus("tr", "Hello"))
            await asyncio.wait_for(entered.wait(), 1)
            await self.use_plus("tr", "Hello again")
            self.assertIn("заняты", self.bot.send_message.await_args.args[1])
            translate.assert_awaited_once()
            self.db.set_connection(self.uid, None, False)
            wait.set()
            await original
            self.assertFalse(self.app._LANGUAGE_BUSY)
            self.bot.send_message.assert_awaited_once()

    async def test_photo_and_geo_accurately_label_optional_requests(self):
        with patch.object(self.app, "MINIAPP_URL", "https://example.com/"):
            for name, title in (("photo", "фото"), ("geo", "геопозиц")):
                await self.use_plus(name, "")
                args = self.bot.send_message.await_args.kwargs
                self.assertIn(title, args["text"])
                self.assertIn("подтверждение", args["text"])
                self.assertIn("24 часа", args["text"])
                self.assertIn(f"https://example.com/{name}/", args["text"])
                self.assertEqual(args["chat_id"], self.peer)


class VoiceHelpers(unittest.IsolatedAsyncioTestCase):
    def test_supported_language_detection(self):
        self.assertEqual(voice.text_input("tr", "англ", "Привет!"), ("en", "Привет!"))
        self.assertEqual(voice.text_input("tr", "Привет! 😁😉" * 10, "")[0], "en")
        self.assertEqual(voice.text_input("tr", "English phrase", "ответ")[0], "ru")
        self.assertEqual(voice.text_input("tts", "こんにちは", "")[0], "ja")
        self.assertEqual(voice.text_input("tts", "Привіт", "")[0], "uk")
        self.assertEqual(voice.text_input("tts", "de Hallo", "лишнее"), ("de", "Hallo"))
        self.assertEqual(voice.speech_language("EN-us"), "en")
        self.assertEqual(voice.speech_language("русский"), "ru")
        with self.assertRaises(voice.InputError):
            voice.text_input("tr", "а" * 2001, "")
        with self.assertRaises(voice.InputError):
            voice.text_input("tts", "а" * 501, "")
        with self.assertRaises(voice.InputError):
            voice.speech_language("случайный текст")

    def test_speech_fallback_and_certified_endpoint(self):
        rec = Mock()
        response = [
            {"alternative": [{"transcript": "хелло", "confidence": 0.3}]},
            {"alternative": [{"transcript": "Halo", "confidence": 0.40}, {"transcript": "Hello", "confidence": 0.98}]},
        ]
        rec.recognize_google.side_effect = response
        provider = SimpleNamespace(Recognizer=lambda: rec, AudioData=Mock(), UnknownValueError=ValueError)
        with patch.dict(sys.modules, {"speech_recognition": provider}), \
                patch.object(voice, "_transcode", return_value=b"\0"*32000):
            self.assertEqual(voice.recognize(b"audio", "mock", ""), "Hello")
        self.assertGreater(rec.operation_timeout, 0)
        calls = rec.recognize_google.call_args_list
        self.assertEqual([call.kwargs["language"] for call in calls], ["ru-RU", "en-US"])
        for call in calls:
            self.assertTrue(call.kwargs["endpoint"].startswith("https://"))
            self.assertTrue(call.kwargs["show_all"])

    def test_recognition_preserves_75_seconds_without_truncation(self):
        data = b"\x02\x03" * (75 * 16000)
        parts = list(voice._segments(data))
        self.assertEqual(b"".join(parts), data)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), 29 * 32000)
            self.assertEqual(len(part) % 2, 0)
        with patch.dict(sys.modules, {"speech_recognition": SimpleNamespace()}), \
                patch.object(voice, "_transcode", return_value=b"\0" * (76 * 32000)), \
                self.assertRaises(voice.InputError):
            voice.recognize(b"audio", "mock", "en")

    @unittest.skipUnless(shutil.which("ffmpeg"), "local ffmpeg is optional")
    def test_local_ffmpeg_silence_roundtrip(self):
        from wave import open as wave_open
        source = BytesIO()
        with wave_open(source, "wb") as out:
            out.setnchannels(1)
            out.setframerate(16000)
            out.setsampwidth(2)
            out.writeframes(b"\0"*8000)
        ffmpeg = shutil.which("ffmpeg")
        encoded, name = voice.as_voice(source.getvalue(), ffmpeg)
        if name == "voice.mp3":
            self.skipTest("ffmpeg lacks libopus")
        self.assertTrue(encoded.startswith(b"OggS"))
        pcm = voice._transcode(ffmpeg, encoded, ["-f", "s16le", "-ar", "16000", "-ac", "1"], "76")
        self.assertAlmostEqual(len(pcm), 8000, delta=800)

    @unittest.skipUnless(importlib.util.find_spec("bs4"), "beautifulsoup4 is a deep-translator dependency")
    def test_translation_parser_preserves_provider_text(self):
        for tag in ("t0", "result-container"):
            page = f'<span>ignore</span><div class="{tag}">Привет &amp; ответ</div>'
            self.assertEqual(voice._translation_response(page.encode()), "Привет & ответ")
        with self.assertRaises(ValueError):
            voice._translation_response(b"<p>unavailable</p>")

    async def test_secure_bounded_non_redirecting_fetch(self):
        async def chunks(size):
            yield b"one"
            yield b"two"

        session = MagicMock()
        response = session.request.return_value.__aenter__.return_value
        response.status = 200
        response.content.iter_chunked = chunks
        self.assertEqual(await voice._fetch(session, "/m", 6, params={"q":"test"}), b"onetwo")
        args = session.request.call_args
        self.assertEqual(args.args[1], "https://translate.google.com/m")
        self.assertTrue(args.kwargs["ssl"])
        self.assertFalse(args.kwargs["allow_redirects"])
        with self.assertRaises(ValueError):
            await voice._fetch(session, "/m", 5)
        response.status = 302
        with self.assertRaises(RuntimeError):
            await voice._fetch(session, "/m", 100)

    async def test_tts_handles_multiple_bounded_response_frames(self):
        parts = ["first", "second"]
        encoded = json.dumps([["wrb.fr", "rpc", json.dumps(["SGVsbG8="])]])
        payload = b")]}'\n\n42\n" + encoded.encode()
        with patch.object(voice, "_tts_request", return_value=(parts, {}, "rpc")), \
                patch.object(voice, "_session", return_value=MagicMock()), \
                patch.object(voice, "_fetch", AsyncMock(return_value=payload)) as fetch:
            self.assertEqual(await voice.synthesize("test", "en"), b"HelloHello")
            self.assertEqual(fetch.await_count, 2)
            with patch.object(voice, "MAX_OUTPUT_BYTES", 7), self.assertRaises(voice.InputError):
                await voice.synthesize("test", "en")
