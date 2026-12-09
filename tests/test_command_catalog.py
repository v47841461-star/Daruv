"""Command regressions without importing the live bot, installing packages or opening its DB."""

import ast
import asyncio
import base64
import copy
import hashlib
import html
from pathlib import Path
import random
import re
from contextlib import suppress
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from daruv_access import access_key, click_key, click_delay_elapsed


BOT_PATH = Path(__file__).resolve().parents[1] / "bot.py"
SOURCE = BOT_PATH.read_text()
TREE = ast.parse(SOURCE)

REMOVED_ALIASES = set("""
.8ball .ask .blizzard .bouquet .cat .coin .confess .count .dice .disco .espam
.explode .fireworks .gift .glitch .hack .hearts .hug .iq .kiss .ladder .letter
.lie .love .lovespam .meet .meter .miss .morning .ny .nyspam .present .rain
.rocket .santa .shark .sleep .slot .snow .sorry .tornado .tree .ttask .ttend
.tthook .ttlove .ttmagic .ttmenu .ttsecret .ttstory .tttop .ttvs .ufo .wake
.wave .who .why .xmas .айкью .акула .буди .букет .взлом .взрыв .волна
.встречаться .глитч .дедмороз .детектор .диско .дождь .елка .котик .кто
.кубик .лав .лавметр .лесенка .люблю .любовь .метель .монета .нг .нло
.обнять .отсчет .отсчёт .письмо .подарок .поздрав .поцелуй .почему .праздник
.признание .прости .ракета .салют .свидание .сердца .скучаю .слот .снег
.споки .сюрприз .торнадо .утро .шар .эмоспам .ёлка
.anim .аним .timer .таймер .type .печать .boom .бомба
.tt .тт .тикток .ig .инста .yt .ютуб .pin .пин .ping .пинг .watch .следить .nick .ник
.auto .автоответ .greet .приветствие .night .ночь .ai .ии .fix .исправь .rewrite .перепиши
.anime .аниме .naruto .наруто .rough .грубо .bold .дерзко .cute .мило .police .полиция
.uncle .дядька .grandma .бабушка .teen .молодёжный .font .шрифт
.quote .цитата .calc .счёт .qr .кьюар .stats .стат .later .позже .editlog .редакт .remind .напомни .afk .афк .secret .секрет .clap .mock .compliment .tpl .bday
.year .год .rom .рим .bin .бин .morse .морзе .pct .процент .split .дели .age .возраст
""".split())

FREE_EFFECTS = {
    ".troll": "troll", ".тролль": "troll",
    ".haha": "haha", ".хаха": "haha",
    ".dox": "dox", ".докс": "dox",
    ".snos": "snos", ".снос": "snos",
    ".fake": "fake", ".фейк": "fake",
    ".spam": "spam", ".спам": "spam",
}


def load_definitions(*extra):
    """Compile selected declarations only; never execute bot module startup code."""
    names = {
        "FREE_EFFECT_ALIASES", "PACK_ALIASES", "KNOWN_OWNER_CMDS", "FREE_ALIASES",
        "_KNOWN_CMD_SET", "DL_ALIASES", "_CORE_PLUS_CMDS", "_COMPLIMENTS",
        "normalize_dot_command", "split_owner_command", "is_plus_command",
        "format_peer_label",
    } | set(extra)
    selected = []
    for original in TREE.body:
        node = copy.deepcopy(original)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            node.decorator_list = []
            selected.append(node)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in names:
            selected.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
            selected.append(node)
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    module = ast.fix_missing_locations(ast.Module(body=[future] + selected, type_ignores=[]))
    namespace = {"asyncio": asyncio, "re": re, "html": html, "random": random, "suppress": suppress}
    exec(compile(module, str(BOT_PATH), "exec"), namespace)
    return namespace


class CommandCatalogTests(unittest.TestCase):
    def test_effects_are_free_in_both_languages(self):
        ns = load_definitions()
        self.assertEqual(ns["FREE_EFFECT_ALIASES"], FREE_EFFECTS)
        for alias in FREE_EFFECTS:
            with self.subTest(alias=alias):
                self.assertFalse(ns["is_plus_command"](alias))
                self.assertNotIn(alias, ns["PACK_ALIASES"])
                self.assertEqual(ns["split_owner_command"](alias)[0], alias)

    def test_removed_aliases_do_not_parse_as_live_commands(self):
        ns = load_definitions()
        active = ns["_KNOWN_CMD_SET"] | set(ns["DL_ALIASES"])
        for alias in REMOVED_ALIASES:
            with self.subTest(alias=alias):
                parsed, _ = ns["split_owner_command"](alias)
                self.assertNotIn(alias, active)
                self.assertNotIn(parsed, active)
                self.assertFalse(ns["is_plus_command"](alias))
        self.assertEqual(ns["split_owner_command"](".mute10m"), (".mute", "10m"))
        self.assertEqual(ns["normalize_dot_command"](". мут 10m"), ".мут 10m")

    def test_useful_utilities_and_downloader_remain_available(self):
        ns = load_definitions()
        self.assertEqual(set(ns["FREE_ALIASES"].values()), {"time","pass"})
        self.assertEqual(set(ns["PACK_ALIASES"].values()), {"tr","tts","stt","export","photo","geo"})
        for alias in ns["PACK_ALIASES"]:
            self.assertTrue(ns["is_plus_command"](alias), alias)
        for command in (".mute", ".unmute", ".stop", ".react", ".save", ".clear", ".antimute"):
            self.assertIn(command, ns["_KNOWN_CMD_SET"])
        self.assertEqual(ns["DL_ALIASES"], {".dl": "any", ".скачать": "any"})

    def test_removed_interactive_routes_and_factories_are_absent(self):
        names = {node.name for node in TREE.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertFalse(names & {
            "run_type_effect", "run_boom_effect", "run_anim_effect", "run_fun_effect",
            "run_spam_task", "run_timer_effect", "handle_lol_command", "run_tt_command",
            "_ny_frames", "_lol_frames", "_build_fun_frames", "cb_ask_answer",
            "cb_gift_open", "_run_tiktok_scene", "cb_admin_tt_demo", "cb_admin_tt_custom",
        })
        route_literals = []
        for node in TREE.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                route_literals.extend(n.value for d in node.decorator_list for n in ast.walk(d)
                                      if isinstance(n, ast.Constant) and isinstance(n.value, str))
        for removed in ("ask:", "gift:", "adm:tt:demo:", "adm:tt:custom", "adm:tt:delay", "tt_demo_unmute"):
            self.assertNotIn(removed, route_literals)

    def test_help_agrees_with_free_and_paid_catalogs(self):
        ns = load_definitions("build_commands_base", "build_commands_plus")
        ns.update(DL_FREE_PER_DAY=5, styled_btn=lambda *args, **kwargs: kwargs,
                  InlineKeyboardMarkup=lambda **kwargs: kwargs)
        base, _ = ns["build_commands_base"]()
        plus, _ = ns["build_commands_plus"](False)
        for command in (".troll", ".haha", ".dox", ".snos", ".fake", ".spam"):
            self.assertIn(command, base)
            self.assertNotIn(command, plus)
        self.assertNotIn(".compliment", base)
        for text in (base, plus):
            self.assertFalse(set(re.findall(r"\.[A-Za-zА-Яа-яЁё0-9]+", text)) & REMOVED_ALIASES)
            self.assertNotRegex(text, "Новый год|Новогод|🎄|🎅|❄")

    def test_embedded_mute_image_is_intact(self):
        node = next(n for n in TREE.body if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "MUTE_CARD_JPG_B64" for t in n.targets))
        image = base64.b64decode(ast.literal_eval(node.value), validate=True)
        self.assertEqual(hashlib.sha256(image).hexdigest(), "562b64363b3b264483771c1c175de0606cde0ad8ed4fe7144acca7e94f77b110")


class CommandDispatchTests(unittest.IsolatedAsyncioTestCase):
    def test_onboarding_always_displays_all_configured_links(self):
        resources = [
            {"kind": "channel", "title": "Канал", "url": "https://t.me/example_channel"},
            {"kind": "chat", "title": "Чат", "url": "https://t.me/example_chat"},
        ]
        from urllib.parse import urlparse
        ns = load_definitions("build_sub_gate_screen")
        ns.update(get_required_resources=lambda: resources, BOT_USERNAME="example_bot",
                  MINIAPP_URL="https://example.test", urlparse=urlparse,
                  WebAppInfo=lambda **kw: kw, InlineKeyboardMarkup=lambda **kw: kw,
                  styled_btn=lambda text, **kw: dict(text=text, **kw), db=Mock())
        for missing in ([], resources[:1], resources[1:], resources):
            with self.subTest(missing=missing):
                text, keyboard, _ = ns["build_sub_gate_screen"](missing)
                buttons = [row[0] for row in keyboard["inline_keyboard"]]
                self.assertEqual([b["text"] for b in buttons[:3]],
                                 ["Подписаться на канал", "Вступить в чат", "🗳 Проголосовать"])
                self.assertEqual([b["url"] for b in buttons[:2]], [r["url"] for r in resources])
                self.assertEqual(buttons[2]["web_app"]["url"], "https://example.test/awards")
                self.assertNotIn("секунд", text)

    async def test_awards_access_requires_click_delay_and_subscriptions(self):
        uid = 101
        for opened, subscribed, confirm, allowed in (
            (None, True, True, False), ("98", True, True, False),
            ("97", False, True, False), ("97", True, False, False),
            ("97", True, True, True),
        ):
            with self.subTest(opened=opened, subscribed=subscribed, confirm=confirm):
                ns = load_definitions("continue_onboarding", "has_onboarding_access")
                settings = {click_key(uid): opened}
                ns.update(
                    ADMIN_ID=999, click_key=click_key, access_key=access_key,
                    click_delay_elapsed=click_delay_elapsed, time=SimpleNamespace(time=lambda: 100),
                    db=SimpleNamespace(get_setting=settings.get, set_setting=settings.__setitem__,
                                       get_user=lambda _: {"is_connected": False}, conn=None),
                    prefs=Mock(), process_verified_referral=AsyncMock(), maybe_activate_trial=AsyncMock(),
                    check_user_subscriptions=AsyncMock(return_value=(subscribed, [])),
                    build_sub_gate_screen=Mock(return_value=("gate", [], None)),
                    build_onboarding_screen=Mock(return_value=("welcome", [], None)),
                    render_screen=AsyncMock(),
                )
                await ns["continue_onboarding"](None, uid, confirm=confirm)
                self.assertEqual(access_key(uid) in settings, allowed)
                self.assertEqual(ns["build_onboarding_screen"].called, allowed)
                self.assertEqual(ns["build_sub_gate_screen"].called, not allowed)

    async def test_nonplus_user_reaches_every_effect_without_upsell(self):
        ns = load_definitions("on_business_message")
        user = {"user_id": 101}
        handler = AsyncMock()
        upsell = AsyncMock()
        ns.update(
            db=SimpleNamespace(get_user_by_connection=lambda _: user, has_plus=lambda _: False),
            handle_free_effect=handler, send_upsell=upsell,
            ensure_business_access=AsyncMock(return_value=True),
            mark_self_deleted=lambda *_: None,
        )
        bot = SimpleNamespace(delete_business_messages=AsyncMock())
        for alias, name in FREE_EFFECTS.items():
            with self.subTest(alias=alias):
                message = SimpleNamespace(
                    business_connection_id="test", from_user=SimpleNamespace(id=101),
                    chat=SimpleNamespace(id=202, username="peer", full_name="Peer"),
                    message_id=1, text=alias + " voice", reply_to_message=None,
                )
                await ns["on_business_message"](message, bot)
                self.assertEqual(handler.await_args.args[5:7], (name, "voice"))
        self.assertEqual(handler.await_count, len(FREE_EFFECTS))
        upsell.assert_not_awaited()

    async def test_spam_effect_edits_only_one_message(self):
        ns = load_definitions("run_spam_effect", "_play_frames")
        sent = SimpleNamespace(message_id=7)
        bot = SimpleNamespace(send_message=AsyncMock(return_value=sent))
        edit = AsyncMock(return_value=True)
        ns.update(_safe_edit_business=edit, asyncio=SimpleNamespace(sleep=AsyncMock()))
        await ns["run_spam_effect"](bot, "test", 202, "Привет <b>текст</b>")
        bot.send_message.assert_awaited_once()
        self.assertIn("&lt;b&gt;", bot.send_message.await_args.kwargs["text"])
        self.assertEqual(edit.await_count, 2)
        self.assertTrue(all(call.args[3] == 7 for call in edit.await_args_list))

    async def test_all_fake_modes_keep_their_chat_actions(self):
        ns = load_definitions("run_fake_action")
        ns["asyncio"] = SimpleNamespace(sleep=AsyncMock())
        bot = SimpleNamespace(send_chat_action=AsyncMock())
        modes = {"typing": "typing", "печать": "typing", "voice": "record_voice",
                 "гс": "record_voice", "video": "record_video_note", "кружок": "record_video_note"}
        for mode, expected in modes.items():
            with self.subTest(mode=mode):
                bot.send_chat_action.reset_mock()
                await ns["run_fake_action"](bot, "test", 202, mode)
                self.assertEqual(bot.send_chat_action.await_count, 7)
                self.assertTrue(all(call.kwargs["action"] == expected for call in bot.send_chat_action.await_args_list))

    async def test_fictional_pranks_disclose_every_frame_and_escape_user_text(self):
        ns = load_definitions("run_dox_prank", "run_snos_prank")
        player = AsyncMock()
        ns["_play_frames"] = player
        for name in ("run_dox_prank", "run_snos_prank"):
            with self.subTest(effect=name):
                args = (None, "test", 202, "<b>A&B</b>")
                if name == "run_snos_prank":
                    args += ("<script>reason</script>",)
                await ns[name](*args)
                frames = player.await_args.args[3]
                self.assertGreaterEqual(len(frames), 5)
                for frame in frames:
                    self.assertIn("ПРАНК / СИМУЛЯЦИЯ", frame)
                    self.assertNotIn("<b>A&B</b>", frame)
                    self.assertNotIn("<script>", frame)
                    self.assertNotIn("100 жалоб отправлены", frame)
                    self.assertNotIn("48 часов", frame)
                self.assertTrue(any("&lt;b&gt;A&amp;B&lt;/b&gt;" in frame for frame in frames))


if __name__ == "__main__":
    unittest.main()
