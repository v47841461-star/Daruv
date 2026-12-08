"""Verify photo copies from business replies without starting Telegram polling."""

from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from test_command_catalog import load_definitions


class PhotoReplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.admin_id = 101
        self.other_id = 202
        self.db = Mock()
        self.db.has_plus.return_value = False
        self.bot = AsyncMock()
        self.bot.send_photo = AsyncMock()
        self.bot.delete_business_messages = AsyncMock()
        self.ns = load_definitions(
            "on_business_message", "relay_media_message", "send_saved_copy_to_owner",
            "media_save_allowed",
        )
        self.ns.update(
            ADMIN_ID=self.admin_id, db=self.db, datetime=datetime, logger=Mock(),
            styled_btn=lambda *args, **kwargs: kwargs,
            InlineKeyboardMarkup=lambda **kwargs: kwargs,
            apply_outgoing_message_style=AsyncMock(side_effect=lambda bot, message, owner: message),
        )
        self.photo = SimpleNamespace(
            text=None, caption=None, has_protected_content=False,
            photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="large")],
        )

    async def reply(self, owner, *, target, text="Спасибо", sender_business_bot=None):
        self.db.get_user_by_connection.return_value = {"user_id": owner}
        message = SimpleNamespace(
            message_id=1, business_connection_id="business", from_user=SimpleNamespace(id=owner, is_bot=False),
            chat=SimpleNamespace(id=300, type="private", first_name="Собеседник"),
            sender_business_bot=sender_business_bot, reply_to_message=target, text=text,
        )
        await self.ns["on_business_message"](message, self.bot)

    async def test_admin_reply_sends_largest_photo_to_own_bot_chat(self):
        await self.reply(self.admin_id, target=self.photo)
        self.bot.send_photo.assert_awaited_once()
        sent = self.bot.send_photo.await_args.kwargs
        self.assertEqual(sent["chat_id"], self.admin_id)
        self.assertEqual(sent["photo"], "large")
        self.assertNotIn("business_connection_id", sent)
        self.bot.delete_business_messages.assert_not_awaited()

    async def test_reply_without_text_saves_the_photo(self):
        await self.reply(self.admin_id, target=self.photo, text=None)
        self.bot.send_photo.assert_awaited_once()

    async def test_other_accounts_and_automatic_replies_do_not_save(self):
        await self.reply(self.other_id, target=self.photo)
        await self.reply(self.admin_id, target=self.photo, sender_business_bot=object())
        self.bot.send_photo.assert_not_awaited()

    async def test_protected_or_unavailable_photo_is_not_saved(self):
        self.photo.has_protected_content = True
        await self.reply(self.admin_id, target=self.photo)
        await self.reply(self.admin_id, target=SimpleNamespace(photo=None, has_protected_content=False))
        await self.reply(self.admin_id, target=None)
        self.bot.send_photo.assert_not_awaited()

    async def test_legacy_admin_command_does_not_run(self):
        await self.reply(self.admin_id, target=None, text=".save")
        self.bot.send_photo.assert_not_awaited()
        self.bot.delete_business_messages.assert_not_awaited()

    async def test_failed_delivery_logs_the_error_type_without_photo_data(self):
        self.bot.send_photo.side_effect = ValueError("private Telegram payload")
        await self.reply(self.admin_id, target=self.photo)
        self.ns["logger"].warning.assert_called_once_with(
            "Сохранение фото: ошибка отправки (%s)", "ValueError",
        )
        self.ns["logger"].info.assert_not_called()
