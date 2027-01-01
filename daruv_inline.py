"""Local inline previews. Only tapping a result posts it to the chosen chat."""

from __future__ import annotations

import html
import re
import secrets
from urllib.parse import urlsplit

from aiogram.enums import ParseMode
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InlineQueryResultMpeg4Gif,
    InputTextMessageContent,
    LinkPreviewOptions,
    SwitchInlineQueryChosenChat,
)

from daruv_catalog import find
from daruv_commands import ALIASES, CATALOG, UsageError, render, valid_user_text

DEFAULTS = ("quiz", "split", "pick", "layout", "teams", "excuse", "wish", "meet")
ROWS = {row[1].split()[0][1:]: row for row in CATALOG}


def choose_chat(query: str) -> SwitchInlineQueryChosenChat:
    return SwitchInlineQueryChosenChat(query=query, allow_user_chats=True, allow_group_chats=True)


def _matching(raw: str) -> list[str]:
    """Only public, local commands are eligible for inline results."""
    if raw in ("", "."):
        return list(DEFAULTS)
    return [row[1].split()[0][1:] for row in find(raw, CATALOG)[:8]]


def _description(name: str, output: str, sample: bool) -> str:
    _, _, _, summary, examples, _ = ROWS[name]
    # Never reveal the quiz answer or hidden text on the selector screen.
    visible = output.partition("<tg-spoiler>")[0]
    plain = html.unescape(re.sub("<[^>]*>", "", visible))
    line = " ".join(plain.split()) or summary
    if name == "spoiler":
        return "Скрытый текст · собеседник увидит его после нажатия"
    if sample and " " in examples[0]:
        line = f"Пример · {examples[0]} → {line}"
    if name == "quote":
        line = f"Текстовая цитата · {line}"
    return line[:104].rstrip() + "…" if len(line) > 105 else line


def _asset_origin(public_url: str) -> str:
    """Expose static files only. Never copy parameters or credentials from the configured Mini App URL."""
    try:
        parts = urlsplit(public_url)
        if parts.scheme == "https" and parts.hostname and not (parts.username or parts.password):
            return f"https://{parts.netloc}"
    except ValueError:
        pass
    return ""


def suggestions(query: str, *, public_url: str = "") -> list[InlineQueryResultArticle | InlineQueryResultMpeg4Gif]:
    """Return a small local catalog, never post an error or an unknown request."""
    raw = query.strip()
    if len(raw) > 256 or (raw and not valid_user_text(raw)):
        return []
    terms = raw.split(maxsplit=1)
    key = terms[0].casefold().lstrip(".") if terms else ""
    arg = terms[1] if len(terms) == 2 else ""
    selected = ALIASES.get("." + key)
    names = [selected] if selected else _matching(raw)
    results = []
    for name in names:
        _, syntax, _, _, examples, _ = ROWS[name]
        sample = not selected or not arg
        text = examples[0].partition(" ")[2] if sample else arg
        try:
            output = render(name, text)
        except UsageError:
            continue
        # A new query starts with a neutral example, never someone else's text.
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Попробовать в Daruv", switch_inline_query_current_chat=examples[0]),
        ]])
        if name == "hug" and (origin := _asset_origin(public_url)):
            results.append(InlineQueryResultMpeg4Gif(
                id=secrets.token_hex(8), title="Обнять с Дарувом", caption=output, parse_mode=ParseMode.HTML,
                mpeg4_url=origin + "/hug.mp4", thumbnail_url=origin + "/hug-cover.jpg",
                mpeg4_width=480, mpeg4_height=480, mpeg4_duration=3, show_caption_above_media=False,
                reply_markup=keyboard,
            ))
            continue
        results.append(InlineQueryResultArticle(
            id=secrets.token_hex(8), title=syntax, description=_description(name, output, sample),
            reply_markup=keyboard,
            input_message_content=InputTextMessageContent(
                message_text=output, parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            ),
        ))
    return results
