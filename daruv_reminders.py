"""Private reminders. Store UTC seconds, keep the queue and leases in SQLite."""

from __future__ import annotations

import html
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from daruv_commands import _resolve_zone, valid_user_text

try:
    MSK = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:
    # Preserve the default on installations without an IANA database.
    MSK = timezone(timedelta(hours=3))

MAX_ACTIVE = 20
MAX_TEXT = 400
MAX_DELAY = 366 * 86400
LEASE_SECONDS = 120
HELP = (
    "<b>Напомню тебе в личке</b>\n\n"
    "<code>.remind 20m достать пиццу</code>\n"
    "<code>.напомни через 2 часа позвонить</code>\n"
    "<code>.remind завтра 09:30 взять паспорт</code>\n"
    "<code>.remind 18:00@Токио созвон</code>\n\n"
    "Укажи интервал от 1 минуты до 366 дней или время на часах. "
    "По умолчанию время московское. Если время уже прошло, без даты напомню завтра. "
    "Список и отмена — /reminders."
)
CATALOG = [
    (
        "tools", ".remind время текст", ".напомни",
        "Напомню в личке. Укажи интервал, время по Москве или город после @. Можно добавить «завтра» или дату ДД.ММ.ГГГГ.",
        [".remind 20m проверить пиццу", ".напомни 09:30 взять паспорт",
         ".remind 2d полить цветы", ".remind 09:30@Токио созвон", ".напомни завтра 18:00 купить цветы"], 0,
    ),
    (
        "tools", ".reminders", ".напоминания",
        "Показывает твои напоминания по московскому времени в личке с ботом. Там их можно отменить.",
        [".reminders"], 0,
    ),
]
ALIASES = {key: row[1].split()[0] for row in CATALOG for key in (row[1].split()[0], row[2])}


@contextmanager
def _write(conn):
    """Serialize workers without committing or rolling back a caller's transaction."""
    if not conn.in_transaction:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield
        return
    conn.execute("SAVEPOINT daruv_reminder")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO daruv_reminder")
        raise
    finally:
        conn.execute("RELEASE daruv_reminder")


def init(conn):
    """One transactional migration, also safe on pre-lease databases."""
    with _write(conn):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pk_scheduled (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL, text TEXT NOT NULL, run_at INTEGER NOT NULL,
                kind TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS pk_due ON pk_scheduled(run_at, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS pk_private ON pk_scheduled(owner_id, kind, run_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS daruv_delivery (
                job_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,
                retry_at INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0
            )
        """)
        if "lease_until" not in {row[1] for row in conn.execute("PRAGMA table_info(daruv_delivery)")}:
            # Previously retry_at represented both a retry delay and a lease.
            # Keep its deadline so a restart never replays a pending job early.
            conn.execute("ALTER TABLE daruv_delivery ADD COLUMN lease_until INTEGER NOT NULL DEFAULT 0")
        conn.execute("DELETE FROM daruv_delivery WHERE job_id NOT IN (SELECT id FROM pk_scheduled)")


_CLOCK = re.compile(
    r"(?:(сегодня|завтра|послезавтра|[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4})\s+)?"
    r"(?:в\s+)?([01]?[0-9]|2[0-3]):([0-5][0-9])(?:@([^\s@]{1,48}))?\s+(.+)",
    re.IGNORECASE | re.DOTALL,
)
_INTERVAL = re.compile(
    # Consume the full duration atomically. "1 час 30 минут" without text
    # must not turn into a one-hour reminder whose body is "30 минут".
    r"(?>(?:(?:через|in)\s+)?"
    r"(?:([0-9]{1,6})\s*(?:день|дня|дней|д|d)(?=\s|[0-9]|$))?"
    r"(?:\s*(?:и\s+)?([0-9]{1,6})\s*(?:часов|часа|час|ч|h)(?=\s|[0-9]|$))?"
    r"(?:\s*(?:и\s+)?([0-9]{1,6})\s*(?:минуты|минута|минут|мин|м|m)(?=\s|$))?"
    r")\s+(.+)",
    re.IGNORECASE | re.DOTALL,
)
_DAYS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}


def _zone(place):
    if not place or place.casefold() in {"мск", "москва", "moscow"}:
        return MSK, "МСК"
    # Same curated city names and UTC offsets as .meet. No fuzzy matches
    # or arbitrary timezone paths when the selected instant matters.
    return _resolve_zone(place)


def _unambiguous_time(instant, zone):
    local = instant.astimezone(zone)
    minutes = int(local.utcoffset().total_seconds() // 60)
    hours, remainder = divmod(abs(minutes), 60)
    suffix = f":{remainder:02d}" if remainder else ""
    return f"{local:%d.%m.%Y %H:%M}@UTC{'+' if minutes >= 0 else '-'}{hours}{suffix}"


def _occurrences(wall, zone):
    # A clock change can skip a wall time entirely or assign two UTC instants
    # to it. Only accept times that survive a round trip through UTC.
    instants = {wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)}
    return {t for t in instants if t.astimezone(zone).replace(tzinfo=None) == wall}


def _clock_time(match, now):
    raw_day, hour, minute, city, _ = match.groups()
    zone, _ = _zone(city)
    local = datetime.fromtimestamp(now, zone)
    day = local.date()
    if raw_day:
        key = raw_day.casefold()
        if key in _DAYS:
            day += timedelta(days=_DAYS[key])
        else:
            d, m, y = map(int, raw_day.split("."))
            try:
                day = date(y, m, d)
            except ValueError:
                raise ValueError("Такой даты в календаре нет. Укажи день, месяц и год.") from None
        if day < local.date():
            raise ValueError("Эта дата уже прошла. Выбери будущую дату.")
        if (day - local.date()).days > 367:
            raise ValueError("Выбери время в пределах 366 дней.")

    wall = datetime(day.year, day.month, day.day, int(hour), int(minute))
    instants = _occurrences(wall, zone)
    if not raw_day and wall <= local.replace(tzinfo=None) and not any(t.timestamp() > now for t in instants):
        # A time that appears earlier can still be ahead during a rollback.
        wall += timedelta(days=1)
        instants = _occurrences(wall, zone)
    if not instants:
        raise ValueError("Из-за перевода часов такого времени нет. Выбери другой час.")
    if len(instants) != 1:
        first, second = (_unambiguous_time(instant, zone) for instant in sorted(instants))
        raise ValueError(f"Это время повторяется дважды. Выбери первый момент {first} или второй {second}.")
    due = int(instants.pop().timestamp())
    if due <= now:
        raise ValueError("Это время уже прошло. Укажи другое или добавь «завтра».")
    if due - now > MAX_DELAY:
        raise ValueError("Выбери время в пределах 366 дней.")
    return due


def parse(raw, now):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 4096:
        raise ValueError("Укажи время и текст.")
    raw = raw.strip()
    now = int(now)
    if clock := _CLOCK.fullmatch(raw):
        at, message = _clock_time(clock, now), clock[5]
    elif interval := _INTERVAL.fullmatch(raw):
        days, hours, minutes = (int(value or 0) for value in interval.group(1, 2, 3))
        seconds = days * 86400 + hours * 3600 + minutes * 60
        if not 60 <= seconds <= MAX_DELAY:
            raise ValueError("Выбери интервал от 1 минуты до 366 дней.")
        at, message = now + seconds, interval[4]
    else:
        raise ValueError("Укажи время и текст. Подойдут 30m, 2ч, 1d или 19:30.")
    if len(message) > MAX_TEXT:
        raise ValueError(f"Сократи текст до {MAX_TEXT} знаков.")
    if not valid_user_text(message):
        raise ValueError("Добавь читаемый текст напоминания.")
    return at, message


def label(ts, raw=None):
    moscow = datetime.fromtimestamp(ts, MSK).strftime("%d.%m.%Y в %H:%M МСК")
    if raw and (clock := _CLOCK.fullmatch(raw.strip())) and clock[4]:
        zone, city = _zone(clock[4])
        if city != "МСК":
            local = datetime.fromtimestamp(ts, zone).strftime("%d.%m.%Y в %H:%M")
            return f"{local} ({city})\n{moscow}"
    return moscow


def preview(text):
    """Fit five escaped entries and the navigation hints in a 4096-unit message."""
    body = " ".join(text.split())
    escaped = html.escape(body, quote=False)
    if len(escaped.encode("utf-16-le")) <= 1400:
        return escaped
    # Cut the raw text, never an escape sequence or UTF-16 surrogate pair.
    result = []
    remaining = 699
    for ch in body:
        piece = html.escape(ch, quote=False)
        remaining -= len(piece.encode("utf-16-le")) // 2
        if remaining < 0:
            break
        result.append(piece)
    return "".join(result).rstrip() + "…"


def create(conn, uid, raw, now):
    if type(uid) is not int or not 0 < uid < 2**63:
        raise ValueError("Напоминания доступны в личном чате с ботом.")
    at, message = parse(raw, now)
    with _write(conn):
        duplicate = conn.execute(
            "SELECT id,run_at FROM pk_scheduled WHERE kind='remind' AND owner_id=? AND text=? "
            "AND run_at BETWEEN ? AND ? ORDER BY run_at,id LIMIT 1", (uid, message, at - 5, at + 5)
        ).fetchone()
        if duplicate:
            return duplicate[0], duplicate[1], False
        active = conn.execute(
            "SELECT COUNT(*) FROM pk_scheduled WHERE kind='remind' AND owner_id=?", (uid,)
        ).fetchone()[0]
        if active >= MAX_ACTIVE:
            raise ValueError(f"У тебя уже {MAX_ACTIVE} напоминаний. Отмени одно через /reminders.")
        cur = conn.execute(
            "INSERT INTO pk_scheduled(owner_id, chat_id, text, run_at, kind) VALUES(?,?,?,?,'remind')",
            (uid, uid, message, at),
        )
        return cur.lastrowid, at, True


def upcoming(conn, uid):
    return conn.execute(
        "SELECT id,run_at,text FROM pk_scheduled WHERE owner_id=? AND kind='remind' ORDER BY run_at,id LIMIT ?",
        (uid, MAX_ACTIVE),
    ).fetchall()


_CANCELLED = "Отменено"


def cancel_message(conn, uid, job, now=None):
    """Serialize cancel against claim. A send already handed to Telegram cannot be recalled."""
    now = int(time.time()) if now is None else int(now)
    with _write(conn):
        current = conn.execute(
            "SELECT COALESCE(d.lease_until,0) FROM pk_scheduled j "
            "LEFT JOIN daruv_delivery d ON d.job_id=j.id "
            "WHERE j.id=? AND j.owner_id=? AND j.kind='remind'", (job, uid),
        ).fetchone()
        if current is None:
            return "Уже нет в списке"
        if current[0] > now:
            return "Напоминание уже отправляется. Отменить не успели."
        conn.execute("DELETE FROM pk_scheduled WHERE id=?", (job,))
        conn.execute("DELETE FROM daruv_delivery WHERE job_id=?", (job,))
        return _CANCELLED


def cancel(conn, uid, job, now=None):
    return cancel_message(conn, uid, job, now) == _CANCELLED


def claim_due(conn, now):
    """Lease one due row. The attempt counter is the claim's generation number."""
    now = int(now)
    with _write(conn):
        cursor = conn.cursor()
        cursor.row_factory = sqlite3.Row
        row = cursor.execute(
            "SELECT j.*, COALESCE(d.attempts,0) AS attempts FROM pk_scheduled j "
            "LEFT JOIN daruv_delivery d ON d.job_id=j.id "
            "WHERE j.run_at<=? AND COALESCE(d.retry_at,0)<=? AND COALESCE(d.lease_until,0)<=? "
            "ORDER BY j.run_at,j.id LIMIT 1", (now, now, now),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT INTO daruv_delivery(job_id,attempts,retry_at,lease_until) VALUES(?,1,0,?) "
                "ON CONFLICT(job_id) DO UPDATE SET attempts=COALESCE(attempts,0)+1,retry_at=0,"
                "lease_until=excluded.lease_until",
                (row["id"], now + LEASE_SECONDS),
            )
        return row


def finish(conn, row, retry_at=None):
    """Only the current claim can reschedule or remove a job, even after restart."""
    job = row["id"]
    generation = row["attempts"] + 1
    with _write(conn):
        if retry_at is not None:
            changed = conn.execute(
                "UPDATE daruv_delivery SET retry_at=?,lease_until=0 "
                "WHERE job_id=? AND attempts=? AND lease_until>0", (int(retry_at), job, generation),
            ).rowcount
        else:
            changed = conn.execute(
                "DELETE FROM daruv_delivery WHERE job_id=? AND attempts=? AND lease_until>0",
                (job, generation),
            ).rowcount
            if changed:
                conn.execute("DELETE FROM pk_scheduled WHERE id=?", (job,))
        return bool(changed)


def render(text, run_at=None, now=None):
    title = "⏰ <b>Напоминание</b>"
    if run_at is not None and now is not None and now - run_at >= 300:
        title += f"\n<i>Доставлено с задержкой. Планировалось на {label(run_at)}.</i>"
    return title + "\n" + html.escape(text)
