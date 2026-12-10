"""Opt-in newcomer checks for Daruv groups, independent of advertising."""
from collections import OrderedDict, deque
from dataclasses import dataclass
from time import time

ADMIN = {"administrator", "creator"}


def member_status(member):
    if member.status in {"member", *ADMIN}:
        return True
    if member.status == "restricted":
        return bool(member.is_member)
    if member.status in {"left", "kicked"}:
        return False
    return None


@dataclass(frozen=True)
class Decision:
    delete: bool = False
    notify: bool = False


class Newcomers:
    def __init__(self, conn, clock=time):
        self.conn = conn
        self.clock = clock
        self.limits = OrderedDict()
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS daruv_newcomer_groups (
            chat_id INTEGER PRIMARY KEY, started_at INTEGER NOT NULL, expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS daruv_newcomers (
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, joined_at INTEGER NOT NULL,
            passed INTEGER NOT NULL DEFAULT 0, notified INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (chat_id, user_id)
        );
        """)
        self.clean()

    def clean(self):
        with self.conn:
            self.conn.execute("DELETE FROM daruv_newcomers WHERE chat_id IN "
                              "(SELECT chat_id FROM daruv_newcomer_groups WHERE expires_at<=?)",
                              (int(self.clock()),))
            self.conn.execute("DELETE FROM daruv_newcomer_groups WHERE expires_at<=?",(int(self.clock()),))

    def enable(self, chat_id, hours):
        self.clean()
        now = int(self.clock())
        with self.conn:
            self.conn.execute("INSERT INTO daruv_newcomer_groups VALUES (?,?,?) "
                              "ON CONFLICT(chat_id) DO UPDATE SET expires_at=excluded.expires_at",
                              (chat_id, now, now + 3600 * hours))

    def disable(self, chat_id):
        with self.conn:
            self.conn.execute("DELETE FROM daruv_newcomer_groups WHERE chat_id=?",(chat_id,))
            self.conn.execute("DELETE FROM daruv_newcomers WHERE chat_id=?",(chat_id,))

    def window(self, chat_id):
        return self.conn.execute("SELECT started_at,expires_at FROM daruv_newcomer_groups "
                                 "WHERE chat_id=? AND expires_at>?",(chat_id,int(self.clock()))).fetchone()

    def joined(self, chat_id, user_id, at):
        window = self.window(chat_id)
        if not window or not window[0] <= at < window[1]:
            return
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO daruv_newcomers(chat_id,user_id,joined_at) VALUES (?,?,?)",
                              (chat_id,user_id,at))

    def pending(self, chat_id, user_id, at):
        if not 0 <= self.clock()-at <= 60 or not self.window(chat_id):
            return False
        return bool(self.conn.execute("SELECT 1 FROM daruv_newcomers "
                                      "WHERE chat_id=? AND user_id=? AND joined_at<=? AND passed=0",
                                      (chat_id,user_id,at)).fetchone())

    def mark_notified(self, chat_id, user_id):
        with self.conn:
            self.conn.execute("UPDATE daruv_newcomers SET notified=1 WHERE chat_id=? AND user_id=?",(chat_id,user_id))

    def decide(self, chat_id, user_id, at, subscription, opened_vote):
        if subscription is None or not self.pending(chat_id,user_id,at):
            return Decision()
        if subscription and opened_vote:
            with self.conn:
                self.conn.execute("UPDATE daruv_newcomers SET passed=1 WHERE chat_id=? AND user_id=?",(chat_id,user_id))
            return Decision()
        row = self.conn.execute("SELECT notified FROM daruv_newcomers WHERE chat_id=? AND user_id=?",
                                (chat_id,user_id)).fetchone()
        now = self.clock()
        queue = self.limits.setdefault(chat_id, deque())
        self.limits.move_to_end(chat_id)
        while len(self.limits) > 500:
            self.limits.popitem(last=False)
        while queue and now-queue[0] >= 60:
            queue.popleft()
        if len(queue) >= 20:
            return Decision()
        queue.append(now)
        return Decision(True, not bool(row[0]))
