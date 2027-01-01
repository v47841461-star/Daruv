"""Small account settings shared by the Telegram bot and Mini App."""

import json
import logging
import re
import sqlite3
import time
from hashlib import blake2s
from itertools import pairwise

FEEDBACK_REASONS = {
    "settings": "Не нашёл настройки",
    "access": "Не хочу давать доступ",
    "value": "Не понял, зачем Plus",
    "cost": "Дорого",
    "subscribe": "Не хочу подписываться",
    "other_bot": "Выбрал другого бота",
    "other": "Другая причина",
}


def save_feedback(conn, uid, reason):
    if not isinstance(reason, str) or reason not in FEEDBACK_REASONS:
        raise ValueError("reason")
    with conn:
        conn.execute(
            "INSERT INTO daruv_feedback VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason",
            (uid, reason),
        )


# Stable user settings; formatting does not depend on a phrase database.
RAW_STYLE = "bold_raw"
STYLES = {
    "natural": ("Без стиля", "◯"),
    "funny": ("Смешной", "🤣"),
    "cute": ("Милый", "💕"),
    "confident": ("Уверенный", "😎"),
    "cold": ("Холодный", "🧊"),
    "kind": ("Добрый", "🫶"),
    "smart": ("Умный", "🧠"),
    "beautiful": ("Красивый", "✨"),
    "bold": ("Дерзкий", "🔥"),
    "lazy": ("Ленивый", "💤"),
    "gentle": ("Нежный", "🌸"),
    RAW_STYLE: ("Дерзкий с матом", "🤬"),
}
STYLE_EXAMPLE = "Привет! Спасибо за помощь, отвечу позже."
STYLE_MARKER = "/* DARUV_STYLE_PREVIEW */{}"
# Apply the email and hostname patterns only at the start of a candidate.
# A long word with no dot or '@' must not stall processing of other chats.
PROTECTED = re.compile(
    r"(https?://[^\s]+|tg://[^\s]+|(?:www\.|t\.me/)[^\s]+|"
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[\w-]+|(?<![\w.-])(?:[\w-]+\.)+[a-zа-яё]{2,}(?:/[^\s]*)?|"
    r'[@#][\w]+|`[^`]*`|«[^»]*»|“[^”]*”|"[^"]*"|<[^<>]*>)',
    re.IGNORECASE,
)
CRITICAL = re.compile(
    r"\d(?:[\s().+\-–—]*\d){3,}|"
    r"\b(?:sos|срочно|пожар\w*|горит|помогите|скор(?:ая|ую|ой)|полици[яию]|авари\w*|"
    r"умира\w*|умер\w*|смерт\w*|погиб\w*|больниц\w*|суицид\w*|"
    r"не\s+могу\s+дышать|задыхаюсь|навредить\s+себе|мне(?:\s+\w+){0,2}\s+плохо|"
    r"парол\w*|пин(?:[- ]?код\w*)?|pin|(?:смс|sms)[\s:—-]*\d+|otp|cvv|cvc|password|"
    r"код[\s:—-]*\d(?:[\s-]?\d){2,}|код\w*\s+(?:(?:из|для)\s+)?"
    r"(?:вход\w*|подтверждени\w*|доступ\w*|смс|sms))\b",
    re.IGNORECASE,
)

LETTER_WORD = re.compile(r"(?<!\w)([A-Za-zА-Яа-яЁё]+)(?!\w)")
SWEAR = re.compile(r"\b(?:бл(?:я|я[дт]ь)|сука|нахуй|пизд\w*|оху\w*|заеб\w*)\b", re.IGNORECASE)
PAIRS = {
    "funny": (("😆 ", " 😸"), ("🤣 ", " 😹"), ("🤭 ", " 😂")),
    "cute": (("♡ ", " 🫧"), ("🎀 ", " ♡"), ("💕 ", " ♡")),
    "kind": (("", " 🫶"), ("", " ☀️"), ("", " 🤍")),
    "smart": (("〔", "〕"), ("• ", ""), ("⟦", "⟧")),
    "beautiful": (("✦ ", " ✦"), ("⋆ ", " ⋆"), ("✨ ", " ✧")),
    "bold": (("⚡ ", ""), ("", " 🔥"), ("» ", "")),
    "lazy": (("", " 💤"), ("", " …"), ("", " 😴")),
    "gentle": (("🌸 ", " ♡"), ("", " 🌷"), ("❀ ", " ❀")),
}
RAW_PREFIXES = ("Блять, ", "Бля, ", "Блядь, ")
INLINE = {
    "funny": ("✦", "☆", "✧"),
    "cute": ("♡", "୨୧"),
    "confident": ("›", "»"),
    "kind": ("☀", "✿"),
    "smart": ("·", "∙"),
    "beautiful": ("✧", "⋆"),
    "bold": ("✦", "ϟ"),
    "lazy": ("…",),
    "gentle": ("❀", "♡"),
}
GLUE = {
    "не",
    "ни",
    "без",
    "для",
    "под",
    "над",
    "перед",
    "через",
    "из",
    "до",
    "после",
    "в",
    "на",
    "к",
    "с",
    "у",
    "о",
    "об",
    "от",
    "по",
    "за",
    "про",
    "может",
    "будет",
    "очень",
    "только",
    "это",
}
INLINE_GAP = re.compile(r"[,.!?…]?( +)")


def _styled_case(word, mode, first):
    # Keep acronyms and identifiers intact; alter only the letter case.
    if word.isupper() and len(word) > 1:
        return word
    if mode == "funny" and len(word) >= 3:
        return "".join(c.upper() if i >= 2 and i % 2 == 0 else c.lower() for i, c in enumerate(word))
    if mode in {"cold", "lazy", "cute", "gentle"} and first:
        return word[:1].lower() + word[1:]
    if mode in {"bold", "confident"} and first and len(word) >= 3:
        return word.upper()
    return word


def _inner_accent(body, style, seed):
    marks = INLINE.get(style)
    if not marks or "\n" in body:
        return body
    words = list(LETTER_WORD.finditer(body))
    if len(words) < 3:
        return body
    candidates = []
    for left, right in pairwise(words):
        gap = INLINE_GAP.fullmatch(body, left.end(), right.start())
        if not gap:
            continue
        before, after = left[0].casefold(), right[0].casefold()
        # Don't insert into "не хочу", "в 15:00", dates or punctuation-only gaps.
        if len(before) >= 3 and len(after) >= 3 and before not in GLUE and after not in GLUE:
            candidates.append(gap.start(1))
    if not candidates:
        return body
    closest = sorted(candidates, key=lambda x: abs(len(body) // 2 - x))[:3]
    index = closest[seed % len(closest)]
    mark = marks[(seed // len(closest)) % len(marks)]
    return body[:index] + " " + mark + body[index:]


def stylize(raw, key):
    """Style only the surface of an opted-in message. Never rewrite its words."""
    if not raw or key not in STYLES or key == "natural" or len(raw) > 4096:
        return raw
    text = raw.strip()
    if not text or text.startswith((".", "/", "!")) or PROTECTED.search(text) or CRITICAL.search(text):
        return raw
    if not any(len(m[0]) >= 3 for m in LETTER_WORD.finditer(text)):
        return raw
    if key == "bold_raw" and SWEAR.search(text):
        return raw
    # Stable pseudo-random variation by text, so a retried Telegram update
    # cannot get a different decoration. The hash is never stored or sent.
    seed = int.from_bytes(blake2s((key + "\0" + text).encode(), digest_size=2).digest(), "big")
    visited = False

    def adjust(match):
        nonlocal visited
        value = _styled_case(match[0], key, not visited)
        visited = True
        return value

    body = _inner_accent(LETTER_WORD.sub(adjust, text), key, seed)
    if key == "bold_raw":
        lead, tail = RAW_PREFIXES[seed % len(RAW_PREFIXES)], ""
    elif key in PAIRS:
        group = PAIRS[key]
        lead, tail = group[seed % len(group)]
    else:
        lead = tail = ""
    left = raw[: len(raw) - len(raw.lstrip())]
    right = raw[len(raw.rstrip()) :]
    result = left + lead + body + tail + right
    return result if len(result.encode("utf-16-le")) <= 8192 else raw


def style_examples():
    return {key: stylize(STYLE_EXAMPLE, key) for key in STYLES}


def render_style_examples(html):
    examples = style_examples()
    data = json.dumps(examples, ensure_ascii=False).replace("<", "\\u003c")
    return html.replace(STYLE_MARKER, data, 1)


def ensure(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS daruv_paused_history(user_id INTEGER PRIMARY KEY)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS daruv_preferences(user_id INTEGER PRIMARY KEY, style TEXT DEFAULT 'natural', sound INTEGER DEFAULT 0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS daruv_outgoing_style(user_id INTEGER PRIMARY KEY, style TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS daruv_feedback(user_id INTEGER PRIMARY KEY, reason TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS daruv_activity(user_id INTEGER NOT NULL, stage TEXT NOT NULL, PRIMARY KEY(user_id,stage))"
    )


def history_enabled(conn, uid):
    return conn.execute("SELECT 1 FROM daruv_paused_history WHERE user_id=?", (uid,)).fetchone() is None


def settings(conn, uid):
    # Read all switches from one SQLite snapshot, regardless of a concurrent
    # change through the native Telegram menu or another Mini App tab.
    style, sound, outgoing, history = conn.execute(
        """SELECT p.style, p.sound, o.style, h.user_id IS NULL
           FROM (SELECT ? AS user_id) u
           LEFT JOIN daruv_preferences p ON p.user_id=u.user_id
           LEFT JOIN daruv_outgoing_style o ON o.user_id=u.user_id
           LEFT JOIN daruv_paused_history h ON h.user_id=u.user_id""",
        (uid,),
    ).fetchone()
    return {
        "history": bool(history),
        "style": style if style in STYLES else "natural",
        "sound": bool(sound),
        "outgoing_style": outgoing if outgoing in STYLES else "natural",
    }


def outgoing_style(conn, uid):
    row = conn.execute("SELECT style FROM daruv_outgoing_style WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row and row[0] in STYLES else "natural"


def save(conn, uid, key, value):
    if key == "history" and type(value) is bool:
        with conn:
            sql = (
                "DELETE FROM daruv_paused_history WHERE user_id=?"
                if value
                else "INSERT OR IGNORE INTO daruv_paused_history(user_id) VALUES(?)"
            )
            conn.execute(sql, (uid,))
        return settings(conn, uid)
    if key == "outgoing_style" and isinstance(value, str) and value in STYLES:
        sql = "INSERT INTO daruv_outgoing_style(user_id,style) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET style=excluded.style"
    elif key == "style" and isinstance(value, str) and value in STYLES:
        sql = "INSERT INTO daruv_preferences(user_id,style) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET style=excluded.style"
    elif key == "sound" and type(value) is bool:
        sql = "INSERT INTO daruv_preferences(user_id,sound) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET sound=excluded.sound"
    else:
        raise ValueError("preference")
    with conn:
        conn.execute(sql, (uid, value))
    return settings(conn, uid)


def _tool_visit(conn, uid, now):
    """Three yes/no flags relative to registration. Never store commands or exact visit times."""
    row = conn.execute("SELECT created_at FROM users WHERE user_id=?", (uid,)).fetchone()
    if not row or not row[0] or row[0] > now:
        return
    day = (now - row[0]) // 86400
    if day not in (0, 1, 7):
        return
    if day and not conn.execute(
        "SELECT 1 FROM daruv_activity WHERE user_id=? AND stage='tool_day0'", (uid,)
    ).fetchone():
        return
    conn.execute("INSERT OR IGNORE INTO daruv_activity VALUES(?,?)", (uid, f"tool_day{day}"))


def growth(conn, now=None):
    """Same rolling cohort in both dashboards, with incomplete windows left out."""
    now = int(time.time()) if now is None else int(now)
    row = conn.execute(
        """
        SELECT COUNT(*) AS started,
          COUNT(CASE WHEN u.created_at<=:day2 THEN 1 END) AS eligible1,
          COUNT(CASE WHEN u.created_at<=:day2 AND d1.user_id IS NOT NULL THEN 1 END) AS returned1,
          COUNT(CASE WHEN u.created_at<=:day8 THEN 1 END) AS eligible7,
          COUNT(CASE WHEN u.created_at<=:day8 AND d7.user_id IS NOT NULL THEN 1 END) AS returned7
        FROM users u JOIN daruv_activity a ON a.user_id=u.user_id AND a.stage='tool_day0'
        LEFT JOIN daruv_activity d1 ON d1.user_id=u.user_id AND d1.stage='tool_day1'
        LEFT JOIN daruv_activity d7 ON d7.user_id=u.user_id AND d7.stage='tool_day7'
        WHERE u.created_at BETWEEN :month AND :now
        """,
        {"day2":now-2*86400, "day8":now-8*86400, "month":now-30*86400, "now":now}
    ).fetchone()
    opened = conn.execute("SELECT COUNT(*) FROM daruv_activity WHERE stage='opened_share'").fetchone()[0]
    return dict(zip(("started","eligible1","returned1","eligible7","returned7"), row), opened=opened)


def record(conn, uid, stage, *, now=None):
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO daruv_activity VALUES(?,?)", (uid, stage))
            if stage == "used_tool":
                _tool_visit(conn, uid, int(time.time()) if now is None else int(now))
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning("Could not record activity (%s)", type(exc).__name__)


def redeem_discovery_day(conn, uid, now):
    """Grant an account one 24-hour bonus atomically, never changing a lifetime plan."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT plus_until FROM users WHERE user_id=?", (uid,)).fetchone()
        if row is None:
            return "start_required"
        if row[0] == -1:
            return "forever"
        added = conn.execute(
            "INSERT INTO daruv_activity(user_id,stage) VALUES(?,?) ON CONFLICT(user_id,stage) DO NOTHING",
            (uid, "discovery_day_v1"),
        ).rowcount
        if not added:
            return "already"
        conn.execute(
            "UPDATE users SET plus_until=MAX(COALESCE(plus_until,0),?)+86400 WHERE user_id=?",
            (now, uid),
        )
        return "granted"
