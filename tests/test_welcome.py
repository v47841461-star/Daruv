"""Drive a fresh visitor through real aiogram routes with an offline Telegram transport."""

import html
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from aiogram.types import Update

import daruv_preferences as prefs
import daruv_retention as retention
import daruv_welcome as welcome

if __package__:
    from . import test_lifecycle as lifecycle
else:
    import test_lifecycle as lifecycle


# The lifecycle fixture seeds a legacy user. This ID has never launched the bot.
NEW = lifecycle.OTHER
ADMIN = 999
CHANNEL = "@example_channel"


class WelcomeRoutes(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse lifecycle's temp DB and module loader without re-collecting all its tests.
        lifecycle.Lifecycle.setUpClass.__func__(cls)
        cls.dp = cls.app.Dispatcher()
        cls.dp.include_router(cls.app.router)

    async def asyncSetUp(self):
        lifecycle.Lifecycle.setUp(self)
        self.calls = []
        self.status = "left"
        self.seq = 0

        class OfflineBot(self.app.Bot):
            async def __call__(bot, method, request_timeout=None):
                self.calls.append(method)
                if method.__api_method__ == "getChatMember":
                    if isinstance(self.status, Exception):
                        raise self.status
                    return SimpleNamespace(status=self.status)
                return SimpleNamespace(message_id=321)

        self.bot = OfflineBot("12345:OFFLINE")
        self.addAsyncCleanup(self.bot.session.close)
        self.addAsyncCleanup(self.dp.storage.close)
        for uid in (NEW, ADMIN, lifecycle.UID):
            await self.state(uid).clear()
        self.assertIsNone(self.db.get_user(NEW))

    def state(self, uid=NEW):
        return self.dp.fsm.get_context(bot=self.bot, user_id=uid, chat_id=uid)

    def acquisition(self, uid=NEW):
        row = self.conn.execute(
            "SELECT * FROM daruv_acquisition WHERE user_id=?", (uid,)
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def user(uid):
        return {"id": uid, "is_bot": False, "first_name": f"Visitor-{uid}"}

    def event(self, uid, chat=None):
        target = uid if chat is None else chat
        return {
            "message_id": self.seq + 10, "date": int(time.time()),
            "chat": {"id": target, "type": "private" if target > 0 else "group"},
            "from": self.user(uid),
        }

    async def feed(self, **payload):
        self.calls.clear()
        self.seq += 1
        update = Update.model_validate(
            {"update_id": self.seq, **payload}, context={"bot": self.bot}
        )
        await self.dp.feed_update(self.bot, update)
        return "\n".join(
            getattr(m, "text", "") or getattr(m, "caption", "") or "" for m in self.calls
        )

    async def say(self, text, uid=NEW, **other):
        return await self.feed(message={**self.event(uid), "text": text, **other})

    async def tap(self, data, uid=NEW, chat=None):
        return await self.feed(callback_query={
            "id": f"tap-{self.seq}", "from": self.user(uid), "chat_instance": "offline",
            "message": {**self.event(uid, chat), "text": "menu"}, "data": data,
        })

    def buttons(self):
        return [
            button for method in self.calls if getattr(method, "reply_markup", None)
            for row in method.reply_markup.inline_keyboard for button in row
        ]

    def actions(self):
        actions = [b.callback_data for b in self.buttons() if b.callback_data]
        for data in actions:
            self.assertLessEqual(len(data.encode()), 64)
        return actions

    def copied(self):
        return [b.copy_text.text for b in self.buttons() if b.copy_text]

    def methods(self):
        return [m.__api_method__ for m in self.calls]

    def private_only(self, uid=NEW):
        self.assertNotIn("getChatMember", self.methods())
        for method in self.calls:
            self.assertEqual(getattr(method, "chat_id", uid), uid)
            self.assertIsNone(getattr(method, "business_connection_id", None))

    def require_channel(self):
        self.db.set_setting("sub_channel_id", CHANNEL)

    async def test_version_before_access_shows_public_build_and_versioned_profile_only(self):
        self.require_channel()
        version = self.app.miniappdaruv.VERSION
        self.assertEqual(version, "2027.1.2")
        with (
            patch.object(self.app, "MINIAPP_URL", "https://app.example.org/"),
            patch.object(self.app, "BOT_TOKEN", "12345:OFFLINE-SECRET"),
        ):
            text = await self.say("/version")
        self.private_only()
        self.assertEqual(self.methods(), ["sendMessage"])
        self.assertIn(f"Daruv v{version}", text)
        buttons = self.buttons()
        public = text + "".join(b.model_dump_json() for b in buttons)
        for value in (self.user(NEW)["first_name"], "OFFLINE-SECRET", CHANNEL,
                      str(self.app.STORAGE.db_path), str(NEW), str(ADMIN)):
            self.assertNotIn(value, public)
        links = [urlsplit(b.web_app.url) for b in buttons if b.web_app]
        self.assertEqual(len(links), 1)
        link = links[0]
        self.assertEqual((link.scheme, link.netloc), ("https", "app.example.org"))
        self.assertIn(link.path, ("", "/"))
        self.assertFalse(link.fragment)
        self.assertEqual(parse_qs(link.query, keep_blank_values=True), {"tab": ["me"], "v": [version]})
        self.assertIsNone(self.db.get_user(NEW))
        self.assertFalse(self.app.has_onboarding_access(NEW))
        self.assertIsNone(self.acquisition())
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM daruv_return_offer WHERE user_id=?", (NEW,)
        ).fetchone())
        self.assertIn(welcome.INCOMING, await self.say("/start chat"))
        self.assertEqual(self.acquisition()["source"], "chat")
        self.assertFalse(self.db.get_user(NEW)["trial_used"])
        self.assertFalse(retention.subscribed(self.conn, NEW))

    async def test_version_is_private_and_works_without_a_miniapp(self):
        self.require_channel()
        await self.feed(message={**self.event(NEW, -500), "text": "/version"})
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.db.get_user(NEW))
        with patch.object(self.app, "MINIAPP_URL", ""):
            text = await self.say("/version")
        self.private_only()
        self.assertIn(f"Daruv v{self.app.miniappdaruv.VERSION}", text)
        self.assertFalse(any(b.web_app for b in self.buttons()))
        self.assertIsNone(self.db.get_user(NEW))

    async def test_start_chat_shows_the_ad_to_the_connected_owner(self):
        self.require_channel()
        self.db.upsert_user(ADMIN, "test_owner", "Владелец")
        self.db.set_connection(ADMIN, "owner-test-connection", True)
        text = await self.say("/start chat", ADMIN)
        self.private_only(ADMIN)
        self.assertIn(welcome.INCOMING, text)
        self.assertIn(welcome.DRAFT, text)
        self.assertTrue({"hello:pick:cute", "hello:pick:funny", "hello:write"} <= set(self.actions()))
        self.assertIsNone(self.acquisition(ADMIN))
        self.assertFalse(retention.subscribed(self.conn, ADMIN))
        self.assertFalse(self.db.get_user(ADMIN)["trial_used"])

    async def test_ad_then_two_previews_leave_live_chats_and_permissions_untouched(self):
        self.require_channel()
        first = await self.say("/start chat")
        self.assertIn(welcome.INCOMING, first)
        self.assertIn(welcome.DRAFT, first)
        self.assertNotIn("Подпишись", first)
        self.assertTrue({"hello:pick:cute", "hello:pick:funny", "hello:write",
                         "hello:pick:auto", "hello:more"} <= set(self.actions()))
        self.private_only()
        self.assertEqual(self.acquisition()["source"], "chat")
        self.assertEqual(self.acquisition()["shown"], 1)
        self.assertEqual(self.acquisition()["reply"], 0)

        for key, second in (("cute", 0), ("funny", 1)):
            answer = await self.tap("hello:pick:" + key)
            expected = prefs.stylize(welcome.DRAFT, key)
            self.assertIn(html.escape(expected), answer)
            self.assertIn(expected, self.copied())
            self.assertIn("guide:connect", self.actions())
            self.assertIn("hello:feedback", self.actions())
            self.private_only()
            metrics = self.acquisition()
            self.assertEqual((metrics["reply"], metrics["result"], metrics["second"]), (1, 1, second))

        self.assertIn(welcome.AUTO, await self.tap("hello:pick:auto"))
        self.private_only()
        self.assertIn(welcome.INCOMING, await self.say("/demo"))
        self.private_only()
        self.assertIn("за рулём", await self.say("/start auto"))
        self.private_only()
        self.assertEqual(self.acquisition()["source"], "chat")
        self.assertEqual(self.acquisition()["real"], 0)
        self.assertFalse(self.app.has_onboarding_access(NEW))
        self.assertFalse(self.db.get_user(NEW)["trial_used"])
        self.assertFalse(self.db.get_user(NEW)["is_connected"])
        for table in ("chat_log", "daruv_auto_pending", "daruv_auto_mode"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    async def test_each_ad_opens_the_promised_private_action(self):
        self.require_channel()
        actions = {
            "chat": ("cute", "только ты"), "style": ("funny", "только ты"),
            "auto": ("auto", welcome.AUTO), "history": ("history", "18:00"),
            "split": ("split", "412,50"), "hug": ("hug", ".обнять"),
            "play": ("quiz", "Волков бояться"), "media": ("media", ".dl"),
        }
        self.assertEqual(actions.keys(), welcome.AD_LINKS.keys())
        for i, (source, (key, snippet)) in enumerate(actions.items()):
            uid = 1010 + i
            with self.subTest(source=source):
                await self.say("/start " + source, uid)
                self.private_only(uid)
                self.assertEqual(self.acquisition(uid)["source"], source)
                self.assertIn("hello:pick:" + key, self.actions())
                self.assertIn(snippet, await self.tap("hello:pick:" + key, uid))
                self.private_only(uid)
                self.assertEqual(self.acquisition(uid)["result"], 1)
                self.assertEqual(self.acquisition(uid)["real"], 0)

    async def test_draft_retries_private_values_and_escapes_without_storing(self):
        self.require_channel()
        await self.say("/start chat")
        self.assertIn("Какую фразу", await self.tap("hello:write"))
        self.assertEqual(await self.state().get_state(), self.app.DraftStates.text.state)
        photo = [{"file_id": "offline", "file_unique_id": "no-media", "width": 8, "height": 9}]
        self.assertIn("120", await self.say(None, photo=photo))
        self.assertNotIn("getFile", self.methods())
        for raw in ("а" * 121, "😅" * 60 + "Привет", "Привет https://example.invalid",
                    "Мой код 123456", "Позвони мне +7 (999) 123-45-67", "СМС 123456", "PIN: 4567"):
            with self.subTest(raw=raw):
                text = await self.say(raw)
                self.assertIn("120", text)
                self.assertNotIn(raw, text)
                self.assertFalse(self.copied())
                self.assertEqual(await self.state().get_state(), self.app.DraftStates.text.state)
                self.private_only()
        self.assertEqual(self.acquisition()["result"], 0)
        draft = "Привет & доброе утро"
        text = await self.say(draft)
        self.assertIn("&amp;", text)
        self.assertEqual(self.copied(), [v for _, v in welcome.variants(draft)])
        self.assertNotIn(draft, "".join(self.conn.iterdump()))
        self.assertNotIn("доброе", " ".join(self.actions()))
        self.assertIsNone(await self.state().get_state())
        self.assertFalse(await self.state().get_data())
        self.assertEqual(self.acquisition()["result"], 1)
        self.assertEqual(self.acquisition()["real"], 0)
        self.private_only()

    async def test_commands_cancel_draft_and_resume_once_after_verification(self):
        self.require_channel()
        await self.say("/start chat")
        await self.tap("hello:write")
        self.assertIn(welcome.INCOMING, await self.say("/demo"))
        self.assertIsNone(await self.state().get_state())
        self.private_only()
        await self.tap("hello:write")
        self.assertIn("Проверить доступ", await self.say(".split 1500 4 10"))
        self.assertIsNone(await self.state().get_state())
        self.assertEqual(self.methods().count("getChatMember"), 1)
        self.assertEqual(self.acquisition()["gate"], 1)
        self.assertEqual(self.acquisition()["real"], 0)
        self.assertEqual(self.acquisition()["result"], 0)
        self.assertFalse(self.app.has_onboarding_access(NEW))

        self.status = "member"
        self.assertIn("412,50", await self.say(".split 1500 4 10"))
        self.assertEqual(self.methods().count("getChatMember"), 1)
        self.assertTrue(self.app.has_onboarding_access(NEW))
        self.assertEqual(self.acquisition()["passed"], 1)
        self.assertEqual(self.acquisition()["real"], 1)
        self.assertFalse(self.db.get_user(NEW)["trial_used"])

    async def test_feedback_is_voluntary_and_first_reason_is_stable(self):
        self.require_channel()
        await self.say("/start chat")
        await self.tap("hello:pick:cute")
        self.assertIn("Можно пропустить", await self.tap("hello:feedback"))
        self.assertIn("hello:reason:later", self.actions())
        await self.tap("hello:start")
        self.assertEqual(self.acquisition()["feedback"], 0)
        await self.tap("hello:reason:later")
        self.assertIn("hello:reminder", self.actions())
        self.assertEqual(self.acquisition()["feedback"], 5)
        self.assertFalse(retention.subscribed(self.conn, NEW))
        await self.tap("hello:reason:privacy")
        self.assertIn("guide:privacy", self.actions())
        self.assertEqual(self.acquisition()["feedback"], 5)
        self.assertIn("48", await self.tap("hello:reminder"))
        self.assertIn("hello:on", self.actions())
        self.assertFalse(retention.subscribed(self.conn, NEW))
        await self.tap("hello:on")
        self.assertTrue(retention.subscribed(self.conn, NEW))
        self.private_only()
        await self.say("/privacy")
        self.assertIn("hello:off", self.actions())
        await self.tap("hello:off")
        self.private_only()
        self.assertFalse(retention.subscribed(self.conn, NEW))

    async def test_forwarded_buttons_cannot_write_or_read_private_state(self):
        await self.say("/start chat")
        for chat in (-123, lifecycle.UID):
            for action in ("hello:write", "hello:on", "hello:reason:later", "hello:pick:cute"):
                with self.subTest(chat=chat, action=action):
                    self.assertIn("личном чате", await self.tap(action, chat=chat))
                    self.assertEqual(self.methods(), ["answerCallbackQuery"])
                    self.assertTrue(self.calls[0].show_alert)
        self.assertFalse(retention.subscribed(self.conn, NEW))
        self.assertIsNone(await self.state().get_state())
        self.assertFalse(self.acquisition()["reply"])
        self.assertFalse(self.acquisition()["feedback"])

    async def test_only_admin_sees_counts_and_real_ads_copy_links(self):
        await self.say("/start chat")
        await self.tap("hello:pick:cute")
        await self.say("/start style", lifecycle.UID)
        self.assertIsNone(self.acquisition(lifecycle.UID))
        self.assertNotIn("Новых /start", await self.tap("visits:all"))
        self.assertFalse(self.copied())
        await self.say("/admin", ADMIN)
        self.assertIn("visits:all", self.actions())
        text = await self.tap("visits:all", ADMIN)
        self.assertIn("Новых /start за 7 дней · <b>1</b>", text)
        self.assertNotIn("Visitor-", text)
        self.assertNotIn("Visitor-", await self.tap("visits:chat", ADMIN))
        self.assertIn("visits:links", self.actions())
        self.assertIn("Новых /start за 7 дней · <b>0</b>", await self.tap("visits:style", ADMIN))
        await self.tap("visits:links", ADMIN)
        self.assertCountEqual(
            self.copied(),
            [f"https://t.me/{self.app.BOT_USERNAME}?start={s}" for s in welcome.AD_LINKS],
        )
        self.assertIn("личном чате", await self.tap("visits:all", ADMIN, -123))
        self.assertFalse(self.copied())

    async def test_connection_event_does_not_activate_trial_until_access_is_verified(self):
        self.require_channel()
        with patch("time.time", return_value=lifecycle.NOW):
            await self.say("/start chat")
            await self.tap("hello:pick:funny")
            self.assertIn("Telegram", await self.tap("guide:connect"))
            self.assertIn("check_connection", self.actions())
            self.assertIn("@" + self.app.BOT_USERNAME, self.copied())
            self.assertEqual(self.acquisition()["guide"], 1)
            self.private_only()
            connection = {
                "id": "chat-business", "user": self.user(NEW), "user_chat_id": NEW,
                "date": lifecycle.NOW, "is_enabled": True, "can_reply": True,
            }
            self.assertIn("Проверить доступ", await self.feed(business_connection=connection))
            self.assertEqual(self.acquisition()["connected"], 1)
            self.assertEqual(self.acquisition()["gate"], 1)
            self.assertFalse(self.db.get_user(NEW)["trial_used"])
            self.status = "member"
            await self.tap("sub:check:home")
            self.assertEqual(self.acquisition()["passed"], 1)
            self.assertTrue(self.db.get_user(NEW)["trial_used"])
            end = lifecycle.NOW + 7 * lifecycle.DAY
            self.assertEqual(self.db.get_user(NEW)["trial_until"], end)
            await self.tap("check_connection")
            self.assertEqual(self.db.get_user(NEW)["trial_until"], end)
            self.assertEqual(self.acquisition()["real"], 0)

    async def test_provider_error_is_not_presented_as_missing_membership(self):
        self.require_channel()
        await self.say("/start chat")
        self.status = TimeoutError()
        text = await self.say(".split 1500 4 10")
        self.assertIn("проверка временно недоступна", text)
        self.assertNotIn("Подписаться на канал", [b.text for b in self.buttons()])
        self.assertIn("hello:start", self.actions())
        self.assertFalse(self.app.has_onboarding_access(NEW))
        self.assertFalse(self.acquisition()["real"])
        self.assertIn(welcome.INCOMING, await self.tap("hello:start"))
        self.private_only()

    async def test_deep_links_open_demo_and_settings_before_channel_check(self):
        self.require_channel()
        self.assertIn("Какую фразу", await self.say("/start draft"))
        self.private_only()
        self.assertEqual(await self.state().get_state(), self.app.DraftStates.text.state)
        self.assertIn("разных стилях", await self.say("Привет, я у входа"))
        self.assertIn("48", await self.say("/start return"))
        self.assertIn("hello:on", self.actions())
        self.assertFalse(retention.subscribed(self.conn, NEW))
        self.private_only()
        self.assertIn(".teams", await self.say("/start try_teams", 1337))
        self.private_only(1337)
        self.assertFalse(self.app.has_onboarding_access(1337))
        self.assertEqual(self.acquisition(1337)["source"], "shared")
        self.assertEqual(self.acquisition(1337)["shown"], 1)

    async def test_guide_and_gate_return_record_only_the_screens_presented(self):
        self.require_channel()
        self.assertIn("Telegram", await self.say("/start connect"))
        self.private_only()
        self.assertIn("check_connection", self.actions())
        self.assertFalse(self.app.has_onboarding_access(NEW))
        self.assertEqual(self.acquisition()["guide"], 1)
        self.assertEqual(self.acquisition()["shown"], 0)
        await self.say("/start shop", 1414)
        self.assertEqual(self.acquisition(1414)["gate"], 1)
        self.assertEqual(self.acquisition(1414)["shown"], 0)
        self.assertIn(welcome.INCOMING, await self.tap("hello:start", 1414))
        self.assertEqual(self.acquisition(1414)["shown"], 1)

    async def test_failed_delivery_counts_tap_but_not_result(self):
        await self.say("/start chat")
        with patch.object(self.app, "render_screen", side_effect=TimeoutError()):
            with self.assertRaises(TimeoutError):
                await self.tap("hello:pick:cute")
        metrics = self.acquisition()
        self.assertEqual((metrics["reply"], metrics["result"], metrics["second"]), (1, 0, 0))
        await self.tap("hello:pick:funny")
        self.assertEqual(self.acquisition()["result"], 1)
        self.assertEqual(self.acquisition()["second"], 0)

    async def test_unavailable_draft_does_not_capture_the_next_message(self):
        await self.say("/start chat")
        with patch.object(self.app, "render_screen", side_effect=TimeoutError()):
            for route in ("hello:write", "/start draft"):
                with self.subTest(route=route):
                    with self.assertRaises(TimeoutError):
                        if route.startswith("/"):
                            await self.say(route)
                        else:
                            await self.tap(route)
                    self.assertIsNone(await self.state().get_state())
                    self.assertFalse(await self.state().get_data())
        self.assertEqual(self.acquisition()["result"], 0)

    async def test_gate_retry_does_not_store_or_replay_a_private_command(self):
        self.require_channel()
        await self.say("/start chat")
        secret = "Загадка-сюрприз-4938"
        await self.say(".layout " + secret)
        self.assertIn("sub:check:retry", self.actions())
        self.assertNotIn(secret, "".join(self.conn.iterdump()))
        self.assertFalse(await self.state().get_data())
        self.status = "member"
        text = await self.tap("sub:check:retry")
        self.assertIn("ещё раз", text)
        self.assertNotIn(secret, text)
        self.assertEqual(self.methods().count("getChatMember"), 1)
        self.assertEqual(self.acquisition()["passed"], 1)
        self.assertEqual(self.acquisition()["real"], 0)
        self.assertIn("Привет", await self.say(".layout Ghbdtn"))
        self.assertEqual(self.acquisition()["real"], 1)

    async def test_auto_reply_setup_can_be_left_without_saving_a_command(self):
        await self.say("/start chat")
        await self.tap("prefs:reply")
        self.assertIn("Привет!", await self.say(".layout Ghbdtn!"))
        self.assertEqual(self.acquisition()["configured"], 0)
        self.assertFalse(self.app.daruv_auto.auto_mode(self.conn, NEW)["delayed"])
        await self.tap("prefs:reply")
        self.assertIn("подключишь чат", await self.say("Скоро отвечу!"))
        self.assertEqual(self.acquisition()["configured"], 1)
        self.assertIn("guide:connect", self.actions())

    async def test_style_configured_before_connection_never_promises_live_delivery(self):
        await self.say("/start")
        self.assertIn("после подключения", await self.tap("prefs:apply_cute"))
        self.assertIn("guide:connect", self.actions())
        self.assertEqual(self.acquisition()["configured"], 1)
        self.assertEqual(self.acquisition()["real"], 0)

    async def test_admin_return_counts_require_an_actual_successful_command(self):
        with patch("time.time", return_value=lifecycle.NOW):
            await self.say("/start chat")
            await self.say(".split неправильные аргументы")
            self.assertFalse(self.acquisition()["real"])
            self.assertIn("412,50", await self.say(".split 1500 4 10"))
            self.assertTrue(self.acquisition()["real"])
        for day in (1, 7):
            with self.subTest(day=day), patch("time.time", return_value=lifecycle.NOW + day * lifecycle.DAY):
                await self.say("/demo")
                await self.tap("hello:pick:cute")
                self.assertFalse(self.acquisition()["day" + str(day)])
                self.assertIn("412,50", await self.say(".split 1500 4 10"))
                self.assertTrue(self.acquisition()["day" + str(day)])
        with patch("time.time", return_value=lifecycle.NOW + 8 * lifecycle.DAY):
            await self.say("/admin", ADMIN)
            text = await self.tap("visits:chat", ADMIN)
            self.assertIn("На вторые сутки · 1 из 1", text)
            self.assertIn("На восьмые сутки · 1 из 1", text)
