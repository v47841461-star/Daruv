"""Owner-scoped chat history shared by Telegram and the Mini App.

A change to the user's recording preference and a new history entry serialize
on the SQLite write lock, including when they come from different threads.
"""
import time

from daruv_preferences import history_enabled

DAY = 86400
CACHE_DAYS = 14
LOG_DAYS = 60


def init(conn):
    conn.executescript("""
        CREATE INDEX IF NOT EXISTS idx_cached_expiry ON cached_messages(created_at);
        CREATE INDEX IF NOT EXISTS idx_cached_owner ON cached_messages(owner_id,chat_id,created_at);
        CREATE INDEX IF NOT EXISTS idx_message_expiry ON chat_log(ts);
        CREATE INDEX IF NOT EXISTS idx_peers_expiry ON chat_peers(last_ts);
        CREATE INDEX IF NOT EXISTS idx_daruv_recent ON chat_peers(owner_id,last_ts,chat_id);
        CREATE INDEX IF NOT EXISTS idx_daruv_removed ON chat_log(owner_id,chat_id,deleted) WHERE deleted=1;
    """)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # Once only. Do not scan the entire cache at every restart or resurrect
        # expired records, and never promote unverified old attachment IDs.
        if conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES ('migration:chat-log:v1','1')").rowcount:
            conn.execute("""
                INSERT OR IGNORE INTO chat_log
                (owner_id,chat_id,message_id,is_out,content_type,text_content,file_id,ts)
                SELECT owner_id,chat_id,message_id,0,content_type,text_content,NULL,created_at
                FROM cached_messages WHERE created_at>=?
            """, (int(time.time()) - CACHE_DAYS * DAY,))
            conn.execute("""
                INSERT OR IGNORE INTO chat_peers (owner_id,chat_id,username,name,last_ts)
                SELECT owner_id,chat_id,sender_username,sender_name,MAX(created_at)
                FROM cached_messages WHERE sender_id=chat_id AND created_at>=?
                GROUP BY owner_id,chat_id
            """, (int(time.time()) - CACHE_DAYS * DAY,))


def store(conn, owner, message, payload, now=None):
    """Save the log, the incoming deletion cache and the peer in one commit.

    The caller has already removed file IDs that cannot be saved. Telegram
    retries keep the original ordering and cannot override edits or deletions.
    """
    if getattr(message, "has_protected_content", False):
        return False
    chat, sender = message.chat, message.from_user
    incoming = sender.id != owner
    kind, text, permitted_file = payload
    now = int(time.time()) if now is None else now
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not history_enabled(conn, owner):
            return False
        inserted = conn.execute(
            "INSERT INTO chat_log(owner_id,chat_id,message_id,is_out,content_type,text_content,ts) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner_id,chat_id,message_id) DO NOTHING",
            (owner, chat.id, message.message_id, int(not incoming), kind, text, now),
        ).rowcount
        if not inserted:
            return False
        if incoming:
            conn.execute(
                "INSERT INTO cached_messages(business_connection_id,chat_id,message_id,owner_id,sender_id,"
                "sender_username,sender_name,content_type,text_content,file_id,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (message.business_connection_id, chat.id, message.message_id, owner, sender.id,
                 sender.username or "", sender.full_name or "", kind, text, permitted_file, now),
            )
        username = getattr(chat, "username", None) or ""
        name = getattr(chat, "full_name", None) or getattr(chat, "first_name", None) or ""
        conn.execute("""
            INSERT INTO chat_peers(owner_id,chat_id,username,name,last_ts) VALUES(?,?,?,?,?)
            ON CONFLICT(owner_id,chat_id) DO UPDATE SET
              username=COALESCE(NULLIF(excluded.username,''),chat_peers.username),
              name=COALESCE(NULLIF(excluded.name,''),chat_peers.name), last_ts=excluded.last_ts
        """, (owner, chat.id, username, name, now))
    return True


def edit(conn, owner, message, payload):
    """Update both copies. Removing the consent caption also drops the stored file ID."""
    kind, text, permitted_file = payload
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not history_enabled(conn, owner):
            return False
        ids = (owner, message.chat.id, message.message_id)
        if getattr(message, "has_protected_content", False):
            # A protected update must never expose its replacement contents.
            conn.execute("DELETE FROM cached_messages WHERE owner_id=? AND chat_id=? AND message_id=?", ids)
            conn.execute("DELETE FROM chat_log WHERE owner_id=? AND chat_id=? AND message_id=?", ids)
            return False
        changed = conn.execute(
            "UPDATE chat_log SET text_content=?,content_type=?,edited=1,file_id=NULL "
            "WHERE owner_id=? AND chat_id=? AND message_id=? AND deleted=0", (text, kind, *ids)
        ).rowcount
        if changed:
            conn.execute(
                "UPDATE cached_messages SET text_content=?,content_type=?,file_id=? "
                "WHERE owner_id=? AND chat_id=? AND message_id=? AND business_connection_id=?",
                (text, kind, permitted_file, *ids, message.business_connection_id),
            )
        return bool(changed)


def mark_deleted(conn, owner, connection, chat_id, message_ids, now=None):
    """Consume each incoming cache row at most once, even on duplicate updates."""
    now = int(time.time()) if now is None else now
    notices = []
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if not history_enabled(conn, owner):
            return []
        for mid in message_ids:
            ids = (owner, chat_id, mid)
            cached = conn.execute(
                "SELECT * FROM cached_messages WHERE owner_id=? AND chat_id=? AND message_id=? "
                "AND business_connection_id=? AND created_at>=?",
                (*ids, connection, now - CACHE_DAYS * DAY),
            ).fetchone()
            conn.execute(
                "UPDATE chat_log SET deleted=1,file_id=COALESCE(?,file_id) "
                "WHERE owner_id=? AND chat_id=? AND message_id=?",
                (cached["file_id"] if cached else None, *ids),
            )
            if not cached:
                continue
            conn.execute("DELETE FROM cached_messages WHERE owner_id=? AND chat_id=? AND message_id=? "
                         "AND business_connection_id=?", (*ids, connection))
            if cached["sender_id"] == owner:
                continue
            conn.execute(
                "INSERT INTO deleted_messages(owner_id,chat_id,peer_username,peer_name,content_type,"
                "text_content,file_id,deleted_at) VALUES(?,?,?,?,?,?,?,?)",
                (owner, chat_id, cached["sender_username"], cached["sender_name"], cached["content_type"],
                 cached["text_content"], cached["file_id"], now),
            )
            notices.append(cached)
    return notices


def clear(conn, owner):
    """Pause recording and erase an owner's history from the live database. Preserve other accounts and billing."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO daruv_paused_history(user_id) VALUES(?)", (owner,))
        for table in ("cached_messages", "deleted_messages", "chat_log", "chat_peers", "pk_names", "pk_stats"):
            conn.execute(f"DELETE FROM {table} WHERE owner_id=?", (owner,))


def prune(conn, now=None, batch=1000):
    """Do bounded indexed work once per minute, never scan all messages on a new update."""
    now = int(time.time()) if now is None else now
    with conn:
        for table, stamp, days in (("cached_messages", "created_at", CACHE_DAYS), ("chat_log", "ts", LOG_DAYS)):
            conn.execute(f"DELETE FROM {table} WHERE rowid IN "
                         f"(SELECT rowid FROM {table} WHERE {stamp}<? ORDER BY {stamp} LIMIT ?)",
                         (now - days * DAY, batch))
        conn.execute("DELETE FROM chat_peers WHERE rowid IN "
                     "(SELECT rowid FROM chat_peers WHERE last_ts<? ORDER BY last_ts LIMIT ?)",
                     (now - LOG_DAYS * DAY, batch))
