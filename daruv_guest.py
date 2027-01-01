"""Stateless Telegram Guest Mode. Work on the explicit request only, never on chat history."""
import html
import re
import secrets

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
    LinkPreviewOptions,
)

from daruv_commands import ALIASES, UsageError, render, usage


def answer(text: str, bot_username: str, *, can_use: bool):
    return response(text, bot_username, can_use=can_use)[0]


def response(text: str, bot_username: str, *, can_use: bool):
    """Only accept local dot commands. Never read replied-to content, files, or profiles."""
    request = re.sub(r"^@" + re.escape(bot_username) + r"(?=\s|$)", "", text.strip(), flags=re.IGNORECASE).strip()
    terms = request.split(maxsplit=1)
    name = ALIASES.get(terms[0].casefold()) if terms else None
    used = False
    if not can_use:
        result = "Сначала открой Daruv и пройди проверку доступа. Затем повтори команду."
    elif name is None:
        result = (f"Попробуй <code>@{html.escape(bot_username)} .split 1500 4 10</code> "
                  "или <code>.quiz</code>. Для гостевого вызова напиши команду и данные в одном сообщении.")
    else:
        try:
            result = render(name, terms[1] if len(terms) > 1 else "")
            used = True
        except UsageError as exc:
            result = usage(name, exc)
    return InlineQueryResultArticle(
        id=secrets.token_hex(8),
        title="Daruv",
        input_message_content=InputTextMessageContent(
            message_text=result, parse_mode="HTML", link_preview_options=LinkPreviewOptions(is_disabled=True),
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Открыть Daruv", url=f"https://t.me/{bot_username}?start=commands")
        ]]),
    ), used
