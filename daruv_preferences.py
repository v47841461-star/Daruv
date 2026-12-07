"""Small account settings shared by the Telegram bot and Mini App."""
import logging
import re
import sqlite3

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


# label, icon, intro for unfamiliar phrases, greeting, thanks, agreement
STYLES = {
    "natural": ("Без стиля", "◯", "", "Привет", "Спасибо", "Хорошо"),
    "funny": ("Смешной", "🤣", "", "Здарова", "Спасибки", "Лады"),
    "cute": ("Милый", "💕", "Слушай, ", "Приветик", "Спасибочки", "Хорошенько"),
    "confident": ("Уверенный", "😎", "По делу. ", "Привет", "Благодарю", "Договорились"),
    "cold": ("Холодный", "🧊", "Кратко. ", "Слушаю", "Принято", "Ок"),
    "kind": ("Добрый", "🫶", "Если удобно, ", "Рад тебя видеть", "Спасибо тебе", "С удовольствием"),
    "smart": ("Умный", "🧠", "Моя мысль такая: ", "Приветствую", "Благодарю", "Согласен"),
    "beautiful": ("Красивый", "✨", "✦ ", "Добрый день", "От души благодарю", "Прекрасно"),
    "bold": ("Дерзкий", "🔥", "Так, слушай. ", "Йо", "Респект", "По рукам"),
    "lazy": ("Ленивый", "💤", "короче, ", "прив", "спс", "ок"),
    "gentle": ("Нежный", "🌸", "Знаешь, ", "Привет, солнышко", "Большое спасибо", "Конечно"),
}
PROTECTED = r"(https?://\S+|www\.\S+|t\.me/\S+|@[\w]+|\x60[^\x60]*\x60)"
WORDS = {"привет": 3, "приветик": 3, "спасибо": 4, "хорошо": 5}

def stylize(raw, key):
    text = raw.strip()
    if not text or key not in STYLES or key == "natural":
        return text
    rule = STYLES[key]
    parts = re.split(PROTECTED, text, flags=re.I)
    changed = False
    for i in range(0, len(parts), 2):
        def word(match):
            nonlocal changed
            value = match.group()
            slot = WORDS.get(value.lower())
            if slot is not None:
                value = rule[slot]
                changed = True
            if key == "funny":
                value = "".join(c.upper() if n % 3 == 2 or n % 3 == 1 else c.lower() for n,c in enumerate(value))
            return value
        parts[i] = re.sub(r"[а-яёa-z]+", word, parts[i], flags=re.I)
    if not any(p.strip() for p in parts[::2]):
        return text
    return ("" if key == "funny" or changed else rule[2]) + "".join(parts)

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
