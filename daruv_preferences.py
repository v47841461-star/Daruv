"""Small account settings shared by the Telegram bot and Mini App."""
import json
import logging
import re
import sqlite3

from daruv_style_lexicon import PHRASES, STYLE_KEYS
from daruv_style_bank import stylize_productive
from daruv_style_slang import END as SLANG_BOUNDARY, RAW_STYLE, slang_clause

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
        conn.execute("INSERT INTO daruv_feedback VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason",
                     (uid, reason))


# User-visible names; the phrase data lives in daruv_style_lexicon.py.
STYLES = {
    "natural": ("Без стиля", "◯"), "funny": ("Смешной", "🤣"),
    "cute": ("Милый", "💕"), "confident": ("Уверенный", "😎"),
    "cold": ("Холодный", "🧊"), "kind": ("Добрый", "🫶"),
    "smart": ("Умный", "🧠"), "beautiful": ("Красивый", "✨"),
    "bold": ("Дерзкий", "🔥"), "lazy": ("Ленивый", "💤"),
    "gentle": ("Нежный", "🌸"), RAW_STYLE: ("Дерзкий с матом", "🤬"),
}
STYLE_EXAMPLE = "Привет! Спасибо за помощь, отвечу позже."
STYLE_MARKER = "/* DARUV_STYLE_PREVIEW */{}"
PROTECTED = re.compile(
    r'(https?://[^\s]+|tg://[^\s]+|(?:www\.|t\.me/)[^\s]+|'
    r'[\w.+-]+@[\w.-]+\.[\w-]+|(?:[\w-]+\.)+[a-zа-я]{2,}(?:/[^\s]*)?|'
    r'[@#][\w]+|`[^`]*`|«[^»]*»|“[^”]*”|"[^"]*"|<[^<>]*>)',
    re.IGNORECASE,
)
CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
CRITICAL = re.compile(
    r"\b(?:sos|срочно|пожар\w*|горит|помогите|скорая|полиция|авари\w*|"
    r"умира\w*|умер\w*|смерт\w*|погиб\w*|больниц\w*|суицид\w*|"
    r"не могу дышать|навредить себе|мне плохо)\b", re.IGNORECASE,
)
FALLBACK_PREFIX = {
    "confident": "По делу: ", "smart": "Суть: ",
    "beautiful": "✦ ", "bold": "Прямо: ",
}
FALLBACK_SUFFIX = {"cute": " ♡", "kind": " 🙂", "gentle": " 🌸"}


def _key(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def _load_phrases():
    result = {}
    standalone = set()
    for line in PHRASES.strip().splitlines():
        origins, *variants = line.strip().split("|")
        if len(variants) != len(STYLE_KEYS) or not all(variants):
            raise ValueError(f"Bad style dictionary row: {origins}")
        whole = origins.startswith("!")
        for alias in origins.lstrip("!").split("/"):
            name = _key(alias)
            entry = tuple(variants)
            if name in result and result[name] != entry:
                raise ValueError(f"Conflicting style aliases: {name}")
            result[name] = entry
            if whole:
                standalone.add(name)
    return result, standalone


LEXICON, STANDALONE = _load_phrases()
STYLE_COLUMN = dict(zip(STYLE_KEYS, range(len(STYLE_KEYS))))
CLAUSE_WORD = re.compile(r"^[^\w]*$", re.UNICODE)
CLAUSE_BREAK = re.compile(r"[.!?…\n][ \t]*$")
PHRASE_MATCH = re.compile(
    r"(?<![\w-])(?:" + "|".join(
        re.escape(alias).replace(r"\ ", r"[ \t]+").replace("е", "[её]")
        for alias in sorted(LEXICON, key=lambda a: (len(a), a), reverse=True)
    ) + r")(?![\w-])",
    re.IGNORECASE,
)


def _with_case(original, alternate):
    if original.isupper():
        return alternate.upper()
    if original and original[0].islower():
        return alternate[:1].lower() + alternate[1:]
    return alternate


def _fallback(text, pieces, style):
    # Unknown words are not forcibly synonymized. Keep identifiers, quoted
    # phrases and Latin words verbatim; change only the surrounding tone.
    if len(text) > 500 or not any(CYRILLIC.search(p) for p in pieces[::2]):
        return text
    if style == "funny":
        for i in range(0, len(pieces), 2):
            # One playful word, not full-message random capitalization.
            match = re.search(r"(?<!\w)[а-яё]{5,}(?!\w)", pieces[i])
            if match:
                word = match.group()
                mixed = "".join(c.upper() if n % 3 == 2 else c for n, c in enumerate(word))
                pieces[i] = pieces[i][:match.start()] + mixed + pieces[i][match.end():]
                return "".join(pieces)
        return text + " 😄"
    if style in FALLBACK_SUFFIX:
        return text + FALLBACK_SUFFIX[style]
    if style in FALLBACK_PREFIX:
        return FALLBACK_PREFIX[style] + text
    if style == "cold":
        return text if text[-1] in ".!?…" else text + "."
    if style == "lazy":
        return text if text[-1] in ".!?…" else text + "…"
    return text


def stylize(raw, key):
    text = raw.strip()
    if not text or key not in STYLES or key == "natural" or text.startswith((".", "/", "!")) or CRITICAL.search(text):
        return text
    pieces = PROTECTED.split(text)
    if len(pieces) == 1:
        clauses = SLANG_BOUNDARY.split(text)
        slang_changed = False
        for i in range(0, len(clauses), 2):
            clause = clauses[i]
            if not clause or (key != RAW_STYLE and _key(clause) in LEXICON):
                continue
            if (new := slang_clause(clause, key)) is not None:
                clauses[i] = new
                slang_changed = True
        if slang_changed:
            # Give untouched known clauses their regular style in mixed messages.
            if key != RAW_STYLE:
                for i in range(0, len(clauses), 2):
                    if (entry := LEXICON.get(_key(clauses[i]))) is not None:
                        clauses[i] = _with_case(clauses[i], entry[STYLE_COLUMN[key]])
            return "".join(clauses)
    if key == RAW_STYLE:
        if len(pieces) != 1:
            return text
        return stylize_productive(text, "bold") or text
    index = STYLE_COLUMN[key]
    found = False
    offset = 0

    for j, piece in enumerate(pieces):
        start = offset
        offset += len(piece)
        if j % 2:
            continue
        def choose(match):
            nonlocal found
            value = match.group()
            alias = _key(value)
            if alias in STANDALONE:
                if not (CLAUSE_WORD.fullmatch(text[:start + match.start()]) and
                        CLAUSE_WORD.fullmatch(text[start + match.end():])):
                    return value
            else:
                before = text[:start + match.start()]
                if not (CLAUSE_WORD.fullmatch(before) or CLAUSE_BREAK.search(before) or
                        ("," in before and before.rstrip().endswith(","))):
                    return value
            after = text[start + match.end():]
            # Do not replace the first half of a sentence if a longer
            # grammatical construction follows that the dictionary didn't cover.
            if re.match(r"[ \t]+[а-яёa-z]", after, re.IGNORECASE):
                return value
            found = True
            return _with_case(value, LEXICON[alias][index])
        pieces[j] = PHRASE_MATCH.sub(choose, piece)

    if found:
        return "".join(pieces)
    if len(pieces) == 1:
        expanded = stylize_productive(text, key)
        if expanded is not None:
            return expanded
    return _fallback(text, pieces, key)


def style_examples():
    return {key: stylize("Это очень круто! Спасибо за помощь."
                         if key == RAW_STYLE else STYLE_EXAMPLE, key) for key in STYLES}


def render_style_examples(html):
    examples = style_examples()
    data = json.dumps(examples, ensure_ascii=False).replace("<", "\\u003c")
    return html.replace(STYLE_MARKER, data, 1)


def ensure(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS daruv_preferences(user_id INTEGER PRIMARY KEY, style TEXT DEFAULT 'natural', sound INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS daruv_outgoing_style(user_id INTEGER PRIMARY KEY, style TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS daruv_feedback(user_id INTEGER PRIMARY KEY, reason TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS daruv_activity(user_id INTEGER NOT NULL, stage TEXT NOT NULL, PRIMARY KEY(user_id,stage))")

def settings(conn, uid):
    row = conn.execute("SELECT style,sound FROM daruv_preferences WHERE user_id=?", (uid,)).fetchone()
    return {"style":row[0] if row else "natural", "sound":bool(row[1]) if row else False,
            "outgoing_style":outgoing_style(conn,uid)}

def outgoing_style(conn, uid):
    row = conn.execute("SELECT style FROM daruv_outgoing_style WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row and row[0] in STYLES else "natural"

def save(conn, uid, key, value):
    if key == "outgoing_style" and isinstance(value, str) and value in STYLES:
        sql = "INSERT INTO daruv_outgoing_style(user_id,style) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET style=excluded.style"
    elif key == "style" and isinstance(value, str) and value in STYLES:
        sql = "INSERT INTO daruv_preferences(user_id,style) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET style=excluded.style"
    elif key == "sound" and type(value) is bool:
        sql = "INSERT INTO daruv_preferences(user_id,sound) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET sound=excluded.sound"
    else:
        raise ValueError("preference")
    with conn:
        conn.execute(sql, (uid,value))
    return settings(conn,uid)

def record(conn, uid, stage):
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO daruv_activity VALUES(?,?)", (uid, stage))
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
