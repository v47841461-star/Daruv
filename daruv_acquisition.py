"""First private /start cohorts. One row per account, no raw links, messages or click logs."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections import Counter
from contextlib import nullcontext

_DAY = 86400
_LOG = logging.getLogger(__name__)

SOURCES = {
    "direct": "Без метки",
    "chat": "Чат из рекламы",
    "style": "Стили сообщений",
    "auto": "Автоответ",
    "hug": "Объятия",
    "history": "История чатов",
    "split": "Счёт в кафе",
    "play": "Игры и шутки",
    "shared": "Результат из чата",
    "ref": "Приглашение друга",
    "partner": "Партнёрская ссылка",
    "media": "Медиа",
}

# Column names and feedback codes come only from these constants, never a payload.
_EVENTS = (
    "shown",
    "reply",
    "result",
    "second",
    "guide",
    "gate",
    "passed",
    "connected",
    "mini",
    "configured",
    "styled",
    "real",
)
_FEEDBACK = {
    "feedback_setup": (1, "Не понял настройку"),
    "feedback_premium": (2, "Нет нужного раздела"),
    "feedback_privacy": (3, "Не хочу давать доступ"),
    "feedback_value": (4, "Ждал другого"),
    "feedback_later": (5, "Зайду позже"),
}


def _clock(now):
    if now is None:
        return int(time.time())
    if type(now) in (int, float) and 0 <= now < (1 << 63):
        return int(now)
    return None


def _user(uid):
    return type(uid) is int and 0 < uid < 1 << 52


def _write(conn):
    # Do not let an optional analytics write commit or roll back the caller's work.
    return nullcontext() if conn.in_transaction else conn


def _warning(error):
    _LOG.warning("First-visit statistics unavailable (%s)", type(error).__name__)


def setup(conn):
    """Call once after the users table exists. Startup remains safe with an old database."""
    try:
        with _write(conn):
            conn.execute(
                """CREATE TABLE IF NOT EXISTS daruv_acquisition (
                    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    source TEXT NOT NULL,
                    started_at INTEGER NOT NULL,
                    shown INTEGER NOT NULL DEFAULT 0,
                    reply INTEGER NOT NULL DEFAULT 0,
                    result INTEGER NOT NULL DEFAULT 0,
                    second INTEGER NOT NULL DEFAULT 0,
                    guide INTEGER NOT NULL DEFAULT 0,
                    gate INTEGER NOT NULL DEFAULT 0,
                    passed INTEGER NOT NULL DEFAULT 0,
                    connected INTEGER NOT NULL DEFAULT 0,
                    mini INTEGER NOT NULL DEFAULT 0,
                    configured INTEGER NOT NULL DEFAULT 0,
                    styled INTEGER NOT NULL DEFAULT 0,
                    style_day1 INTEGER NOT NULL DEFAULT 0,
                    style_day7 INTEGER NOT NULL DEFAULT 0,
                    real INTEGER NOT NULL DEFAULT 0,
                    day1 INTEGER NOT NULL DEFAULT 0,
                    day7 INTEGER NOT NULL DEFAULT 0,
                    feedback INTEGER NOT NULL DEFAULT 0 CHECK(feedback BETWEEN 0 AND 5)
                )"""
            )
            columns = {r[1] for r in conn.execute("PRAGMA table_info(daruv_acquisition)")}
            for column in ("mini", "configured", "styled", "style_day1", "style_day7"):
                if column not in columns:
                    try:
                        conn.execute(f"ALTER TABLE daruv_acquisition ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
                    except sqlite3.OperationalError:
                        if column not in {r[1] for r in conn.execute("PRAGMA table_info(daruv_acquisition)")}:
                            raise
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_daruv_acquisition_started ON daruv_acquisition(started_at)"
            )
        return True
    except sqlite3.Error as error:
        _warning(error)
        return False


def begin(conn, uid, source, *, now=None):
    """Attribute a first /start after upsert_user. Unknown users and repeats never enter a new cohort."""
    at = _clock(now)
    if not _user(uid) or type(source) is not str or source not in SOURCES or at is None:
        return False
    try:
        with _write(conn):
            result = conn.execute(
                """INSERT INTO daruv_acquisition(user_id, source, started_at)
                SELECT user_id, ?, ? FROM users WHERE user_id = ?
                ON CONFLICT(user_id) DO NOTHING""",
                (source, at, uid),
            )
        return result.rowcount == 1
    except sqlite3.Error as error:
        _warning(error)
        return False


def mark(conn, uid, event, *, now=None):
    """Count unique accounts per action and full day. Commands and applied styles are separate."""
    at = _clock(now)
    if not _user(uid) or type(event) is not str or at is None:
        return False
    if event not in _EVENTS and event not in _FEEDBACK:
        return False
    try:
        # Keep duplicate and out-of-window calls read-only, especially on the command hot path.
        cur = conn.execute(
            """SELECT a.* FROM daruv_acquisition a JOIN users u USING(user_id)
            WHERE a.user_id=?""",
            (uid,),
        )
        row = cur.fetchone()
        if row is None:
            return False
        state = dict(zip((desc[0] for desc in cur.description), row))
        day = (at - state["started_at"]) // _DAY
        value = 1
        if day == 0:
            if event in _FEEDBACK:
                field, value = "feedback", _FEEDBACK[event][0]
            else:
                field = event
        elif day in (1, 7) and event in ("real", "styled") and state[event]:
            field = ("style_day" if event == "styled" else "day") + str(day)
        else:
            return False
        if state[field]:
            return False
        # The predicate is part of UPDATE too. Two workers racing on feedback cannot replace a choice.
        with _write(conn):
            result = conn.execute(
                f"""UPDATE daruv_acquisition SET {field} = ?
                WHERE user_id = ? AND started_at = ? AND {field} = 0
                AND EXISTS (SELECT 1 FROM users WHERE user_id = ?)""",
                (value, uid, state["started_at"], uid),
            )
        return result.rowcount == 1
    except sqlite3.Error as error:
        _warning(error)
        return False


def _counts(conn, source, now):
    # A single snapshot for every counter. The report never fetches individual accounts.
    query = conn.execute(
        """SELECT a.source,
          CASE WHEN a.started_at > :day1 THEN 'live'
               WHEN a.started_at >= :week THEN 'complete' ELSE 'older' END AS period,
          COUNT(*) AS n,
          SUM(a.shown) AS shown, SUM(a.reply) AS reply, SUM(a.result) AS result,
          SUM(a.second) AS second, SUM(a.guide) AS guide, SUM(a.gate) AS gate,
          SUM(a.gate AND a.passed) AS verified,
          SUM(a.connected) AS connected, SUM(a.real) AS real,
          SUM(a.mini) AS mini, SUM(a.configured) AS configured, SUM(a.styled) AS styled,
          SUM(a.shown AND a.reply) AS tapped,
          SUM(a.reply AND a.result) AS answered,
          SUM(a.result AND (a.real OR a.styled)) AS applied,
          SUM(a.feedback=1) AS feedback_setup,
          SUM(a.feedback=2) AS feedback_premium,
          SUM(a.feedback=3) AS feedback_privacy,
          SUM(a.feedback=4) AS feedback_value,
          SUM(a.feedback=5) AS feedback_later,
          SUM(a.real AND a.started_at<=:day2) AS eligible1,
          SUM(a.real AND a.day1 AND a.started_at<=:day2) AS returned1,
          SUM(a.real AND a.started_at<=:day8) AS eligible7,
          SUM(a.real AND a.day7 AND a.started_at<=:day8) AS returned7,
          SUM(a.styled AND a.started_at<=:day2) AS style_eligible1,
          SUM(a.styled AND a.style_day1 AND a.started_at<=:day2) AS style_returned1,
          SUM(a.styled AND a.started_at<=:day8) AS style_eligible7,
          SUM(a.styled AND a.style_day7 AND a.started_at<=:day8) AS style_returned7
        FROM daruv_acquisition a JOIN users u USING(user_id)
        WHERE a.started_at BETWEEN :month AND :now AND (:source IS NULL OR a.source=:source)
        GROUP BY a.source, period""",
        {
            "now": now,
            "day1": now - _DAY,
            "day2": now - 2 * _DAY,
            "day8": now - 8 * _DAY,
            "week": now - 7 * _DAY,
            "month": now - 30 * _DAY,
            "source": source,
        },
    )
    periods = {key: Counter() for key in ("live", "complete", "older")}
    sources = Counter()
    keys = [desc[0] for desc in query.description]
    for row in query:
        record = dict(zip(keys, row))
        group = record.pop("period")
        key = record.pop("source")
        if key not in SOURCES:
            continue
        periods[group].update(record)
        if group != "older":
            sources[key] += record["n"]
    return periods["live"], periods["complete"], periods["older"], sources


def _ratio(count, total):
    if not total:
        return "пока нет данных"
    if 0 < 100 * count < total:
        percent = "менее 1%"
    elif 0 < 100 * (total - count) < total:
        percent = "более 99%"
    else:
        percent = f"{count / total:.0%}"
    return f"{count} из {total} ({percent})"


def _hint(data):
    # Compare overlapping groups, not unrelated totals. A hint is an experiment, never a diagnosis.
    if data["reply"] >= 20 and 4 * data["answered"] <= 3 * data["reply"]:
        return (
            f"Выбрали ответ и получили пример · {_ratio(data['answered'], data['reply'])}. "
            "Проверь кнопки и ошибки Telegram."
        )
    if data["shown"] >= 20 and 2 * data["tapped"] <= data["shown"]:
        return (
            f"Без нажатия остались {_ratio(data['shown'] - data['tapped'], data['shown'])} карточек. "
            "Сравни первую реплику с концом рекламы."
        )
    if data["gate"] >= 20 and 2 * data["verified"] <= data["gate"]:
        return "Проверку прошли не более половины получивших запрос. Проверь ссылки и число шагов."
    if data["result"] >= 20 and 2 * data["applied"] <= data["result"]:
        return (
            f"Среди получивших пример команду или стиль применили {_ratio(data['applied'], data['result'])}. "
            "Проверь, понятно ли, как повторить результат в своём чате."
        )
    return ""


def report(conn, source=None, *, now=None):
    """Telegram HTML. Seven days of first launches with unfinished days clearly separated."""
    if source is not None and (type(source) is not str or source not in SOURCES):
        return "Выбери источник из списка."
    at = _clock(now)
    if at is None:
        return "Проверь время отчёта."
    try:
        live, done, older, sources = _counts(conn, source, at)
    except sqlite3.Error as error:
        _warning(error)
        return "Статистика первого входа временно недоступна."
    week = live + done
    month = week + older
    lines = [
        f"<b>Первый вход · {SOURCES.get(source, 'Все источники')}</b>",
        f"Новых /start за 7 дней · <b>{week['n']}</b>",
        "Telegram сообщает о запуске и отправке, но не о прочтении или закрытии чата.",
    ]
    if source is None and sources:
        lines.append(" · ".join(f"{SOURCES[k]} {n}" for k, n in sources.most_common(3)))
        if len(sources) > 3:
            lines.append("Показаны три самых частых источника.")
    if live["n"]:
        lines += [
            f"\n<b>Первые сутки ещё идут · {live['n']}</b>",
            f"Карточка {live['shown']} · Выбор {live['reply']} · Ответ бота {live['result']}",
            f"Второй пример {live['second']} · Инструкция {live['guide']}",
            f"Mini App {live['mini']} · Настроили стиль или автоответ {live['configured']}",
            f"Запрос подписки {live['gate']} · Из них прошли проверку {live['verified']}",
            f"Подключили чаты {live['connected']} · Применили команду {live['real']}",
            f"Отправили со стилем в своём чате {live['styled']}",
        ]
    lines.append(f"\n<b>Первые сутки завершены · {done['n']}</b>")
    if done["n"]:
        lines.append("Доли от всех в этой группе. Часть шагов можно пропустить.")
        for key, label in (
            ("shown", "Отправлена карточка"),
            ("reply", "Выбрали ответ"),
            ("result", "Бот отправил пример"),
            ("second", "Второй пример"),
            ("guide", "Открыли инструкцию"),
            ("gate", "Запрошена подписка"),
            ("mini", "Открыли Mini App"),
            ("configured", "Настроили стиль или автоответ"),
            ("connected", "Подключили чаты"),
            ("styled", "Отправили со стилем в своём чате"),
            ("real", "Применили команду вне демо"),
        ):
            lines.append(f"{label} · {_ratio(done[key], done['n'])}")
        if done["gate"]:
            lines.append(
                f"Из получивших запрос прошли проверку · {_ratio(done['verified'], done['gate'])}"
            )
        if hint := _hint(done):
            lines.append(f"\n<b>Что проверить</b>\n{hint}")
    elif live["n"]:
        lines.append("Дождись полных 24 часов с первого запуска.")
    else:
        lines.append("За неделю новых запусков нет.")
    if month["real"]:
        lines += [
            "\n<b>Повтор команды · новые за 30 дней</b>",
            "Среди применивших команду в первые сутки. Учитываем только полные интервалы.",
            f"На вторые сутки · {_ratio(month['returned1'], month['eligible1'])}",
            f"На восьмые сутки · {_ratio(month['returned7'], month['eligible7'])}",
        ]
    if month["styled"]:
        lines += [
            "\n<b>Повтор стиля · новые за 30 дней</b>",
            "Среди отправивших со стилем в первые сутки. Только полные интервалы.",
            f"На вторые сутки · {_ratio(month['style_returned1'], month['style_eligible1'])}",
            f"На восьмые сутки · {_ratio(month['style_returned7'], month['style_eligible7'])}",
        ]
    replies = sum(week[k] for k in _FEEDBACK)
    lines.append(f"\n<b>Что мешает · добровольные ответы за 7 дней · {replies}</b>")
    if replies:
        lines.extend(
            f"{label} · {week[key]}"
            for key, (_, label) in _FEEDBACK.items()
            if week[key]
        )
    else:
        lines.append("Пока без ответов. По одним нажатиям причину ухода не узнать.")
    return "\n".join(lines)
