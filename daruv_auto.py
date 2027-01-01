import time


def init_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS daruv_auto_mode (
            owner_id INTEGER PRIMARY KEY,
            inactive INTEGER NOT NULL DEFAULT 0,
            delayed INTEGER NOT NULL DEFAULT 0,
            text TEXT NOT NULL DEFAULT 'Сейчас занят, отвечу позже.',
            since_ts INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS daruv_auto_timing (
            owner_id INTEGER PRIMARY KEY,
            delay_minutes INTEGER NOT NULL DEFAULT 5 CHECK(delay_minutes IN (1,2,3,5,10,15,20,30,45,60))
        );
        CREATE TABLE IF NOT EXISTS daruv_auto_activity (
            owner_id INTEGER PRIMARY KEY, last_ts INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS daruv_auto_pending (
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            bc_id TEXT NOT NULL, due_ts INTEGER NOT NULL,
            sent INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(owner_id, chat_id)
        );
        CREATE INDEX IF NOT EXISTS daruv_auto_due ON daruv_auto_pending(sent,due_ts);
    """)
    conn.commit()

def clean_text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("text")
    return value.strip()


AUTO_DELAY = 300
DELAY_MINUTES = (1, 2, 3, 5, 10, 15, 20, 30, 45, 60)
AUTO_IDLE = 600
AUTO_EXPIRY = 3600
DEFAULT_AUTO_TEXT = "Сейчас занят, отвечу позже."


def auto_mode(conn, uid):
    row = conn.execute("SELECT m.inactive,m.delayed,m.text,m.since_ts,COALESCE(t.delay_minutes,5) FROM daruv_auto_mode m LEFT JOIN daruv_auto_timing t ON m.owner_id=t.owner_id WHERE m.owner_id=?", (uid,)).fetchone()
    if row:
        return dict(inactive=bool(row[0]), delayed=bool(row[1]), text=row[2], since_ts=row[3], delay_minutes=row[4])
    return dict(inactive=False, delayed=False, text=DEFAULT_AUTO_TEXT, since_ts=0, delay_minutes=AUTO_DELAY//60)


def save_delayed_reply(conn, uid, text, delay_minutes=None):
    """Change the delayed reply alone. An empty message disables it.

    The native bot and Mini App edit the same rows. Keep a manual away status,
    the inactivity timer, and sent markers for unanswered conversations intact.
    """
    text = clean_text(text, 500)
    if delay_minutes is not None and (type(delay_minutes) is not int or delay_minutes not in DELAY_MINUTES):
        raise ValueError("delay_minutes")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = auto_mode(conn, uid)
        delay = previous["delay_minutes"] if delay_minutes is None else delay_minutes
        # The inactivity mode shares this message and can still be enabled.
        message = text or (previous["text"] if previous["inactive"] else DEFAULT_AUTO_TEXT)
        conn.execute(
            "INSERT INTO daruv_auto_mode(owner_id, inactive, delayed, text, since_ts) "
            "VALUES (?, 0, ?, ?, ?) ON CONFLICT(owner_id) DO UPDATE "
            "SET delayed=excluded.delayed, text=excluded.text",
            (uid, int(bool(text)), message, int(time.time())),
        )
        conn.execute(
            "INSERT INTO daruv_auto_timing(owner_id, delay_minutes) VALUES (?, ?) "
            "ON CONFLICT(owner_id) DO UPDATE SET delay_minutes=excluded.delay_minutes",
            (uid, delay),
        )
        if not text:
            conn.execute("DELETE FROM daruv_auto_pending WHERE owner_id=? AND sent<=0", (uid,))
        elif previous["delayed"] and delay != previous["delay_minutes"]:
            # Count from the first unanswered message, including time already elapsed.
            conn.execute(
                "UPDATE daruv_auto_pending SET due_ts=due_ts+? WHERE owner_id=? AND sent=0",
                ((delay - previous["delay_minutes"]) * 60, uid),
            )
        return auto_mode(conn, uid)


def auto_owner_activity(conn, uid, chat_id, now=None):
    now = int(time.time()) if now is None else int(now)
    with conn:
        conn.execute("INSERT INTO daruv_auto_activity VALUES (?,?) ON CONFLICT(owner_id) DO UPDATE SET last_ts=MAX(last_ts,excluded.last_ts)", (uid,now))
        conn.execute("DELETE FROM daruv_auto_pending WHERE owner_id=? AND chat_id=?", (uid,chat_id))


def auto_is_inactive(conn, uid, cfg, now=None):
    if not cfg["inactive"]:
        return False
    now = int(time.time()) if now is None else int(now)
    row = conn.execute("SELECT last_ts FROM daruv_auto_activity WHERE owner_id=?", (uid,)).fetchone()
    return now - max(cfg["since_ts"], row[0] if row else 0) >= AUTO_IDLE


def auto_queue(conn, uid, chat_id, bc_id, now=None, immediate=False):
    """One pending or delivered reply per unanswered conversation. New messages do not reset its timer."""
    now = int(time.time()) if now is None else int(now)
    delay = AUTO_DELAY if immediate else auto_mode(conn, uid)["delay_minutes"] * 60
    with conn:
        conn.execute("DELETE FROM daruv_auto_pending WHERE owner_id=? AND chat_id=? AND due_ts<?", (uid,chat_id,now-86400))
        conn.execute("INSERT OR IGNORE INTO daruv_auto_pending(owner_id,chat_id,bc_id,due_ts,sent) VALUES (?,?,?,?,0)",
                     (uid,chat_id,bc_id,now if immediate else now+delay))
        if immediate:
            return conn.execute("UPDATE daruv_auto_pending SET sent=1,due_ts=? WHERE owner_id=? AND chat_id=? AND sent=0", (now,uid,chat_id)).rowcount == 1
    return False


def auto_due(conn, now=None):
    now = int(time.time()) if now is None else int(now)
    with conn:
        conn.execute("DELETE FROM daruv_auto_pending WHERE sent<=0 AND due_ts<?", (now-AUTO_EXPIRY,))
    return conn.execute("SELECT owner_id,chat_id,bc_id,due_ts FROM daruv_auto_pending WHERE sent<=0 AND -sent<=? AND due_ts<=? ORDER BY due_ts LIMIT 50", (now,now)).fetchall()


def auto_claim(conn, uid, chat_id, due_ts):
    with conn:
        return conn.execute("UPDATE daruv_auto_pending SET sent=1 WHERE owner_id=? AND chat_id=? AND due_ts=? AND sent<=0 AND -sent<=?",
                            (uid,chat_id,due_ts,int(time.time()))).rowcount == 1


def auto_retry(conn, uid, chat_id, due_ts, retry_at):
    """Retry a rejected delivery while its original unanswered-message window is open."""
    with conn:
        conn.execute("UPDATE daruv_auto_pending SET sent=? WHERE owner_id=? AND chat_id=? AND due_ts=? AND sent=1",
                     (-int(retry_at), uid, chat_id, due_ts))


def save_auto_settings(conn, uid, body):
    """Independent form sections update only their own rows; validate before transaction."""
    section = body.get("section")
    if section == "home":
        manual = body.get("manual") is True
        inactive = body.get("inactive") is True
        delayed = body.get("delayed") is True
        text = clean_text(body.get("text", ""), 500) or DEFAULT_AUTO_TEXT
        previous = auto_mode(conn, uid)
        delay_minutes = body.get("delay_minutes", previous["delay_minutes"])
        if type(delay_minutes) is not int or delay_minutes not in DELAY_MINUTES:
            raise ValueError("delay_minutes")
        now = int(time.time())
        since = previous["since_ts"] if previous["inactive"] == inactive and previous["since_ts"] else now
        with conn:
            conn.execute("INSERT INTO daruv_auto_mode VALUES (?,?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET inactive=excluded.inactive,delayed=excluded.delayed,text=excluded.text,since_ts=excluded.since_ts",
                         (uid,int(inactive),int(delayed),text,since))
            conn.execute("INSERT INTO daruv_auto_timing(owner_id,delay_minutes) VALUES (?,?) ON CONFLICT(owner_id) DO UPDATE SET delay_minutes=excluded.delay_minutes", (uid,delay_minutes))
            if manual:
                conn.execute("INSERT INTO afk_status(owner_id,reason,since_ts) VALUES(?,?,?) ON CONFLICT(owner_id) DO UPDATE SET reason=excluded.reason", (uid,text,now))
            else:
                conn.execute("DELETE FROM afk_status WHERE owner_id=?", (uid,))
            if previous["inactive"] != inactive or previous["delayed"] != delayed or previous["delay_minutes"] != delay_minutes or manual:
                conn.execute("DELETE FROM daruv_auto_pending WHERE owner_id=?", (uid,))
    elif section == "afk":
        enabled = body.get("enabled") is True
        text = clean_text(body.get("text", ""), 500) or "Занят, отвечу позже"
        with conn:
            if enabled:
                conn.execute("INSERT INTO afk_status(owner_id,reason,since_ts) VALUES(?,?,?) ON CONFLICT(owner_id) DO UPDATE SET reason=excluded.reason,since_ts=excluded.since_ts", (uid, text, int(time.time())))
            else:
                conn.execute("DELETE FROM afk_status WHERE owner_id=?", (uid,))
    elif section == "greet":
        text = clean_text(body.get("text", ""), 1000)
        with conn:
            if text:
                conn.execute("INSERT OR REPLACE INTO pk_greet VALUES (?,?)", (uid,text))
            else:
                conn.execute("DELETE FROM pk_greet WHERE owner_id=?", (uid,))
    elif section == "night":
        enabled = body.get("enabled") is True
        start, end, tz = (int(body.get(k, v)) for k,v in (("start",23),("end",8),("tz",3)))
        text = clean_text(body.get("text",""),500) or "Отвечу утром"
        if not (0 <= start <= 23 and 0 <= end <= 23 and -12 <= tz <= 14) or (enabled and start == end):
            raise ValueError("hours")
        with conn:
            if enabled:
                conn.execute("INSERT OR REPLACE INTO pk_night VALUES (?,?,?,?,?)", (uid,start,end,tz,text))
            else:
                conn.execute("DELETE FROM pk_night WHERE owner_id=?", (uid,))
    elif section == "rules":
        raw = body.get("rules")
        if not isinstance(raw, list) or len(raw)>30:
            raise ValueError("rules")
        rules = {}
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("rule")
            k = clean_text(item.get("keyword",""), 60).lower()
            v = clean_text(item.get("reply",""), 1000)
            if not k or not v or k in rules:
                raise ValueError("rule")
            rules[k]=v
        with conn:
            conn.execute("DELETE FROM pk_autoreply WHERE owner_id=?", (uid,))
            conn.executemany("INSERT INTO pk_autoreply VALUES (?,?,?)", [(uid,k,v) for k,v in rules.items()])
    else:
        raise ValueError("section")
