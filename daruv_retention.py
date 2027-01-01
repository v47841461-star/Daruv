"""One private return offer, shared by Telegram, Mini App and the balance checkout.

Only voluntary bot interactions count as a visit. A dormant account doesn't need to
opt into notifications to see the offer on its next visit. The bot doesn't know
about an installation before its first explicit interaction.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

DAY = 86400
IDLE = 3 * DAY
WINDOW = 2 * DAY
RESERVATION = 900
PLAN = "30d"
PREFIX = "daruv_return:"
_MSK = timezone(timedelta(hours=3))


def setup(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS daruv_return_offer (
          user_id INTEGER PRIMARY KEY,
          last_seen INTEGER NOT NULL,
          notify INTEGER NOT NULL DEFAULT 0,
          issued INTEGER NOT NULL DEFAULT 0,
          noticed INTEGER NOT NULL DEFAULT 0,
          reserved INTEGER NOT NULL DEFAULT 0,
          checkout TEXT NOT NULL DEFAULT '',
          approved_price INTEGER NOT NULL DEFAULT 0,
          redeemed INTEGER NOT NULL DEFAULT 0,
          qualified INTEGER NOT NULL DEFAULT 0,
          acted INTEGER NOT NULL DEFAULT 0
        )"""
    )
    # Safe also when bot and Mini App start on the same legacy database.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(daruv_return_offer)")}
    for field in ("qualified", "acted"):
        if field in columns:
            continue
        try:
            conn.execute(f"ALTER TABLE daruv_return_offer ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            if field not in {row[1] for row in conn.execute("PRAGMA table_info(daruv_return_offer)")}:
                raise
    # Keep every accepted quote so a delayed real charge can be credited after
    # a retry. The payment ledger deduplicates Telegram charge IDs separately.
    conn.execute("""CREATE TABLE IF NOT EXISTS daruv_return_approval (
        user_id INTEGER NOT NULL, invoice TEXT NOT NULL, amount INTEGER NOT NULL,
        PRIMARY KEY(user_id,invoice))""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_daruv_return_due ON daruv_return_offer(last_seen) WHERE notify=1 AND issued=0"
    )


def _ts(now):
    return int(time.time() if now is None else now)


def deadline(when):
    return datetime.fromtimestamp(when, _MSK).strftime("%d.%m в %H:%M МСК")


def _read(conn, uid):
    return conn.execute(
        """SELECT r.last_seen,r.notify,r.issued,r.noticed,r.reserved,r.checkout,
                  r.approved_price,r.redeemed,COALESCE(u.plus_until,0),r.qualified FROM daruv_return_offer r
           JOIN users u ON u.user_id=r.user_id WHERE r.user_id=?""",
        (uid,),
    ).fetchone()


def _status(row, base, now):
    if not row or base < 5:
        return None
    _, _, issued, _, _, _, _, redeemed, until, _ = row
    if (
        issued <= 0
        or redeemed
        or not issued <= now < issued + WINDOW
        or until == -1
        or until > now
    ):
        return None
    return {
        "base": base,
        "price": base - base // 5,
        "issued": issued,
        "expires": issued + WINDOW,
    }


def current(conn, uid, base, *, now=None):
    """Read-only pricing. Never create an offer by merely quoting an invoice."""
    return _status(_read(conn, uid), base, _ts(now))


def quote(conn, uid, key, base, *, now=None):
    if key != PLAN:
        return base
    offer = current(conn, uid, base, now=now)
    return offer["price"] if offer else base


def subscribed(conn, uid):
    row = _read(conn, uid)
    return bool(row and row[1] and not row[2])


def reminder_status(conn, uid, base):
    """Offer settings are accessible independently from accepting the reminder."""
    row = _read(conn, uid)
    if base < 5 or not row or row[2] or row[3] or row[8] == -1:
        return None
    return "on" if row[1] else "off"


def opt_in(conn, uid, enabled, *, now=None):
    """The reminder is a single explicit opt-in, never a mailing list."""
    if type(enabled) is not bool:
        raise ValueError("Invalid choice")
    now = _ts(now)
    with conn:
        if enabled:
            conn.execute(
                """INSERT INTO daruv_return_offer(user_id,last_seen,notify)
                   SELECT user_id,?,1 FROM users WHERE user_id=? AND COALESCE(plus_until,0)<>-1
                   ON CONFLICT(user_id) DO UPDATE SET notify=1,last_seen=MAX(last_seen,excluded.last_seen)
                   WHERE issued=0 AND noticed=0""",
                (now, uid),
            )
        else:
            conn.execute(
                "UPDATE daruv_return_offer SET notify=0 WHERE user_id=?", (uid,)
            )
    return subscribed(conn, uid)


def touch(conn, uid, base, *, now=None, create=False, present=True):
    """Record a real user action. Start the window only on a screen that shows the price.

    A tool call or connection can qualify a returning account. It never silently
    burns its two days, even if the user activates a trial in the same update.

    The conditional write is atomic across the Mini App worker and the bot. Avoid
    a write lock during ordinary same-second reads. Never infer inactivity from
    an account's old creation date or from a message received by its owner.
    """
    now = _ts(now)
    row = _read(conn, uid)
    if not row and not create:
        return None
    if row and row[0] >= now and not (present and row[9] and not row[2]):
        return _status(row, base, now)

    # A payment may already own the transaction, in which case we must not
    # commit it before the balance checks and ledger insert.
    with nullcontext() if conn.in_transaction else conn:
        if not row:
            conn.execute(
                """INSERT OR IGNORE INTO daruv_return_offer(user_id,last_seen)
                   SELECT user_id,? FROM users WHERE user_id=? AND COALESCE(plus_until,0)<>-1""",
                (now, uid),
            )
        elif not row[2] and base >= 5 and (row[0] <= now - IDLE or row[9]):
            # Only a qualified user who still has no active or recently expired
            # subscription can get the price. Recheck under the write lock.
            changed = conn.execute(
                """UPDATE daruv_return_offer SET
                       issued=CASE WHEN :present THEN :now ELSE 0 END,
                       qualified=1-:present, notify=CASE WHEN :present THEN 0 ELSE notify END,
                       last_seen=MAX(last_seen,:now)
                   WHERE user_id=:uid AND issued=0 AND (qualified=1 OR last_seen<=:idle)
                   AND EXISTS (SELECT 1 FROM users WHERE user_id=:uid
                       AND COALESCE(plus_until,0) BETWEEN 0 AND :idle)""",
                {"uid": uid, "now": now, "idle": now - IDLE, "present": int(bool(present))},
            ).rowcount
            if changed:
                return current(conn, uid, base, now=now)
        # Acquiring or using Plus after qualifying resets pending eligibility.
        # After expiry there still must be 72 hours with no voluntary action.
        conn.execute(
            """UPDATE daruv_return_offer SET last_seen=MAX(last_seen,?), qualified=
               CASE WHEN qualified=1 AND EXISTS (SELECT 1 FROM users WHERE user_id=?
                    AND (plus_until=-1 OR plus_until>?)) THEN 0 ELSE qualified END
               WHERE user_id=? AND last_seen<?""",
            (now, uid, now - IDLE, uid, now),
        )
        return current(conn, uid, base, now=now)


def visit(conn, uid, base, *, now=None, create=False, present=True):
    """Metrics must not prevent a visitor from opening the main menu."""
    try:
        return touch(conn, uid, base, now=now, create=create, present=present)
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning(
            "Could not note return visit (%s)", type(exc).__name__
        )
        return None


def due(conn, *, now=None, limit=12):
    now = _ts(now)
    return [
        r[0]
        for r in conn.execute(
            """SELECT r.user_id FROM daruv_return_offer r JOIN users u ON u.user_id=r.user_id
           WHERE r.notify=1 AND r.issued=0 AND r.last_seen<=? AND COALESCE(u.plus_until,0) BETWEEN 0 AND ?
           ORDER BY r.last_seen LIMIT ?""",
            (now - IDLE, now - IDLE, max(1, min(24, limit))),
        )
    ]


def claim_notice(conn, uid, base, *, now=None):
    """Claim before sending. A timeout cannot trigger a duplicate marketing DM."""
    now = _ts(now)
    if base < 5:
        return None
    with conn:
        n = conn.execute(
            """UPDATE daruv_return_offer SET issued=?,noticed=?,notify=0,qualified=0
             WHERE user_id=? AND notify=1 AND issued=0 AND last_seen<=? AND EXISTS (
               SELECT 1 FROM users WHERE user_id=? AND COALESCE(plus_until,0) BETWEEN 0 AND ?
             )""",
            (now, now, uid, now - IDLE, uid, now - IDLE),
        ).rowcount
        return current(conn, uid, base, now=now) if n == 1 else None


def notice_rejected(conn, uid, issued):
    """For a definite Telegram rejection only. Never send the same reminder twice.

    Preserve the pending personal price for a future screen. A concurrent visit,
    reservation or successful purchase takes priority over this cleanup.
    """
    with conn:
        return bool(conn.execute(
            """UPDATE daruv_return_offer SET issued=0,qualified=1
               WHERE user_id=? AND noticed=? AND issued=? AND last_seen<? AND reserved=0
                 AND redeemed=0 AND acted=0""",
            (uid, issued, issued, issued),
        ).rowcount)


def used_after_return(conn, uid, *, now=None):
    """One flag for a successful, non-demo command within the offer window."""
    now = _ts(now)
    try:
        # Keep the hot path read-only when no issued offer is being measured.
        if not conn.execute(
            "SELECT 1 FROM daruv_return_offer WHERE user_id=? AND issued>0 AND issued>? AND issued<=? AND acted=0",
            (uid, now - WINDOW, now),
        ).fetchone():
            return False
        with conn:
            return bool(conn.execute(
                """UPDATE daruv_return_offer SET acted=1
                   WHERE user_id=? AND issued>0 AND issued>? AND issued<=? AND acted=0""",
                (uid, now - WINDOW, now),
            ).rowcount)
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning("Could not note offer outcome (%s)", type(exc).__name__)
        return False


def outcomes(conn, *, now=None):
    """Compare completed 48h windows only. No causal inference or original messages."""
    return conn.execute(
        """SELECT count(*), count(CASE WHEN acted=1 THEN 1 END),
                  count(CASE WHEN redeemed>0 THEN 1 END)
           FROM daruv_return_offer WHERE issued>0 AND issued<=?""",
        (_ts(now) - WINDOW,),
    ).fetchone()


def payload(uid, offer):
    return f"{PREFIX}{uid}:{offer['issued']}:{offer['price']}"


def payment_pending(conn, uid, *, now=None):
    """Do not charge twice when a confirmed Stars payment outlives the sale."""
    return conn.execute(
        """SELECT 1 FROM daruv_return_offer WHERE user_id=? AND redeemed=0
           AND reserved>0 AND reserved>?""",
        (uid, _ts(now) - RESERVATION),
    ).fetchone() is not None


def reserve(conn, uid, base, invoice, amount, checkout, *, now=None):
    """Bind the discount to the buyer and Telegram pre-checkout ID before authorizing."""
    if not isinstance(checkout, str) or not 1 <= len(checkout) <= 512:
        return False
    now = _ts(now)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _read(conn, uid)
        offer = _status(row, base, now)
        if (
            not offer
            or type(amount) is not int
            or offer["price"] != amount
            or invoice != payload(uid, offer)
        ):
            return False
        if row[4] and row[5] == checkout:
            return row[6] == amount
        if row[4] and now - row[4] < RESERVATION:
            return False
        conn.execute(
            "UPDATE daruv_return_offer SET reserved=?,checkout=?,approved_price=? WHERE user_id=?",
            (now, checkout, amount, uid),
        )
        conn.execute(
            "INSERT OR IGNORE INTO daruv_return_approval VALUES(?,?,?)",
            (uid, invoice, amount),
        )
        return True


def use_balance(conn, uid, price, *, now=None):
    """Inside the balance writer transaction. Never race an accepted Stars checkout."""
    now = _ts(now)
    return (
        conn.execute(
            """UPDATE daruv_return_offer SET redeemed=?,approved_price=?,notify=0
        WHERE user_id=? AND redeemed=0 AND issued>0 AND issued<=? AND issued>? AND (reserved=0 OR reserved<=?)""",
            (now, price, uid, now, now - WINDOW, now - RESERVATION),
        ).rowcount
        == 1
    )


def receipt(conn, uid, invoice, amount, *, now=None):
    """Inside Telegram receipt transaction. Honour the confirmed amount even after expiry."""
    if not conn.execute(
        "SELECT 1 FROM daruv_return_approval WHERE user_id=? AND invoice=? AND amount=?",
        (uid, invoice, amount),
    ).fetchone():
        raise ValueError("Unrecognized return offer receipt")
    conn.execute(
        "UPDATE daruv_return_offer SET redeemed=?,notify=0 WHERE user_id=? AND redeemed=0",
        (_ts(now), uid),
    )


def summary(conn):
    return conn.execute("""SELECT count(CASE WHEN issued>0 THEN 1 END),
        count(CASE WHEN noticed>0 THEN 1 END), count(CASE WHEN redeemed>0 THEN 1 END)
        FROM daruv_return_offer""").fetchone()
