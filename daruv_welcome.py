"""Private first-use playground. No bot credentials, chat access or stored drafts."""

from __future__ import annotations

import html
import re

import daruv_preferences as prefs

INCOMING = "Я уже у входа. Ты где? 👀"
DRAFT = "Я уже у двери!"
AUTO_QUESTION = "Ты почему не отвечаешь?"
AUTO = "Сейчас за рулём. Отвечу, когда остановлюсь."
AD_LINKS = {
    "chat": "Чат",
    "style": "Стиль",
    "auto": "Автоответ",
    "hug": "Объятия",
    "history": "История",
    "split": "Счёт",
    "play": "Игры",
    "media": "Видео",
}
TITLES = {
    "cute": "Мило",
    "funny": "Смешно",
    "confident": "Уверенно",
    "auto": "Автоответ",
}
FEEDBACK = {
    "setup": (
        "Не понял настройку",
        "Выбери в Telegram один чат, в котором собеседник согласен на подключение. Остальные можно оставить закрытыми.",
    ),
    "premium": (
        "Нет нужного раздела",
        "Если Telegram не показывает настройки чат-ботов, можешь пользоваться командами в личке. Для пробы отправь сюда <code>.обнять Я рядом</code>.",
    ),
    "privacy": (
        "Не хочу давать доступ",
        "Подключать чаты необязательно. Стили можно пробовать в личке и копировать. В /privacy можно выключить запись истории.",
    ),
    "value": (
        "Ждал другого",
        "Попробуй ответить мне <code>.layout Ghbdtn!</code> или отправь <code>.обнять Я рядом</code>. Узнать о других функциях можно через /commands.",
    ),
    "later": (
        "Зайду позже",
        "Когда захочешь вернуться, отправь /demo. Этот пример снова откроется.",
    ),
}


def source(arg):
    if arg in AD_LINKS:
        return arg
    if re.fullmatch(r"da_[0-9a-f]{16}", arg) or arg == "partner":
        return "partner"
    if re.fullmatch(r"(?:ref_)?[0-9]{1,16}", arg):
        return "ref"
    if arg.startswith("try_"):
        return "shared"
    return "direct"


def intro(mode="chat"):
    """Return copy and only the suggested choices, never an action on another chat."""
    if mode == "auto":
        return (
            "<b>Когда нельзя взять телефон</b>\n\n"
            f"<blockquote><b>Саша</b>\n{AUTO_QUESTION}</blockquote>\n"
            "Пока ты за рулём, Daruv может ответить за тебя. Посмотри, как это выглядит.",
            [("Показать автоответ", "auto")],
        )
    if mode == "history":
        return (
            "<b>Что было в чате до правки?</b>\n\n"
            "<blockquote><b>Саша</b>\nВстречаемся в 19:00  ·  <i>изменено</i></blockquote>\n"
            "Посмотри, как выглядит запись изменения в истории Daruv.",
            [("Посмотреть до и после", "history")],
        )
    if mode == "hug":
        return (
            "<b>Как поддержать без длинных слов?</b>\n\n"
            "<blockquote><b>Саша</b>\nДень был тяжёлый. Можно обниму?</blockquote>\n"
            "На команду <code>.обнять Я рядом</code> Дарув ответит анимацией.",
            [("Обнять с Дарувом", "hug")],
        )
    if mode == "media":
        return (
            "<b>Сохрани видео из переписки</b>\n\n"
            "<blockquote><b>Саша</b>\nСкинешь мне этот ролик файлом?</blockquote>\n"
            "Дарув работает с открытыми публикациями в TikTok, Instagram, YouTube и Pinterest.",
            [("Как скачать ролик", "media")],
        )
    if mode in ("play", "split"):
        if mode == "play":
            return (
                "<b>Угадаешь пословицу?</b>\n\n"
                "<blockquote>🐺 😱 🌲 🚫</blockquote>\n"
                "В чате можно загадывать такие загадки друзьям.",
                [("Узнать ответ", "quiz")],
            )
        return (
            "<b>Сколько перевести за ужин?</b>\n\n"
            "<blockquote><b>Саша</b>\nУ нас 1 500 ₽ на четверых. Оставим 10% чаевых?</blockquote>",
            [("Посчитать мою долю", "split")],
        )
    return (
        f"<blockquote><b>Саша</b>\n{INCOMING}</blockquote>\n"
        f"Твой ответ — «{DRAFT}»\n\n<b>Какой стиль примерим?</b>",
        [("Мило ♡", "cute"), ("Смешно", "funny")],
    )


def reply(kind):
    if kind == "auto":
        return (
            f"<blockquote><b>Саша</b>\n{AUTO_QUESTION}</blockquote>\n"
            f"<b>Через 5 минут без ответа</b>\n{AUTO}\n\n"
            "Если ответишь сам, Daruv промолчит. Текст и задержку выбираешь ты.",
            AUTO,
        )
    if kind == "history":
        return (
            "<b>Встреча на час позже</b>\n\n"
            "<blockquote>Было · Встречаемся в 18:00\nСтало · Встречаемся в 19:00</blockquote>\n"
            "Это выдуманный диалог. История Plus работает только после подключения и с включённой записью. "
            "Договорись с собеседником заранее.",
            None,
        )
    if kind == "media":
        return (
            "<b>Как получить файл</b>\n\nСкопируй <code>.dl</code>, добавь пробел и ссылку на публичный ролик. "
            "Отправь мне в личку. Используй видео, которые разрешено скачивать. "
            "Доступность зависит от площадки.",
            ".dl",
        )
    if kind == "split":
        return (
            "<b>По 412,50 ₽ с человека</b>\n\nЧек 1 500 ₽ и чаевые 150 ₽. Всего 1 650 ₽.\n"
            "Для своего счёта замени числа в <code>.split 1500 4 10</code>.",
            ".split 1500 4 10",
        )
    if kind == "quiz":
        return (
            "<b>Волков бояться — в лес не ходить.</b>\n\n"
            "Хочешь новую? В личке работает <code>.quiz эмодзи</code>.",
            ".quiz эмодзи",
        )
    answer = prefs.stylize(DRAFT, kind)
    return (
        f"<blockquote><b>Саша</b>\n{INCOMING}</blockquote>\n"
        f"<b>Ты · {TITLES[kind].lower()}</b>\n{html.escape(answer)}\n\n"
        "<i>Это пример. Сообщение видишь только ты.</i>",
        answer,
    )


def chat_examples():
    """Compile the Mini App's practice dialogue with the real bot's formatter."""
    return {
        "incoming": INCOMING,
        "auto": [AUTO_QUESTION, AUTO],
        "drafts": [
            {"raw": raw, "cute": prefs.stylize(raw, "cute"), "funny": prefs.stylize(raw, "funny")}
            for raw in (DRAFT, "Обернись, я за тобой!", "Уже бегу, встречай!")
        ],
    }


def variants(raw):
    """Return only styles which actually changed the user's draft."""
    text = raw.strip()
    if not text or len(text) > 120 or len(text.encode("utf-16-le")) > 240:
        return []
    results = []
    for key in ("cute", "funny", "confident"):
        value = prefs.stylize(text, key)
        if (
            value != text
            and value not in [x for _, x in results]
            and len(value.encode("utf-16-le")) <= 512
        ):
            results.append((TITLES[key], value))
    return results
