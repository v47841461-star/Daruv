"""
Daruv Bot (@daruv_bot) — минималистичный бот автоматизации личных чатов Telegram.
Поддерживает Telegram Bot API 10.5:
- Автоматическая проверка библиотек при запуске при запуске
- Цветные inline-кнопки: style = "primary" (синяя), "success" (зелёная), "danger" (красная)
- Копирование текста в один клик (CopyTextButton)
- Настраиваемая подписка на канал и чат, сутки Plus за подключившегося друга
- Внутренний баланс с пополнением через Stars и оплатой Plus с баланса или звёздами
- Профиль, двусторонняя тех. поддержка (фото, скриншоты, видео, голосовые, файлы)
- Расширенная админ-панель: фото для всех экранов, редактор цен, «Написать», TikTok-режим
- Экстренные админ-команды (/admin, /stopall, /maintenance, /backup, /giveplus, /addbal и др.)
- Автоматизация чатов / Business API (business_connection, business_message, deleted_business_messages)

Запуск (библиотеки установятся автоматически):
    python bot.py
"""

import asyncio
import base64
import contextvars
import html
import importlib
import importlib.util
import ipaddress
import json
import logging
import os
import random
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __name__ == "__main__" and sys.version_info < (3, 11):
    raise SystemExit("Для новой версии Daruv нужен Python 3.11 или новее. На хостинге выбери Python 3.12.")

# isort: split
import miniappdaruv  # Also installs the module loader in the portable edition.

if not getattr(miniappdaruv, "VERSION", None):
    raise SystemExit(
        "Файлы Daruv из разных версий. Обнови bot.py и miniappdaruv.py вместе из одной сборки."
    )

CHAT_BUILD = "Чат · компактное меню"

if __name__ == "__main__":
    print(f"[Daruv v{miniappdaruv.VERSION}] Загружены bot.py и miniappdaruv.py · {CHAT_BUILD}", flush=True)

# isort: split
import daruv_acquisition as acquisition
import daruv_auto
import daruv_catalog
import daruv_config
import daruv_downloads
import daruv_history as history
import daruv_partners as partners
import daruv_preferences as prefs
import daruv_reminders as reminders
import daruv_retention as retention
import daruv_welcome as welcome
from daruv_access import TRIAL_DAYS, TRIAL_SECONDS, access_key, migrate_access
from daruv_commands import CATALOG as TOOL_CATALOG
from daruv_commands import SHARE_TITLES
from daruv_newcomers import Newcomers, member_status
from daruv_rules import RULES_TEXT
from daruv_storage import (
    StorageError,
    connect_database,
    create_backup,
    is_backup_filename,
    list_backups,
    mark_database_ready,
    prepare_storage,
    resolve_storage_paths,
)

CATALOG = reminders.CATALOG + TOOL_CATALOG


# ============================================================================
# АВТОУСТАНОВКА НЕОБХОДИМЫХ БИБЛИОТЕК
# ============================================================================

def _pip_install(packages: list[str]) -> None:
    """Пакеты устанавливаются в текущее окружение с соблюдением PEP 668."""
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *packages])


def _ensure_optional() -> None:
    """Библиотеки для перевода, медиа и голосовых команд. Сбой установки не критичен."""
    wanted = [
        ("gtts", "gTTS==2.5.4"),
        ("deep_translator", "deep-translator==1.11.4"),
        ("imageio_ffmpeg", "imageio-ffmpeg==0.8.2"),
        ("PIL", "Pillow==13.0.0"),
        ("speech_recognition", "SpeechRecognition==3.19.0"),
        ("yt_dlp", "yt-dlp==2026.12.12"),
    ]
    missing = [pkg for mod, pkg in wanted if importlib.util.find_spec(mod) is None]
    if not missing:
        return
    print(f"[Daruv Bot] Доустановка библиотек для Plus-команд: {', '.join(missing)} ...")
    for pkg in missing:
        try:
            _pip_install([pkg])
        except Exception as exc:
            print(f"[Daruv Bot] Не удалось установить {pkg}: {exc} (соответствующая команда будет недоступна)")
    importlib.invalidate_caches()


def ensure_dependencies() -> None:
    """Check installed metadata before any aiogram imports to avoid mixed versions."""
    from importlib.metadata import PackageNotFoundError, version
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    required = []
    try:
        release = tuple(map(int, version("aiogram").split(".")[:3]))
    except (PackageNotFoundError, ValueError):
        release = ()
    if release < (3, 34, 0) or release >= (4,):
        required.append("aiogram==3.34.0")
    try:
        ZoneInfo("Europe/Moscow")
    except ZoneInfoNotFoundError:
        required.append("tzdata==2026.6")
    if required:
        try:
            _pip_install(required)
            importlib.invalidate_caches()
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemExit(
                "Установка не удалась. Создай окружение python -m venv .venv, "
                "активируй и выполни python -m pip install -r requirements.txt."
            ) from exc
    _ensure_optional()


if __name__ == "__main__" and sys.argv[1:] == ["--check"]:
    raise SystemExit(daruv_config.preflight())

if __name__ == "__main__" and os.getenv("DARUV_AUTO_INSTALL", "1") == "1":
    ensure_dependencies()

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import Default, DefaultBotProperties
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramEntityTooLarge,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (
    EditMessageCaption,
    EditMessageText,
    SendAnimation,
    SendAudio,
    SendDocument,
    SendMessage,
    SendPhoto,
    SendVideo,
    SendVoice,
)
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BufferedInputFile,
    BusinessConnection,
    BusinessMessagesDeleted,
    CallbackQuery,
    ChosenInlineResult,
    CopyTextButton,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultsButton,
    InputMediaPhoto,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReactionTypeEmoji,
    WebAppInfo,
)

import daruv_guest

# ============================================================================
# КОНФИГУРАЦИЯ
# ============================================================================
import daruv_inline

INLINE_ACTIVE = False
GUEST_ACTIVE = False

# Вставляй новый токен через переменную окружения BOT_TOKEN.
# Старый токен из исходного файла сюда намеренно не переносится.
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID: int = daruv_config.admin_id()
DEFAULT_BOT_USERNAME: str = os.getenv("BOT_USERNAME", "daruv_bot").strip().lstrip("@")
if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", DEFAULT_BOT_USERNAME):
    DEFAULT_BOT_USERNAME = "daruv_bot"
STORAGE = resolve_storage_paths(project_dir=Path(__file__).resolve().parent)
DB_PATH: str = str(STORAGE.db_path)
BACKUP_DIR: str = str(STORAGE.backup_dir)
BACKUP_INTERVAL_SECONDS: int = 24 * 60 * 60
BACKUP_RETENTION_COUNT: int = 30
ALLOW_NEW_DATABASE: bool = os.getenv("DARUV_ALLOW_NEW_DATABASE", "0") == "1"

# Нативная глубокая ссылка на раздел настроек Telegram (работает на iOS, iPadOS, Android и ПК)
SETTINGS_URL: str = "tg://settings/business"

# Ссылка на Mini App (HTTPS-домен хостинга, где запущен daruv_miniapp_server.py).
# Задаётся переменной окружения MINIAPP_URL, например: https://your-domain.com
MINIAPP_URL: str = os.getenv("MINIAPP_URL", os.getenv("PUBLIC_BASE_URL", "")).strip()

# Эффект конфетти Telegram при успешной покупке Plus
CELEBRATION_EFFECT_ID: str = "5046509860389126442"
FIRE_EFFECT_ID: str = "5104841245755180586"

# Пресеты красивых демо-цифр для TikTok-студии
TIKTOK_PRESETS: dict[str, dict[str, Any]] = {
    "mid": {
        "label": "12.5K ★",
        "balance": 12500,
        "spent": 4850,
        "refs": 342,
        "ref_earned": 9640,
        "deleted": 14,
        "adm_users": "12 480",
        "adm_conn": "9 340",
        "adm_plus": "3 120",
        "adm_stars": "48 950",
        "adm_del": "84 210",
    },
    "max": {
        "label": "99.5K ★",
        "balance": 99500,
        "spent": 34200,
        "refs": 2840,
        "ref_earned": 87400,
        "deleted": 47,
        "adm_users": "86 910",
        "adm_conn": "64 120",
        "adm_plus": "19 850",
        "adm_stars": "412 600",
        "adm_del": "531 900",
    },
    "low": {
        "label": "1.2K ★",
        "balance": 1250,
        "spent": 420,
        "refs": 28,
        "ref_earned": 890,
        "deleted": 6,
        "adm_users": "1 420",
        "adm_conn": "980",
        "adm_plus": "310",
        "adm_stars": "5 640",
        "adm_del": "9 150",
    },
}

# Базовые тарифы Daruv Shop (цены можно менять прямо в админке!)
SHOP_PLANS: dict[str, dict[str, Any]] = {
    "unlimited": {
        "title": "Безлимит · Навсегда",
        "short": "Безлимит",
        "stars": 200,
        "days": -1,  # -1 означает вечную подписку
        "style": "success",
    },
    "30d": {
        "title": "Plus на 30 дней",
        "short": "30 дней",
        "stars": 50,
        "days": 30,
        "style": "primary",
    },
    "7d": {
        "title": "Plus на 7 дней",
        "short": "7 дней",
        "stars": 20,
        "days": 7,
        "style": None,
    },
}

# Экраны, для которых можно установить своё фото в админке
PHOTO_SLOTS: dict[str, str] = {
    "connect": "Подключение бота",
    "sub": "Подписка (Канал / Чат)",
    "menu": "Главное меню",
    "shop": "Daruv Shop",
    "cmds": "Команды (общие)",
    "cmds_plus": "Команды Plus",
    "mute": "Карточка мута",
    "deleted": "Удалёнки",
    "profile": "Профиль",
    "support": "Тех. поддержка",
}

# Пресеты пополнения баланса (Telegram Stars)
TOPUP_PRESETS: list[int] = [15, 25, 50, 100, 200, 500]
MAX_TOPUP_STARS = 10_000
MAX_PLAN_STARS = 100_000
SQLITE_MAX_INT = 2**63 - 1

# Лимиты и кэш в памяти
USERS_PER_PAGE: int = 6
PEERS_PER_PAGE: int = 6
MAX_BROADCAST_RECIPIENTS: int = 7000
BROADCAST_DELAY_SECONDS: float = 0.08
DELETED_PER_PAGE: int = 5

# Глобальное состояние в памяти (активные эффекты и ID удалённых самим ботом сообщений)
ACTIVE_FX_TASKS: dict[tuple[int, int], asyncio.Task] = {}
AFK_REPLY_COOLDOWN: dict[tuple[int, int], float] = {}  # (owner_id, chat_id) -> last reply ts
SELF_DELETED_IDS: dict[tuple[str, int], float] = {}  # (bc_id, msg_id) -> timestamp
ANTIMUTE_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}  # (bc_id, chat_id, msg_id)
ANTIMUTE_HANDLED_IDS: dict[tuple[str, int, int], float] = {}
ANTIMUTE_SESSIONS: dict[tuple[int, int], int] = {}  # выключение отменяет ожидающее восстановление

# --- Удаление сообщений по муту и однократное восстановление -----------------
# Мут удаляет входящие сообщения в собственном подключённом чате в пределах прав Bot API.
# Известный встречный мут учитываем при восстановлении сообщений.
MUTE_DELETE_ATTEMPTS: int = 3        # только временные ошибки; без фоновой добивалки
MUTE_RETRY_WAIT_LIMIT: float = 30.0  # длинный flood wait завершаем, а не обрезаем
MUTE_DELETE_RECENT_TTL: float = 120.0
MUTE_DELETE_TASKS: dict[tuple[int, int, str, int, str], asyncio.Task] = {}
MUTE_DELETE_RECENT: dict[tuple[int, int, str, int, str], tuple[float, bool]] = {}
MUTE_COMMANDS: dict[tuple[int, int], object] = {}
ANTIMUTE_WINDOW_SEC: float = 15.0    # окно для одной попытки восстановления оригинала
ANTIMUTE_HANDLED_TTL: float = 120.0
SUB_WARN_COOLDOWN: dict[str, float] = {}  # Антиспам уведомлений админу об ошибке прав в канале
BOT_USERNAME: str = DEFAULT_BOT_USERNAME

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("daruv_bot")


# ============================================================================
# FSM СОСТОЯНИЯ
# ============================================================================

class AdminStates(StatesGroup):
    waiting_slot_photo = State()
    waiting_broadcast = State()
    waiting_price_value = State()
    waiting_direct_target = State()
    waiting_direct_message = State()
    waiting_sub_resource = State()


class SupportStates(StatesGroup):
    waiting_user_message = State()
    waiting_payment_issue = State()
    waiting_admin_reply = State()


class DraftStates(StatesGroup):
    text = State()


class PreferenceStates(StatesGroup):
    reply = State()


class TopUpStates(StatesGroup):
    waiting_custom_amount = State()


# ============================================================================
# БАЗА ДАННЫХ (SQLite с автоматической миграцией новых столбцов)
# ============================================================================

def _payment_number(raw: str, maximum: int) -> int | None:
    """Avoid Unicode pseudo-digits and oversized integers from text or callbacks."""
    if not isinstance(raw, str) or not 1 <= len(raw) <= len(str(maximum)):
        return None
    if not raw.isascii() or not raw.isdecimal():
        return None
    amount = int(raw)
    return amount if 1 <= amount <= maximum else None


def _plan_price(conn: sqlite3.Connection, plan_key: str) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (f"price_{plan_key}",)).fetchone()
    price = _payment_number(row[0], MAX_PLAN_STARS) if row else None
    return price or SHOP_PLANS[plan_key]["stars"]


class Database:
    """Надёжное локальное хранилище пользователей, балансов, рефералов, мутов и удалёнок."""

    def __init__(self) -> None:
        self.conn = connect_database(STORAGE, allow_create=ALLOW_NEW_DATABASE, check_same_thread=False)
        self._init_tables()
        self._migrate_tables()
        mark_database_ready(STORAGE)

    def _init_tables(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                full_name TEXT DEFAULT '',
                business_connection_id TEXT DEFAULT NULL,
                is_connected INTEGER DEFAULT 0,
                plus_until INTEGER DEFAULT 0,   -- 0 = нет, -1 = безлимит, >0 = unix timestamp
                stars_spent INTEGER DEFAULT 0,
                balance INTEGER DEFAULT 0,
                referrer_id INTEGER DEFAULT NULL,
                ref_verified INTEGER DEFAULT 0, -- 1 = подписался на оба ресурса (канал + чат)
                ref_earned INTEGER DEFAULT 0,
                last_menu_msg_id INTEGER DEFAULT NULL,
                created_at INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS star_payments (
                telegram_charge_id TEXT PRIMARY KEY NOT NULL,
                provider_charge_id TEXT NOT NULL DEFAULT '',
                user_id INTEGER NOT NULL,
                invoice_payload TEXT NOT NULL,
                currency TEXT NOT NULL,
                amount INTEGER NOT NULL CHECK (amount > 0),
                referral_user_id INTEGER DEFAULT NULL,
                referral_amount INTEGER NOT NULL DEFAULT 0,
                processed_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS balance_purchases (
                request_id TEXT PRIMARY KEY NOT NULL,
                user_id INTEGER NOT NULL,
                plan_key TEXT NOT NULL,
                amount INTEGER NOT NULL CHECK (amount > 0),
                processed_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_stars_history
                ON star_payments(user_id, processed_at DESC);
            CREATE INDEX IF NOT EXISTS idx_balance_history
                ON balance_purchases(user_id, processed_at DESC);

            CREATE TABLE IF NOT EXISTS mutes (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                until_ts INTEGER NOT NULL,      -- 0 = бессрочно, >0 = unix timestamp
                notice_msg_id INTEGER DEFAULT NULL,
                hard INTEGER DEFAULT 0,         -- все муты жёсткие (поле для совместимости)
                revision TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS antimute (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                enabled INTEGER DEFAULT 1,
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS editlog_chats (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                enabled INTEGER DEFAULT 1,
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS secret_chats (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                delay_sec INTEGER NOT NULL,
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS auto_reacts (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                emoji TEXT NOT NULL,
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS afk_status (
                owner_id INTEGER PRIMARY KEY,
                reason TEXT DEFAULT '',
                since_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cached_messages (
                business_connection_id TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                owner_id INTEGER NOT NULL,
                sender_id INTEGER NOT NULL,
                sender_username TEXT DEFAULT '',
                sender_name TEXT DEFAULT '',
                content_type TEXT DEFAULT 'text',
                text_content TEXT DEFAULT '',
                file_id TEXT DEFAULT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY (business_connection_id, chat_id, message_id)
            );

            CREATE TABLE IF NOT EXISTS deleted_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                peer_username TEXT DEFAULT '',
                peer_name TEXT DEFAULT '',
                content_type TEXT DEFAULT 'text',
                text_content TEXT DEFAULT '',
                file_id TEXT DEFAULT NULL,
                deleted_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_log (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                is_out INTEGER DEFAULT 0,
                content_type TEXT DEFAULT 'text',
                text_content TEXT DEFAULT '',
                file_id TEXT DEFAULT NULL,
                ts INTEGER NOT NULL,
                deleted INTEGER DEFAULT 0,
                edited INTEGER DEFAULT 0,
                PRIMARY KEY (owner_id, chat_id, message_id)
            );

            CREATE INDEX IF NOT EXISTS idx_chat_log_chat
                ON chat_log (owner_id, chat_id, ts DESC);

            CREATE TABLE IF NOT EXISTS chat_peers (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                username TEXT DEFAULT '',
                name TEXT DEFAULT '',
                last_ts INTEGER DEFAULT 0,
                PRIMARY KEY (owner_id, chat_id)
            );

            CREATE INDEX IF NOT EXISTS idx_deleted_owner_chat
                ON deleted_messages (owner_id, chat_id, deleted_at DESC);
            """
        )
        self.conn.commit()

    def _migrate_tables(self) -> None:
        """Безопасно добавляет новые столбцы в существующую БД без потери данных."""
        existing = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(users)").fetchall()
        }
        migrations = [
            ("balance", "ALTER TABLE users ADD COLUMN balance INTEGER DEFAULT 0"),
            ("referrer_id", "ALTER TABLE users ADD COLUMN referrer_id INTEGER DEFAULT NULL"),
            ("ref_verified", "ALTER TABLE users ADD COLUMN ref_verified INTEGER DEFAULT 0"),
            ("ref_earned", "ALTER TABLE users ADD COLUMN ref_earned INTEGER DEFAULT 0"),
            ("trial_used", "ALTER TABLE users ADD COLUMN trial_used INTEGER DEFAULT 0"),
            ("trial_until", "ALTER TABLE users ADD COLUMN trial_until INTEGER DEFAULT 0"),
        ]
        for col, sql in migrations:
            if col not in existing:
                self.conn.execute(sql)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_verified_referrals ON users(referrer_id, ref_verified)")
        mute_cols = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(mutes)").fetchall()
        }
        if mute_cols and "hard" not in mute_cols:
            self.conn.execute("ALTER TABLE mutes ADD COLUMN hard INTEGER DEFAULT 0")
        if mute_cols and "revision" not in mute_cols:
            self.conn.execute("ALTER TABLE mutes ADD COLUMN revision TEXT NOT NULL DEFAULT ''")
        self.conn.commit()

    # ---------- Настройки (фото, цены, подписки, режимы) ----------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if row and row["value"] is not None and row["value"] != "":
            return row["value"]
        return default

    def set_setting(self, key: str, value: str | None) -> None:
        if value is None or value == "":
            self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            self.conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
        self.conn.commit()

    def get_bool_setting(self, key: str, default: bool = False) -> bool:
        val = self.get_setting(key)
        if val is None:
            return default
        return val == "1"

    def toggle_bool_setting(self, key: str) -> bool:
        new_val = not self.get_bool_setting(key, False)
        self.set_setting(key, "1" if new_val else "0")
        return new_val

    def get_screen_photo(self, slot: str) -> str | None:
        """Возвращает file_id фото для экрана с поддержкой старых ключей."""
        photo = self.get_setting(f"photo_{slot}")
        if photo:
            return photo
        if slot == "connect":
            return self.get_setting("connect_photo_id")
        if slot == "menu":
            return self.get_setting("menu_photo_id")
        return None

    def set_screen_photo(self, slot: str, file_id: str | None) -> None:
        self.set_setting(f"photo_{slot}", file_id)
        if slot == "connect":
            self.set_setting("connect_photo_id", file_id)
        elif slot == "menu":
            self.set_setting("menu_photo_id", file_id)

    def get_plan_price(self, plan_key: str) -> int:
        return _plan_price(self.conn, plan_key)

    def set_plan_price(self, plan_key: str, stars: int) -> None:
        if plan_key not in SHOP_PLANS or type(stars) is not int or not 1 <= stars <= MAX_PLAN_STARS:
            raise ValueError("Invalid plan or price")
        self.set_setting(f"price_{plan_key}", str(stars))

    # ---------- Пользователи, баланс и рефералы ----------

    def upsert_user(
        self,
        user_id: int,
        username: str | None = None,
        full_name: str | None = None,
    ) -> sqlite3.Row:
        now = int(time.time())
        uname = (username or "").strip()
        fname = (full_name or "").strip()
        self.conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = CASE WHEN excluded.username != '' THEN excluded.username ELSE users.username END,
                full_name = CASE WHEN excluded.full_name != '' THEN excluded.full_name ELSE users.full_name END
            """,
            (user_id, uname, fname, now),
        )
        self.conn.commit()
        return self.get_user(user_id)

    def get_user(self, user_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()

    def find_user_by_query(self, query: str) -> sqlite3.Row | None:
        q = query.strip()
        if q.lstrip("-").isdigit():
            return self.get_user(int(q))
        uname = q.lstrip("@").lower()
        return self.conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = ?", (uname,)
        ).fetchone()

    def get_user_by_connection(self, bc_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM users WHERE business_connection_id = ? AND is_connected = 1",
            (bc_id,),
        ).fetchone()

    def set_connection(self, user_id: int, bc_id: str | None, enabled: bool) -> bool:
        """Ignore repeated events and disconnects arriving after a replacement connection."""
        with self.conn:
            if enabled:
                if not bc_id:
                    return False
                changed = self.conn.execute(
                    "UPDATE users SET business_connection_id=?, is_connected=1 WHERE user_id=? "
                    "AND (is_connected IS NOT 1 OR business_connection_id IS NOT ?)",
                    (bc_id, user_id, bc_id),
                ).rowcount
            else:
                changed = self.conn.execute(
                    "UPDATE users SET business_connection_id=NULL, is_connected=0 WHERE user_id=? "
                    "AND is_connected=1 AND (? IS NULL OR business_connection_id=?)",
                    (user_id, bc_id, bc_id),
                ).rowcount
            if changed:
                self.conn.execute("DELETE FROM daruv_auto_pending WHERE owner_id=?", (user_id,))
                # An old outbound message is only authorised on its original connection.
                self.conn.execute(
                    "DELETE FROM daruv_delivery WHERE job_id IN "
                    "(SELECT id FROM pk_scheduled WHERE owner_id=? AND kind='later')", (user_id,)
                )
                self.conn.execute("DELETE FROM pk_scheduled WHERE owner_id=? AND kind='later'", (user_id,))
            return bool(changed)

    def set_last_menu_msg(self, user_id: int, msg_id: int | None) -> None:
        self.conn.execute(
            "UPDATE users SET last_menu_msg_id = ? WHERE user_id = ?",
            (msg_id, user_id),
        )
        self.conn.commit()

    def set_referrer_if_new(self, user_id: int, referrer_id: int) -> bool:
        if type(referrer_id) is not int or not 0 < referrer_id <= SQLITE_MAX_INT or user_id == referrer_id:
            return False
        with self.conn:
            return self.conn.execute(
                "UPDATE users SET referrer_id=? WHERE user_id=? AND referrer_id IS NULL "
                "AND is_connected=0 AND ref_verified=0 AND EXISTS (SELECT 1 FROM users WHERE user_id=?)",
                (referrer_id, user_id, referrer_id),
            ).rowcount == 1

    def verify_referral_if_pending(self, user_id: int) -> int | None:
        with self.conn:
            changed = self.conn.execute(
                "UPDATE users SET ref_verified=1 WHERE user_id=? AND ref_verified=0 "
                "AND is_connected=1 AND COALESCE(business_connection_id,'')<>'' AND referrer_id IS NOT NULL "
                "AND referrer_id<>user_id AND EXISTS (SELECT 1 FROM users r WHERE r.user_id=users.referrer_id)",
                (user_id,),
            ).rowcount
            if not changed:
                return None
            referrer = self.get_user(user_id)["referrer_id"]
            self.conn.execute(
                "UPDATE users SET plus_until=CASE WHEN plus_until=-1 THEN -1 "
                "ELSE MAX(COALESCE(plus_until,0),?)+86400 END WHERE user_id=?",
                (int(time.time()), referrer),
            )
            # A referral gift already gets its own acknowledgement. Suppress
            # the overlapping "expires soon" message on this exact expiry.
            self.conn.execute(
                "INSERT OR IGNORE INTO billing_notices(user_id,kind,ts) "
                "SELECT user_id,'soon:'||plus_until,? FROM users WHERE user_id=? AND plus_until BETWEEN ? AND ?",
                (int(time.time()), referrer, int(time.time()), int(time.time()) + 86400),
            )
            return referrer

    def count_verified_referrals(self, referrer_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE referrer_id = ? AND ref_verified = 1",
            (referrer_id,),
        ).fetchone()
        return int(row["c"]) if row else 0

    def add_balance(self, user_id: int, amount: int, as_referral: bool = False) -> None:
        if type(amount) is not int or abs(amount) > SQLITE_MAX_INT:
            raise ValueError("Invalid balance adjustment")
        credit = max(0, amount)
        referral = credit if as_referral else 0
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO users(user_id, created_at) VALUES (?,?)", (user_id, int(time.time())),
            )
            updated = self.conn.execute(
                "UPDATE users SET balance=MAX(0, balance+?), ref_earned=ref_earned+? "
                "WHERE user_id=? AND balance<=? AND ref_earned<=?",
                (amount, referral, user_id, SQLITE_MAX_INT - credit, SQLITE_MAX_INT - referral),
            ).rowcount
            if not updated:
                raise ValueError("Balance limit exceeded")

    def spend_balance(self, user_id: int, amount: int) -> bool:
        if type(amount) is not int or not 0 < amount <= SQLITE_MAX_INT:
            return False
        with self.conn:
            return self.conn.execute(
                "UPDATE users SET balance=balance-?, stars_spent=stars_spent+? "
                "WHERE user_id=? AND balance>=? AND stars_spent<=?",
                (amount, amount, user_id, amount, SQLITE_MAX_INT - amount),
            ).rowcount == 1

    def recent_payments(self, user_id: int) -> list[sqlite3.Row]:
        """Only this account's receipts, without charge IDs or provider data."""
        return self.conn.execute(
            "SELECT processed_at, amount, payload, method FROM ("
            "SELECT processed_at, amount, invoice_payload AS payload, 'stars' AS method, rowid AS seq "
            "FROM star_payments WHERE user_id=? "
            "UNION ALL SELECT processed_at, amount, 'daruv_plus:'||plan_key, 'balance', rowid "
            "FROM balance_purchases WHERE user_id=?) ORDER BY processed_at DESC, seq DESC LIMIT 5",
            (user_id, user_id),
        ).fetchall()

    def apply_stars_payment(
        self, *, charge_id: str, user_id: int, payload: str, currency: str,
        amount: int, provider_charge_id: str = "", username: str = "", full_name: str = "",
    ) -> dict[str, Any]:
        """Apply one trusted Telegram receipt atomically, once per charge ID.

        All money and entitlement changes share the receipt transaction.
        Do not use the other mutating Database helpers here: they commit early.
        The completed Plus receipt keeps its approved price even if the shop's
        current price changed after pre-checkout.
        """
        if not isinstance(charge_id, str) or not charge_id.strip() or len(charge_id) > 1024:
            raise ValueError("Missing or invalid Telegram payment identifier")
        if type(user_id) is not int or not 0 < user_id <= SQLITE_MAX_INT:
            raise ValueError("Invalid payment user")
        # A receipt is evidence of an already completed charge. New checkout
        # limits apply before authorization, never retroactively to old invoices.
        if currency != "XTR" or type(amount) is not int or not 0 < amount <= SQLITE_MAX_INT:
            raise ValueError("Invalid Stars currency or amount")
        if not isinstance(payload, str) or not 0 < len(payload.encode("utf-8")) <= 128:
            raise ValueError("Invalid invoice payload")
        if not isinstance(provider_charge_id, str) or len(provider_charge_id) > 2048:
            raise ValueError("Invalid provider payment identifier")

        conn = connect_database(STORAGE)
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                previous = conn.execute(
                    "SELECT * FROM star_payments WHERE telegram_charge_id=?", (charge_id,),
                ).fetchone()
                if previous is not None:
                    identity = (user_id, payload, currency, amount)
                    stored = (previous["user_id"], previous["invoice_payload"], previous["currency"], previous["amount"])
                    if identity != stored or (previous["provider_charge_id"] and provider_charge_id
                                              and previous["provider_charge_id"] != provider_charge_id):
                        raise ValueError("Payment identifier conflicts with an existing receipt")
                    return {"applied": False, "duplicate": True}

                plan_key = None
                if payload.startswith("daruv_topup:"):
                    number = payload.split(":", 1)[1]
                    if not number.isascii() or not number.isdecimal() or int(number) != amount:
                        raise ValueError("Top-up amount does not match invoice payload")
                    kind = "topup"
                elif payload.startswith(retention.PREFIX):
                    retention.receipt(conn, user_id, payload, amount)
                    plan_key, kind = retention.PLAN, "plus"
                elif payload.startswith("daruv_plus:"):
                    plan_key = payload.split(":", 1)[1]
                    plan = SHOP_PLANS.get(plan_key)
                    if plan is None or (plan["days"] != -1 and plan["days"] <= 0):
                        raise ValueError("Unknown paid plan")
                    kind = "plus"
                else:
                    raise ValueError("Unknown invoice payload")

                now = int(time.time())
                conn.execute(
                    "INSERT INTO users (user_id, username, full_name, created_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id) DO NOTHING",
                    (user_id, (username or "").strip(), (full_name or "").strip(), now),
                )
                payer = conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
                needs_review = False
                if kind == "topup":
                    if payer["balance"] > SQLITE_MAX_INT - amount:
                        raise ValueError("Balance limit exceeded")
                    conn.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
                else:
                    if payer["stars_spent"] > SQLITE_MAX_INT - amount:
                        raise ValueError("Spent limit exceeded")
                    current = int(payer["plus_until"])
                    # A lifetime grant can arrive between pre-checkout and receipt.
                    # Record the payment, keep the entitlement, and flag it for support.
                    needs_review = current == -1 or user_id == ADMIN_ID
                    days = SHOP_PLANS[plan_key]["days"]
                    until = -1 if days == -1 or current == -1 else max(current, now) + days * 86400
                    conn.execute(
                        "UPDATE users SET plus_until=?, stars_spent=stars_spent+? WHERE user_id=?",
                        (until, amount, user_id),
                    )

                conn.execute(
                    "INSERT INTO star_payments (telegram_charge_id, provider_charge_id, user_id, invoice_payload, "
                    "currency, amount, processed_at) VALUES (?,?,?,?,?,?,?)",
                    (charge_id, provider_charge_id, user_id, payload, currency, amount, now),
                )
            return {"applied": True, "duplicate": False, "kind": kind, "plan_key": plan_key,
                    "needs_review": needs_review, "referrer_id": None,
                    "referral_amount": 0, "referrer_balance": None}
        finally:
            conn.close()

    def purchase_plus_with_balance(
        self, user_id: int, plan_key: str, request_id: str, *, expected_price: int | None = None,
    ) -> dict[str, Any]:
        """Debit the balance and extend Plus together; a repeated callback is harmless."""
        if type(user_id) is not int or not 0 < user_id <= SQLITE_MAX_INT or plan_key not in SHOP_PLANS:
            raise ValueError("Invalid balance purchase")
        if expected_price is not None and (type(expected_price) is not int or not 1 <= expected_price <= MAX_PLAN_STARS):
            raise ValueError("Invalid checkout price")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 1024:
            raise ValueError("Invalid purchase request identifier")
        conn = connect_database(STORAGE)
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                previous = conn.execute("SELECT * FROM balance_purchases WHERE request_id=?", (request_id,)).fetchone()
                if previous is not None:
                    if previous["user_id"] != user_id or previous["plan_key"] != plan_key:
                        raise ValueError("Purchase identifier conflicts with an existing purchase")
                    return {"applied": False, "duplicate": True, "price": previous["amount"]}
                plan = SHOP_PLANS[plan_key]
                base = _plan_price(conn, plan_key)
                if retention.payment_pending(conn, user_id):
                    return {"applied": False, "duplicate": False, "price": base, "reason": "pending"}
                if plan_key == retention.PLAN and user_id != ADMIN_ID:
                    retention.touch(conn, user_id, base)
                price = retention.quote(conn, user_id, plan_key, base)
                if expected_price is not None and price != expected_price:
                    return {"applied": False, "duplicate": False, "price": price, "reason": "price"}
                payer = conn.execute("SELECT balance,plus_until,stars_spent FROM users WHERE user_id=?", (user_id,)).fetchone()
                if user_id == ADMIN_ID or (payer and payer["plus_until"] == -1):
                    return {"applied": False, "duplicate": False, "price": price, "reason": "forever"}
                if payer is None or payer["balance"] < price:
                    return {"applied": False, "duplicate": False, "price": price, "reason": "funds"}
                if payer["stars_spent"] > SQLITE_MAX_INT - price:
                    raise ValueError("Spent limit exceeded")
                now = int(time.time())
                if price != base and not retention.use_balance(conn, user_id, price, now=now):
                    return {"applied": False, "duplicate": False, "price": price, "reason": "pending"}
                current = int(payer["plus_until"])
                until = -1 if plan["days"] == -1 else max(current, now) + plan["days"] * 86400
                conn.execute(
                    "UPDATE users SET balance=balance-?, stars_spent=stars_spent+?, plus_until=? WHERE user_id=?",
                    (price, price, until, user_id),
                )
                conn.execute("INSERT INTO balance_purchases (request_id,user_id,plan_key,amount,processed_at) VALUES (?,?,?,?,?)",
                             (request_id, user_id, plan_key, price, now))
            return {"applied": True, "duplicate": False, "price": price}
        finally:
            conn.close()

    def has_plus(self, user_id: int) -> bool:
        if user_id == ADMIN_ID:
            return True
        user = self.get_user(user_id)
        if not user:
            return False
        plus_until = user["plus_until"]
        if plus_until == -1:
            return True
        return plus_until > int(time.time())

    def grant_plus(self, user_id: int, days: int, stars_paid: int = 0) -> None:
        """Выдаёт или продлевает Plus. days = -1 -> Безлимит, days = 0 -> Снять."""
        if type(days) is not int or days < -1:
            raise ValueError("Invalid Plus duration")
        self._update_plus(user_id, days if days <= 0 else days * 86400, stars_paid)

    def grant_plus_seconds(self, user_id: int, seconds: int) -> None:
        """Продлевает Plus на указанное число секунд (безлимит не трогаем)."""
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Invalid Plus duration")
        self._update_plus(user_id, seconds, 0)

    def _update_plus(self, user_id: int, duration: int, stars_paid: int) -> None:
        """Serialize grants with purchases and preserve any remaining active time."""
        if type(stars_paid) is not int or not 0 <= stars_paid <= SQLITE_MAX_INT:
            raise ValueError("Invalid Stars amount")
        now = int(time.time())
        with self.conn:
            # Take the write lock before reading. A concurrent purchase may
            # have extended the account since the administrator opened it.
            self.conn.execute(
                "INSERT OR IGNORE INTO users(user_id, created_at) VALUES (?,?)", (user_id, now),
            )
            user = self.get_user(user_id)
            until = duration
            if duration > 0:
                current = user["plus_until"]
                until = -1 if current == -1 else max(current, now) + duration
            # Keep expiry dates representable through year 9999 in local time.
            if until >= 253402214400 or user["stars_spent"] > SQLITE_MAX_INT - stars_paid:
                raise ValueError("Plus date or amount out of range")
            self.conn.execute(
                "UPDATE users SET plus_until=?, stars_spent=stars_spent+? WHERE user_id=?",
                (until, stars_paid, user_id),
            )

    def try_use_trial(self, user_id: int) -> bool:
        """A gift earned before connecting must not displace a first trial."""
        if user_id == ADMIN_ID:
            return False
        now = int(time.time())
        with self.conn:
            return self.conn.execute(
                "UPDATE users SET trial_used=1, trial_until=? + ?, plus_until=MAX(plus_until,?) + ? "
                "WHERE user_id=? AND trial_used=0 AND is_connected=1 AND COALESCE(business_connection_id,'')<>'' "
                "AND stars_spent=0 AND plus_until>=0 AND plus_until<? AND (plus_until<=? "
                "OR EXISTS (SELECT 1 FROM daruv_activity a WHERE a.user_id=users.user_id AND a.stage='discovery_day_v1') "
                "OR EXISTS (SELECT 1 FROM users r WHERE r.referrer_id=users.user_id AND r.ref_verified=1))",
                (now, TRIAL_SECONDS, now, TRIAL_SECONDS, user_id, 253402214400 - TRIAL_SECONDS, now),
            ).rowcount == 1

    def get_all_users_paginated(self, page: int, per_page: int) -> tuple[list[sqlite3.Row], int]:
        total = self.conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        offset = max(page, 0) * per_page
        rows = self.conn.execute(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (per_page, offset),
        ).fetchall()
        return rows, total

    def get_all_user_ids(self) -> list[int]:
        rows = self.conn.execute("SELECT user_id FROM users").fetchall()
        return [r["user_id"] for r in rows]

    def get_stats(self) -> dict[str, int]:
        now = int(time.time())
        total_users = self.conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        connected = self.conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE is_connected = 1"
        ).fetchone()["c"]
        plus_active = self.conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE plus_until = -1 OR plus_until > ?",
            (now,),
        ).fetchone()["c"]
        stars_total = self.conn.execute(
            "SELECT COALESCE(SUM(stars_spent), 0) AS s FROM users"
        ).fetchone()["s"]
        deleted_total = self.conn.execute(
            "SELECT COUNT(*) AS c FROM deleted_messages"
        ).fetchone()["c"]
        return {
            "total_users": total_users,
            "connected": connected,
            "plus_active": plus_active,
            "stars_total": stars_total,
            "deleted_total": deleted_total,
        }

    # ---------- Муты ----------

    def set_mute(
        self,
        owner_id: int,
        chat_id: int,
        until_ts: int,
        notice_msg_id: int | None = None,
        hard: int = 0,
    ) -> str:
        revision = secrets.token_hex(8)
        self.conn.execute(
            """
            INSERT INTO mutes (owner_id, chat_id, until_ts, notice_msg_id, hard, revision)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(owner_id, chat_id) DO UPDATE SET
                until_ts = excluded.until_ts,
                notice_msg_id = excluded.notice_msg_id,
                hard = excluded.hard,
                revision = excluded.revision
            """,
            (owner_id, chat_id, until_ts, notice_msg_id, 1 if hard else 0, revision),
        )
        self.conn.commit()
        return revision

    def update_mute_notice(self, owner_id: int, chat_id: int, revision: str, message_id: int) -> bool:
        """Attach the card only to the same still-active mute; never recreate a removed row."""
        cur = self.conn.execute(
            "UPDATE mutes SET notice_msg_id=? WHERE owner_id=? AND chat_id=? AND revision=? "
            "AND (until_ts=0 OR until_ts>?)",
            (message_id, owner_id, chat_id, revision, int(time.time())),
        )
        self.conn.commit()
        return cur.rowcount == 1

    def get_mute(self, owner_id: int, chat_id: int) -> sqlite3.Row | None:
        row = self.conn.execute(
            "SELECT * FROM mutes WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        if not row:
            return None
        if row["until_ts"] > 0 and int(time.time()) >= row["until_ts"]:
            self.remove_mute(owner_id, chat_id)
            return None
        return row

    def remove_mute(self, owner_id: int, chat_id: int) -> None:
        self.conn.execute(
            "DELETE FROM mutes WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        )
        self.conn.commit()

    def clear_all_mutes(self) -> int:
        cur = self.conn.execute("DELETE FROM mutes")
        self.conn.commit()
        return cur.rowcount

    # ---------- Антимут ----------

    def is_antimute_enabled(self, owner_id: int, chat_id: int) -> bool:
        row = self.conn.execute(
            "SELECT enabled FROM antimute WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        return bool(row and row["enabled"] == 1)

    def toggle_antimute(self, owner_id: int, chat_id: int) -> bool:
        new_state = not self.is_antimute_enabled(owner_id, chat_id)
        self.conn.execute(
            """
            INSERT INTO antimute (owner_id, chat_id, enabled)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_id, chat_id) DO UPDATE SET enabled = excluded.enabled
            """,
            (owner_id, chat_id, 1 if new_state else 0),
        )
        self.conn.commit()
        return new_state

    # ---------- Редакт-лог (.editlog) ----------

    def is_editlog_enabled(self, owner_id: int, chat_id: int) -> bool:
        row = self.conn.execute(
            "SELECT enabled FROM editlog_chats WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        return bool(row and row["enabled"] == 1)

    def toggle_editlog(self, owner_id: int, chat_id: int) -> bool:
        new_state = not self.is_editlog_enabled(owner_id, chat_id)
        self.conn.execute(
            """
            INSERT INTO editlog_chats (owner_id, chat_id, enabled)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_id, chat_id) DO UPDATE SET enabled = excluded.enabled
            """,
            (owner_id, chat_id, 1 if new_state else 0),
        )
        self.conn.commit()
        return new_state

    # ---------- Тайный чат (.secret) ----------

    def get_secret_delay(self, owner_id: int, chat_id: int) -> int:
        row = self.conn.execute(
            "SELECT delay_sec FROM secret_chats WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        return int(row["delay_sec"]) if row else 0

    def set_secret_delay(self, owner_id: int, chat_id: int, delay_sec: int) -> None:
        if delay_sec <= 0:
            self.conn.execute(
                "DELETE FROM secret_chats WHERE owner_id = ? AND chat_id = ?",
                (owner_id, chat_id),
            )
        else:
            self.conn.execute(
                """
                INSERT INTO secret_chats (owner_id, chat_id, delay_sec)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id, chat_id) DO UPDATE SET delay_sec = excluded.delay_sec
                """,
                (owner_id, chat_id, delay_sec),
            )
        self.conn.commit()

    # ---------- Автореакция (.react) ----------

    def get_auto_react(self, owner_id: int, chat_id: int) -> str | None:
        row = self.conn.execute(
            "SELECT emoji FROM auto_reacts WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        return str(row["emoji"]) if row else None

    def set_auto_react(self, owner_id: int, chat_id: int, emoji: str | None) -> None:
        if not emoji:
            self.conn.execute(
                "DELETE FROM auto_reacts WHERE owner_id = ? AND chat_id = ?",
                (owner_id, chat_id),
            )
        else:
            self.conn.execute(
                """
                INSERT INTO auto_reacts (owner_id, chat_id, emoji)
                VALUES (?, ?, ?)
                ON CONFLICT(owner_id, chat_id) DO UPDATE SET emoji = excluded.emoji
                """,
                (owner_id, chat_id, emoji),
            )
        self.conn.commit()

    # ---------- Автоответчик (.afk) ----------

    def get_afk(self, owner_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM afk_status WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()

    def set_afk(self, owner_id: int, reason: str) -> None:
        self.conn.execute(
            """
            INSERT INTO afk_status (owner_id, reason, since_ts)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_id) DO UPDATE SET
                reason = excluded.reason,
                since_ts = excluded.since_ts
            """,
            (owner_id, reason, int(time.time())),
        )
        self.conn.commit()

    def clear_afk(self, owner_id: int) -> None:
        self.conn.execute("DELETE FROM afk_status WHERE owner_id = ?", (owner_id,))
        self.conn.commit()

    # ---------- Журнал чатов для Mini App (вкладка «Чаты») ----------

    def last_peer_message_id(self, owner_id: int, chat_id: int) -> int | None:
        row = self.conn.execute(
            "SELECT message_id FROM chat_log WHERE owner_id = ? AND chat_id = ? AND is_out = 0 AND deleted = 0 "
            "ORDER BY ts DESC, message_id DESC LIMIT 1",
            (owner_id, chat_id),
        ).fetchone()
        return int(row["message_id"]) if row else None

    # ---------- Удалёнки ----------

    def get_deleted_peers(self, owner_id: int, page: int, per_page: int) -> tuple[list[sqlite3.Row], int]:
        total = self.conn.execute(
            "SELECT COUNT(DISTINCT chat_id) AS c FROM deleted_messages WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()["c"]
        offset = max(page, 0) * per_page
        rows = self.conn.execute(
            """
            SELECT
                chat_id,
                MAX(peer_username) AS peer_username,
                MAX(peer_name) AS peer_name,
                COUNT(*) AS cnt,
                MAX(deleted_at) AS last_ts
            FROM deleted_messages
            WHERE owner_id = ?
            GROUP BY chat_id
            ORDER BY last_ts DESC
            LIMIT ? OFFSET ?
            """,
            (owner_id, per_page, offset),
        ).fetchall()
        return rows, total

    def get_deleted_by_peer(
        self, owner_id: int, chat_id: int, page: int, per_page: int
    ) -> tuple[list[sqlite3.Row], int]:
        total = self.conn.execute(
            "SELECT COUNT(*) AS c FROM deleted_messages WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()["c"]
        offset = max(page, 0) * per_page
        rows = self.conn.execute(
            """
            SELECT * FROM deleted_messages
            WHERE owner_id = ? AND chat_id = ?
            ORDER BY deleted_at DESC
            LIMIT ? OFFSET ?
            """,
            (owner_id, chat_id, per_page, offset),
        ).fetchall()
        return rows, total

    def clear_deleted_by_peer(self, owner_id: int, chat_id: int) -> None:
        self.conn.execute(
            "DELETE FROM deleted_messages WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        )
        self.conn.commit()

    def count_deleted_for_owner(self, owner_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) AS c FROM deleted_messages WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()["c"]


def create_database_backup_if_due(force: bool = False) -> str | None:
    """Целостная копия SQLite и файлов Daruv; SQLite читается отдельным соединением."""
    path = create_backup(
        STORAGE, force=force, interval_seconds=BACKUP_INTERVAL_SECONDS,
        retain=BACKUP_RETENTION_COUNT,
    )
    return str(path) if path is not None else None


prepare_storage(STORAGE, allow_create=ALLOW_NEW_DATABASE)
db = Database()
migrate_access(db.conn)
newcomers = Newcomers(db.conn)
logger.info("Хранилище Daruv: %s", DB_PATH)


# ============================================================================
# ХЕЛПЕРЫ ДЛЯ НОВЕЙШЕГО BOT API, ПОДПИСОК, TIKTOK-РЕЖИМА И РЕФЕРАЛОВ
# ============================================================================

def styled_btn(
    text: str,
    *,
    style: str | None = None,
    icon_custom_emoji_id: str | None = None,
    **kwargs: Any,
) -> InlineKeyboardButton:
    """
    Создаёт InlineKeyboardButton с поддержкой цветных кнопок Bot API 9.4+:
    - style="primary"  -> синяя кнопка
    - style="success"  -> зелёная кнопка
    - style="danger"   -> красная кнопка
    - style=None       -> стандартная минималистичная кнопка
    """
    params: dict[str, Any] = {"text": text, **kwargs}
    if style in ("primary", "success", "danger"):
        params["style"] = style
    if icon_custom_emoji_id:
        params["icon_custom_emoji_id"] = icon_custom_emoji_id
    try:
        return InlineKeyboardButton(**params)
    except Exception:
        # Мягкий откат, если установлена старая версия aiogram без поддержки style
        params.pop("style", None)
        params.pop("icon_custom_emoji_id", None)
        return InlineKeyboardButton(**params)


def trial_card(user_id: int) -> str:
    """Срок пробного доступа: видна на стартовом экране, пока он идёт."""
    user = db.get_user(user_id)
    if not user or not user["trial_until"] or user["plus_until"] != user["trial_until"]:
        return ""
    if user["trial_until"] <= time.time():
        return ""
    end = time.strftime("%d.%m в %H:%M", time.gmtime(user["trial_until"] + PACK_TZ_DEFAULT * 3600))
    return f"\n\n<blockquote>✦ <b>Пробный Plus до {end} МСК</b>\nСписаний не будет. Базовые команды останутся.</blockquote>"


def miniapp_launch_url(tab: str = "") -> str:
    """Refresh Telegram's launch URL after upgrades, preserving the requested tab."""
    base = daruv_config.https_base(MINIAPP_URL)
    if not base:
        return ""
    query = {"tab": tab} if tab else {}
    query["v"] = miniappdaruv.VERSION
    return base + "?" + urlencode(query)


def miniapp_row(label: str = "Открыть Daruv", tab: str = "") -> list[list[InlineKeyboardButton]]:
    url = miniapp_launch_url(tab)
    if not url:
        return []
    return [[styled_btn(label, style="primary", web_app=WebAppInfo(url=url))]]


def format_plus_status(user: sqlite3.Row) -> str:
    """Форматирует статус Plus пользователя в минималистичном стиле."""
    if user["user_id"] == ADMIN_ID:
        return "✦ Безлимит (Admin)"
    plus_until = user["plus_until"]
    if plus_until == -1:
        return "✦ Безлимит"
    now = int(time.time())
    if plus_until > now:
        dt = time.strftime("%d.%m.%Y %H:%M МСК", time.gmtime(plus_until + PACK_TZ_DEFAULT * 3600))
        return f"✦ Активен до {dt}"
    return "○ Не активен"


def format_peer_label(username: str, name: str, chat_id: int) -> str:
    if username:
        return f"@{username}"
    if name:
        return name
    return f"ID {chat_id}"


def parse_duration(raw: str) -> tuple[int, str]:
    """
    Парсит время мута: 30s/30с, 10m/10м, 2h/2ч, 1d/1д.
    Возвращает (секунды, красивое описание). 0 секунд = бессрочно.
    """
    raw = raw.strip().lower()
    if not raw:
        return 0, "бессрочно"

    match = re.match(r"^(\d+)\s*([smhdсмчд]?)$", raw)
    if not match:
        return 0, "бессрочно"

    amount = int(match.group(1))
    unit = match.group(2) or "m"
    if amount <= 0:
        return 0, "бессрочно"

    if unit in ("s", "с"):
        return amount, f"{amount} сек."
    if unit in ("m", "м"):
        return amount * 60, f"{amount} мин."
    if unit in ("h", "ч"):
        return amount * 3600, f"{amount} ч."
    if unit in ("d", "д"):
        return amount * 86400, f"{amount} дн."
    return amount * 60, f"{amount} мин."


def extract_message_payload(message: Message) -> tuple[str, str, str | None]:
    """Извлекает тип, текст и file_id сообщения для кэширования и Удалёнок."""
    if message.text:
        return "text", message.text, None
    caption = message.caption or ""
    if message.photo:
        return "photo", caption, message.photo[-1].file_id
    if message.video:
        return "video", caption, message.video.file_id
    if message.voice:
        return "voice", caption, message.voice.file_id
    if message.video_note:
        return "video_note", caption, message.video_note.file_id
    if message.audio:
        return "audio", caption, message.audio.file_id
    if message.document:
        return "document", caption, message.document.file_id
    if message.sticker:
        return "sticker", message.sticker.emoji or "", message.sticker.file_id
    if message.animation:
        return "animation", caption, message.animation.file_id
    return "other", caption or "[Медиа / Системное сообщение]", None


def mark_self_deleted(bc_id: str, msg_id: int) -> None:
    """Помечает сообщение как удалённое самим ботом, чтобы не заносить его в Удалёнки."""
    now = time.time()
    SELF_DELETED_IDS[(bc_id, msg_id)] = now
    # Чистим устаревшие метки (старше 2 минут)
    expired = [k for k, ts in SELF_DELETED_IDS.items() if now - ts > 120]
    for k in expired:
        SELF_DELETED_IDS.pop(k, None)


def is_self_deleted(bc_id: str, msg_id: int) -> bool:
    key = (bc_id, msg_id)
    timestamp = SELF_DELETED_IDS.get(key)
    if timestamp is None:
        return False
    if time.time() - timestamp > 120:
        SELF_DELETED_IDS.pop(key, None)
        return False
    # Keep the tombstone until expiry so a repeated deleted update stays ignored.
    return True


async def safe_delete_message(bot: Bot, chat_id: int, msg_id: int | None) -> None:
    """Тихо удаляет сообщение, поддерживая чистоту чата без мусора."""
    if not msg_id:
        return
    with suppress(TelegramBadRequest, TelegramForbiddenError):
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)


def is_tiktok_mode() -> bool:
    return db.get_bool_setting("tiktok_mode", False)


def is_tiktok_demo_stats() -> bool:
    return is_tiktok_mode() and db.get_bool_setting("tiktok_demo_stats", False)


def get_tiktok_preset() -> dict[str, Any]:
    key = db.get_setting("tiktok_preset", "mid") or "mid"
    return TIKTOK_PRESETS.get(key, TIKTOK_PRESETS["mid"])


def mask_id_for_tiktok(uid: int) -> str:
    """В TikTok-режиме скрывает настоящие ID, чтобы не палить данные на записи."""
    if is_tiktok_mode():
        return "777•••888"
    return str(uid)


def normalize_sub_target(raw_id: str, raw_url: str = "") -> tuple[str, str]:
    """
    Приводит ввод канала/чата к корректному виду (chat_id, url).
    Понимает: @username, username, https://t.me/username, t.me/username,
    а также связки '-1001234567890 https://t.me/+invite' в любом порядке.
    """
    ident = (raw_id or "").strip()
    url = (raw_url or "").strip()

    # Если админ случайно передал ссылку первым аргументом, а ID вторым — меняем местами
    if ident.startswith(("http://", "https://", "t.me/")) and url.lstrip("-").isdigit():
        ident, url = url, ident

    # Извлекаем публичный @username из t.me/username (кроме приватных инвайтов t.me/+... и joinchat)
    m = re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]{4,})/?$", ident, re.IGNORECASE)
    if m and not ident.lower().endswith("/joinchat"):
        uname = m.group(1)
        if not uname.startswith("+"):
            ident = f"@{uname}"
            if not url:
                url = f"https://t.me/{uname}"
            return ident, url

    # Если ввели просто username без @ и это не числовой ID и не ссылка
    if ident and not ident.startswith(("@", "-", "http://", "https://", "t.me/")) and not ident.isdigit():
        if re.match(r"^[A-Za-z0-9_]{4,}$", ident):
            ident = f"@{ident}"

    if ident.startswith("@") and not url:
        url = f"https://t.me/{ident.lstrip('@')}"
    elif url.startswith("t.me/"):
        url = f"https://{url}"

    return ident, url


def get_required_resources() -> list[dict[str, str]]:
    """Возвращает настроенные в админке обязательные канал и чат Daruv (с автонормализацией)."""
    resources: list[dict[str, str]] = []
    ch_id = db.get_setting("sub_channel_id")
    ch_url = db.get_setting("sub_channel_url") or ""
    if ch_id:
        norm_id, norm_url = normalize_sub_target(ch_id, ch_url)
        resources.append(
            {
                "kind": "channel",
                "title": "Официальный канал Daruv",
                "chat_id": norm_id,
                "url": norm_url,
            }
        )
    chat_id = db.get_setting("sub_chat_id")
    chat_url = db.get_setting("sub_chat_url") or ""
    if chat_id:
        norm_id, norm_url = normalize_sub_target(chat_id, chat_url)
        resources.append(
            {
                "kind": "chat",
                "title": "Официальный чат Daruv",
                "chat_id": norm_id,
                "url": norm_url,
            }
        )
    return resources


async def check_bot_resource_access(bot: Bot, raw_chat_id: str) -> tuple[bool, str]:
    """
    Проверяет, видит ли бот канал/чат и есть ли у него права администратора
    (для каналов Telegram ОБЯЗАТЕЛЬНО требует, чтобы бот был администратором!).
    """
    norm_id, _ = normalize_sub_target(raw_chat_id)
    target: Any = int(norm_id) if norm_id.lstrip("-").isdigit() else norm_id
    try:
        chat = await bot.get_chat(target)
        me = await bot.get_me()
        bot_member = await bot.get_chat_member(chat.id, me.id)
        if bot_member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
            return True, f"✓ Бот админ · {chat.title or norm_id}"
        if chat.type == "channel":
            return False, "✕ Бот НЕ админ в канале! Добавь бота в администраторы канала."
        return True, f"△ Бот участник ({chat.title or norm_id}) · лучше дать админку"
    except Exception as e:
        err = str(e)
        if "chat not found" in err.lower():
            return False, "✕ Не найден! Проверь @тег / ID и добавь бота в канал/чат."
        if "member list is inaccessible" in err.lower() or "forbidden" in err.lower():
            return False, "✕ Нет прав! Добавь бота администратором в этот канал/чат."
        return False, f"✕ Ошибка доступа: {err[:70]}"


async def _notify_admin_sub_error(bot: Bot, res: dict[str, str], err_text: str) -> None:
    """Сообщает админу не чаще 1 раза в 10 минут, если Telegram не даёт проверить канал."""
    now = time.time()
    key = res["chat_id"]
    if now - SUB_WARN_COOLDOWN.get(key, 0) < 600:
        return
    SUB_WARN_COOLDOWN[key] = now
    with suppress(Exception):
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                f"△ <b>Проблема с проверкой подписки!</b>\n"
                f"───────────────\n"
                f"○ Ресурс: <b>{html.escape(res['title'])}</b>\n"
                f"○ Цель: <code>{html.escape(res['chat_id'])}</code>\n"
                f"○ Ошибка Telegram: <code>{html.escape(err_text[:120])}</code>\n\n"
                f"<i>Чтобы бот проверял подписку на канал, обязательно добавь "
                f"@{BOT_USERNAME} в <b>администраторы</b> этого канала!</i>"
            ),
        )


_verified_for_update = contextvars.ContextVar("verified_for_update", default=None)


async def check_user_subscriptions(bot: Bot, user_id: int) -> tuple[bool, list[dict[str, str]]]:
    """
    Проверяет подписку пользователя на официальный канал И официальный чат Daruv.
    Возвращает (прошёл_ли_проверку, список_неподписанных_ресурсов).
    """
    if user_id == ADMIN_ID or _verified_for_update.get() == user_id:
        return True, []

    resources = get_required_resources()
    if not resources:
        return True, []

    missing: list[dict[str, str]] = []
    for res in resources:
        raw_target = res["chat_id"]
        target: Any = int(raw_target) if raw_target.lstrip("-").isdigit() else raw_target
        try:
            member = await bot.get_chat_member(chat_id=target, user_id=user_id)
            is_ok = member.status in (
                ChatMemberStatus.MEMBER,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.CREATOR,
            ) or (
                member.status == ChatMemberStatus.RESTRICTED
                and bool(getattr(member, "is_member", False))
            )
            if not is_ok:
                missing.append(res)
        except TelegramBadRequest as e:
            err_low = str(e).lower()
            # В каналах Telegram часто возвращает 'user not found' / 'participant_id_invalid' для неподписанных!
            if "user not found" in err_low or "participant_id_invalid" in err_low:
                missing.append(res)
            else:
                logger.warning("Ошибка проверки подписки в %s: %s", raw_target, type(e).__name__)
                await _notify_admin_sub_error(bot, res, str(e))
                # Всё равно показываем ресурс, если есть ссылка, чтобы канал не пропадал молча
                missing.append({**res, "error":"unavailable"})
        except Exception as e:
            logger.warning("Не удалось проверить подписку в %s: %s", raw_target, type(e).__name__)
            await _notify_admin_sub_error(bot, res, str(e))
            missing.append({**res, "error":"unavailable"})

    return len(missing) == 0, missing


async def process_verified_referral(bot: Bot, user_id: int) -> None:
    """Засчитывает первое подключение друга и уведомляет пригласившего."""
    referrer_id = db.verify_referral_if_pending(user_id)
    if not referrer_id:
        return
    u = db.get_user(user_id)
    tag = f"@{u['username']}" if (u and u["username"]) else (u["full_name"] if u else "Пользователь")
    inviter = db.get_user(referrer_id)
    reward = ("У тебя уже есть бессрочный Plus." if inviter["plus_until"] == -1
              else "Твой Plus продлён на 24 часа.")
    with suppress(TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        await bot.send_message(
            chat_id=referrer_id,
            text=(
                f"✦ <b>Друг подключил Daruv!</b>\n"
                f"Приглашение для <b>{html.escape(tag)}</b> засчитано. {reward}"
            ),
        )


async def notify_admin_purchase(
    bot: Bot,
    buyer_id: int,
    title: str,
    amount: int,
    method: str,
    extra_line: str = "",
) -> None:
    """Отправляет администратору уведомление о новой покупке или пополнении."""
    u = db.get_user(buyer_id)
    uname = f"@{u['username']}" if (u and u["username"]) else "без юзернейма"
    fname = html.escape((u["full_name"] if u else "") or "Пользователь")
    extra_block = f"\n{extra_line}" if extra_line else ""
    text = (
        f"✦ <b>Новая покупка · DARUV</b>\n"
        f"───────────────\n"
        f"○ Покупатель: <b>{fname}</b> ({uname})\n"
        f"○ ID: <code>{buyer_id}</code>\n"
        f"◇ Товар: <b>{html.escape(title)}</b>\n"
        f"⋆ Сумма: <b>{amount} ★</b> ({html.escape(method)})"
        f"{extra_block}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("◇ Карточка", style="primary", callback_data=f"adm:u:{buyer_id}:0"),
                styled_btn("▷ Написать", style="success", callback_data=f"adm:msg:{buyer_id}:0"),
            ]
        ]
    )
    with suppress(TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        await bot.send_message(chat_id=ADMIN_ID, text=text, reply_markup=kb)


def is_maintenance_blocked(user_id: int) -> bool:
    return user_id != ADMIN_ID and db.get_bool_setting("maintenance_mode", False)


async def render_screen(
    bot: Bot,
    user_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    photo_id: str | None = None,
    callback: CallbackQuery | None = None,
    effect_id: str | None = None,
) -> bool:
    """
    Универсальный рендер экранов бота (с фиксом пропадания чата при первом входе!):
    1. Сначала редактирует на месте (если формат фото/текст совпадает).
    2. Если формат меняется или отправляется новое сообщение — СНАЧАЛА успешно
       отправляет новое сообщение, и ТОЛЬКО ПОСЛЕ ЭТОГО удаляет старое.
       Благодаря этому чат пользователя никогда не остаётся пустым.
    """
    # У Telegram лимит подписи к фото — 1024 символа
    effective_photo = photo_id if (photo_id and len(text) <= 1000) else None
    old_msg_id_to_delete: int | None = None

    if callback and callback.message and not effect_id:
        msg = callback.message
        has_photo_now = bool(msg.photo)

        # Фото -> Фото
        if has_photo_now and effective_photo:
            try:
                await msg.edit_media(
                    media=InputMediaPhoto(media=effective_photo, caption=text),
                    reply_markup=reply_markup,
                )
                db.set_last_menu_msg(user_id, msg.message_id)
                return True
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    return False

        # Текст -> Текст
        if not has_photo_now and not effective_photo:
            try:
                await msg.edit_text(
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                db.set_last_menu_msg(user_id, msg.message_id)
                return True
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    return False

        # Формат изменился — удалим старое ТОЛЬКО ПОСЛЕ отправки нового!
        old_msg_id_to_delete = msg.message_id
    else:
        user = db.get_user(user_id)
        if user and user["last_menu_msg_id"]:
            old_msg_id_to_delete = user["last_menu_msg_id"]

    extra_kwargs: dict[str, Any] = {}
    if effect_id:
        extra_kwargs["message_effect_id"] = effect_id

    sent: Message | None = None
    try:
        if effective_photo:
            sent = await bot.send_photo(
                chat_id=user_id,
                photo=effective_photo,
                caption=text,
                reply_markup=reply_markup,
                **extra_kwargs,
            )
        else:
            sent = await bot.send_message(
                chat_id=user_id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
                **extra_kwargs,
            )
    except TelegramBadRequest:
        # Фолбэк, если фото/эффект устарели
        sent = await bot.send_message(
            chat_id=user_id,
            text=text,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )

    if sent:
        db.set_last_menu_msg(user_id, sent.message_id)
        if old_msg_id_to_delete and old_msg_id_to_delete != sent.message_id:
            await safe_delete_message(bot, user_id, old_msg_id_to_delete)
    return sent is not None


async def relay_media_message(
    bot: Bot,
    source: Message,
    target_chat_id: int,
    header_html: str,
    reply_markup: InlineKeyboardMarkup,
) -> None:
    """
    Пересылает любое сообщение (текст, фото/скриншот, видео, голосовое, кружок,
    документ, аудио, стикер, гифку) с красивым заголовком и кнопкой «Ответить».
    """
    if source.text:
        body = html.escape(source.text)
        await bot.send_message(
            chat_id=target_chat_id,
            text=f"{header_html}\n\n{body}",
            reply_markup=reply_markup,
        )
        return

    caption_body = html.escape(source.caption or "")
    full_caption = f"{header_html}\n\n{caption_body}" if caption_body else header_html
    if len(full_caption) > 1000:
        full_caption = full_caption[:995] + "…"

    if source.photo:
        await bot.send_photo(
            chat_id=target_chat_id,
            photo=source.photo[-1].file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.video:
        await bot.send_video(
            chat_id=target_chat_id,
            video=source.video.file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.document:
        await bot.send_document(
            chat_id=target_chat_id,
            document=source.document.file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.voice:
        await bot.send_voice(
            chat_id=target_chat_id,
            voice=source.voice.file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.audio:
        await bot.send_audio(
            chat_id=target_chat_id,
            audio=source.audio.file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.animation:
        await bot.send_animation(
            chat_id=target_chat_id,
            animation=source.animation.file_id,
            caption=full_caption,
            reply_markup=reply_markup,
        )
    elif source.video_note:
        await bot.send_message(chat_id=target_chat_id, text=header_html)
        await bot.send_video_note(
            chat_id=target_chat_id,
            video_note=source.video_note.file_id,
            reply_markup=reply_markup,
        )
    elif source.sticker:
        await bot.send_message(chat_id=target_chat_id, text=header_html)
        await bot.send_sticker(
            chat_id=target_chat_id,
            sticker=source.sticker.file_id,
            reply_markup=reply_markup,
        )
    else:
        await bot.send_message(
            chat_id=target_chat_id,
            text=f"{header_html}\n\n<i>[Вложение]</i>",
            reply_markup=reply_markup,
        )


# ============================================================================
# ТЕКСТЫ И КЛАВИАТУРЫ (МИНИМАЛИЗМ · БЕЛЫЕ КОНТУРНЫЕ СИМВОЛЫ · ЦВЕТНЫЕ КНОПКИ)
# ============================================================================

def build_sub_gate_screen(missing: list[dict[str, str]], entry: str = "home") -> tuple[str, InlineKeyboardMarkup, str | None]:
    all_res = get_required_resources()
    missing_kinds = {r["kind"] for r in missing}
    errors = {r["kind"] for r in missing if r.get("error")}

    status_lines: list[str] = []
    for res in all_res:
        mark = "○" if res["kind"] in missing_kinds else "✓"
        if res["kind"] in errors:
            state_word = "проверка временно недоступна"
        elif res["kind"] == "channel":
            state_word = "подписка обязательна" if res["kind"] in missing_kinds else "подписка есть"
        else:
            state_word = "вступление обязательно" if res["kind"] in missing_kinds else "ты уже в чате"
        status_lines.append(f"{mark} <b>{res['title']}</b> — <i>{state_word}</i>")

    text = (
        f"◈ <b>Доступ к @{BOT_USERNAME}</b>\n\n"
        + ("Не удалось получить ответ от Telegram. Если ты уже подписан, не выходи из чата. "
           "Повтори проверку чуть позже или напиши в поддержку."
           if errors else "Для этой функции выполни только оставшиеся шаги.")
        + ("\n" + "\n".join(status_lines) + "\n" if status_lines else "")
        + "\nВернись сюда и нажми «Проверить доступ»."
    )
    rows: list[list[InlineKeyboardButton]] = []
    rows.append([styled_btn("Попробовать на примере", callback_data="hello:start")])
    for res in all_res:
        if res["kind"] in missing_kinds - errors and res.get("url"):
            label = "Подписаться на канал" if res["kind"] == "channel" else "Вступить в чат"
            rows.append([styled_btn(label, style="primary", url=res["url"])])
    rows.append([styled_btn("✓ Проверить доступ", style="success",
                            callback_data=f"sub:check:{entry}")])
    rows.append([styled_btn("Нужна помощь",callback_data="support:start")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows), db.get_screen_photo("sub")


def has_onboarding_access(user_id: int) -> bool:
    return user_id == ADMIN_ID or db.get_setting(access_key(user_id)) is not None


def connection_active(bc_id: str, user_id: int) -> bool:
    """Verify ownership again after yielding to Telegram, including on disconnect."""
    current = db.get_user_by_connection(bc_id)
    return bool(current and current["user_id"] == user_id and not is_maintenance_blocked(user_id))


async def ensure_business_access(bot: Bot, user_id: int) -> bool:
    if is_maintenance_blocked(user_id):
        return False
    if has_onboarding_access(user_id):
        return True
    if not get_required_resources():
        db.set_setting(access_key(user_id), "1")
        return True
    key = f"{access_key(user_id)}:notice"
    notice = db.get_setting(key)
    now = int(time.time())
    if notice and notice.isdigit() and now - int(notice) < 300:
        return False
    db.set_setting(key, str(now))
    try:
        ok, missing = await check_user_subscriptions(bot, user_id)
        if ok:
            db.set_setting(access_key(user_id), "1")
            acquisition.mark(db.conn,user_id,"passed")
            return True
        text, kb, photo = build_sub_gate_screen(missing)
        await render_screen(bot, user_id, text, kb, photo_id=photo)
        acquisition.mark(db.conn,user_id,"gate")
    except Exception as exc:
        logger.warning("Не удалось показать шаги входа (%s)", type(exc).__name__)
    return False


def _action(title: str, action: str, main: bool = False):
    return styled_btn(title, callback_data="hello:" + action, style="primary" if main else None)


def _copy(title: str, text: str):
    return styled_btn(title, copy_text=CopyTextButton(text=text))


def _start_offer(uid: int) -> str:
    # Only start the offer window on a screen that actually shows the price.
    deal = return_offer(uid)
    if not deal:
        return ""
    return (f"\n\n/plus · 30 дней за <b>{deal['price']} ★</b> вместо {deal['base']} ★"
            f"\nДо {retention.deadline(deal['expires'])}. Без продления.")


def _preview_action(action: str, mode: str) -> str:
    """Keep the original ad on Back, without putting arbitrary start parameters into buttons."""
    return f"{action}:{mode}" if mode in welcome.AD_LINKS and mode != "chat" else action


def _opening(user_id: int, mode: str = "chat") -> tuple[str, InlineKeyboardMarkup]:
    text, options = welcome.intro(mode)
    text += "\n<i>Этот пример видишь только ты.</i>" + _start_offer(user_id)
    rows = [
        [_action(label, "pick:" + key, True) for label, key in options],
        [_action("Ещё", _preview_action("more", mode))],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _try_more(uid: int, mode: str = "chat") -> tuple[str, InlineKeyboardMarkup]:
    user = db.get_user(uid)
    connected = bool(user and user["is_connected"])
    text = "<b>Попробуй в личке</b>"
    if not connected:
        text += "\nПодключить свои чаты — /connect"
    rows = [
        [_action("Своя фраза", "write"), _action("Автоответ", "pick:auto")],
        [_action("Примеры", _preview_action("examples", mode)), styled_btn("Команды", callback_data="cmds")],
        [_action("‹ Назад", _preview_action("start", mode)),
         styled_btn("Меню", callback_data="menu:more") if connected or uid == ADMIN_ID
         else _action("Мой Daruv", _preview_action("account", mode))],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _preview_examples(mode: str) -> tuple[str, InlineKeyboardMarkup]:
    rows = [
        [_action("Обнять", "pick:hug"), _action("Квиз", "pick:quiz")],
        [_action("История", "pick:history"), _action("Счёт в кафе", "pick:split")],
        [_action("‹ Назад", _preview_action("more", mode)), _action("Стили фраз", "start")],
    ]
    return "<b>Примеры</b> · Только для тебя", InlineKeyboardMarkup(inline_keyboard=rows)


def _preview_account(uid: int, mode: str) -> tuple[str, InlineKeyboardMarkup]:
    user = db.get_user(uid)
    text = "<b>Мой Daruv</b>"
    if (user and uid != ADMIN_ID
            and not (user["is_connected"] or user["trial_used"] or user["stars_spent"] or db.has_plus(uid))):
        text += f"\n{TRIAL_DAYS} дней Plus после подключения. Без автосписаний."
    rows = [
        [styled_btn("Подключить чаты", style="primary", callback_data="guide:connect")],
        *miniapp_row("Открыть Mini App"),
        [styled_btn("Профиль", callback_data="profile"), styled_btn("Данные", callback_data="guide:privacy")],
    ]
    if uid != ADMIN_ID:
        status = retention.reminder_status(db.conn, uid, db.get_plan_price(retention.PLAN))
        if status == "off":
            rows.append([_action("Напомнить позже", "reminder")])
        elif status == "on":
            rows.append([_action("Отключить напоминание", "off")])
    rows.append([_action("‹ Назад", _preview_action("more", mode))])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _next_step(uid: int) -> list:
    user = db.get_user(uid)
    connected = bool(user and user["is_connected"])
    return [
        [styled_btn("Настройки чата" if connected else "Как включить в чатах", style="primary",
                    callback_data="menu:chats" if connected else "guide:connect")],
        [_action("Другие функции", "more"), _action("Пока не готов", "feedback")],
    ]


def _result_card(uid: int, key: str) -> tuple[str, InlineKeyboardMarkup]:
    text, value = welcome.reply(key)
    rows = []
    if value:
        rows.append([_copy("Скопировать команду" if value.startswith(".") else "Скопировать ответ",value)])
    if key in welcome.TITLES:
        other = "funny" if key=="cute" else "cute"
        rows.append([_action("Своя фраза", "write"),
                     _action("Другой стиль", "pick:"+other)])
    elif key=="history":
        rows.append([styled_btn("Как хранятся данные", callback_data="guide:privacy")])
    else:
        rows.append([_action("Попробовать стили", "start")])
    rows.extend(_next_step(uid))
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def build_onboarding_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup, str | None]:
    text, kb = _opening(user_id)
    return text, kb, None


def _offer_settings(uid):
    offer = return_offer(uid)
    row = db.conn.execute("SELECT issued FROM daruv_return_offer WHERE user_id=?", (uid,)).fetchone()
    user = db.get_user(uid)
    rows = []
    if offer:
        text = offer_text(offer)
        rows.append([styled_btn("Проверить цену", style="primary", callback_data="plan:30d")])
    elif retention.subscribed(db.conn, uid):
        text = ("<b>Одно напоминание включено</b>\n\nЕсли не заглянешь три дня, пришлю личное предложение. "
                "Во время Plus или пробной недели напоминаний о скидке не будет. Отключить можно здесь или в /privacy.")
        rows.append([_action("Отключить напоминание", "off")])
    elif (row and row[0]) or uid==ADMIN_ID or (user and user["plus_until"]==-1) or db.get_plan_price("30d")<5:
        text = "Повторных предложений не будет. Когда захочешь вернуться к переписке, нажми /demo."
    else:
        text = ("<b>Зайти позже?</b>\n\nМогу один раз напомнить о Daruv, если не будешь пользоваться им три дня. "
                "Вместе с напоминанием получишь личную скидку на 30 дней Plus. Она действует 48 часов. "
                "Если Plus уже есть, отсчёт начнётся после его окончания.\n\n"
                "Отказ не влияет на доступ к боту.")
        rows.append([_action("Напомнить один раз", "on",True)])
    rows.append([_action("Вернуться к примеру", "start"),_action("Все функции", "more")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _home_action(uid: int) -> str:
    """Returning from a public guide must not force a subscription check on a visitor."""
    user = db.get_user(uid)
    return "menu" if uid == ADMIN_ID or (user and user["is_connected"]) else "hello:start"


def connection_guide(uid: int) -> tuple[str, InlineKeyboardMarkup]:
    tag = f"@{BOT_USERNAME}"
    text = (
        "<b>Подключение к чатам</b>\n\n"
        f"1. Скопируй <code>{tag}</code>.\n"
        "2. В настройках Telegram открой «Автоматизация чатов» или «Telegram для бизнеса» → «Чат-боты». "
        "На некоторых устройствах раздел находится в «Изменить профиль».\n"
        "3. Добавь бота, выбери чаты и разреши отвечать. Удаление своих сообщений нужно, чтобы скрывать команды.\n\n"
        "Выбери чат, где собеседник согласен. Бот получает сообщения выбранных чатов. "
        "Запись истории можно приостановить через /privacy ещё до подключения."
    )
    user = db.get_user(uid)
    if user and uid != ADMIN_ID and not (user["trial_used"] or user["stars_spent"] or db.has_plus(uid)):
        text += (f"\n\n<b>{TRIAL_DAYS} дней Plus бесплатно</b> после первого подтверждённого подключения. "
                 "Автосписаний нет. Базовые команды останутся.")
    return text, InlineKeyboardMarkup(inline_keyboard=[
        [styled_btn(f"Скопировать {tag}", copy_text=CopyTextButton(text=tag))],
        [styled_btn("Открыть настройки Telegram", style="primary", url=SETTINGS_URL)],
        [styled_btn("Проверить подключение", style="success", callback_data="check_connection")],
        [styled_btn("Как хранятся данные", callback_data="guide:privacy"), styled_btn("Помощь", callback_data="support:start")],
        [styled_btn("‹ К началу", callback_data=_home_action(uid))],
    ])


def build_main_menu(user_id: int) -> tuple[str, InlineKeyboardMarkup, None]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    status = "Чаты подключены" if demo or (user and user["is_connected"]) else "В личке"
    text = (
        f"<b>Daruv</b> · {status}{' · Демо' if demo else ''}\n"
        "Попробуй здесь <code>.layout Ghbdtn!</code> → Привет!"
    ) + trial_card(user_id) + _start_offer(user_id)
    rows = [[styled_btn("Команды", style="primary", callback_data="cmds"),
             styled_btn("Меню", callback_data="menu:more")]]
    return text, InlineKeyboardMarkup(inline_keyboard=rows), None


def _menu_section(uid: int, section: str) -> tuple[str, InlineKeyboardMarkup, str | None]:
    """These sections share the same access checks as the main menu."""
    demo = uid == ADMIN_ID and is_tiktok_demo_stats()
    photo = None
    back = styled_btn("‹ Назад", callback_data="menu:more")
    if section == "menu:chats":
        deleted = get_tiktok_preset()["deleted"] if demo else db.count_deleted_for_owner(uid)
        text = "<b>Мои чаты</b>"
        rows = [
            [styled_btn("Автоответчик", callback_data="prefs:reply"),
             styled_btn("Стиль текста", callback_data="prefs:styles")],
            [styled_btn("История", callback_data="history:0"),
             styled_btn(f"Удалённые · {deleted}", callback_data="deleted:0")],
            [back, styled_btn("Настройки", callback_data="prefs:home")],
        ]
    elif section == "menu:bonus":
        user = db.get_user(uid)
        balance = get_tiktok_preset()["balance"] if demo else user["balance"]
        text = (f"<b>Plus и бонусы</b>{' · Демо' if demo else ''}\n"
                f"{format_plus_status(user)} · Баланс {balance} ★")
        rows = [
            [styled_btn("Daruv Plus", callback_data="shop"), styled_btn("Позвать друга", callback_data="guide:invite")],
            *partner_buttons(),
            [back],
        ]
    else:
        text = "<b>Меню Daruv</b>"
        photo = db.get_screen_photo("menu")
        footer = [styled_btn("‹ Назад", callback_data="menu")]
        if uid == ADMIN_ID and not (is_tiktok_mode() and db.get_bool_setting("tiktok_hide_admin", False)):
            footer.append(styled_btn("Админка", callback_data="admin"))
        rows = [
            *miniapp_row("Открыть Mini App"),
            [styled_btn("Мои чаты", callback_data="menu:chats"), styled_btn("Профиль", callback_data="profile")],
            [styled_btn("Plus и бонусы", callback_data="menu:bonus"), styled_btn("Помощь", callback_data="guide:help")],
            footer,
        ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows), photo


def build_profile_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup, str | None]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    preset = get_tiktok_preset()

    plus_str = format_plus_status(user) if user else "○ Не активен"
    balance = preset["balance"] if demo else (user["balance"] if user else 0)
    stars_spent = preset["spent"] if demo else (user["stars_spent"] if user else 0)
    ref_count = preset["refs"] if demo else db.count_verified_referrals(user_id)
    shown_id = mask_id_for_tiktok(user_id)
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"

    text = (
        f"○ <b>Профиль · DARUV</b>{' · Демо' if demo else ''}\n"
        f"───────────────\n"
        f"○ ID: <code>{shown_id}</code>\n"
        f"◇ Plus: <b>{plus_str}</b>\n"
        f"⋆ Баланс: <b>{balance} ★</b>\n"
        f"⋆ Потрачено звёзд: <b>{stars_spent} ★</b>\n\n"
        f"<blockquote>"
        f"✦ <b>День Plus за друга</b>\n"
        f"Друг впервые запускает Daruv по твоей ссылке и подключает его к аккаунту. "
        f"Тебе начисляется 1 день. Друг тоже может приглашать по своей ссылке.\n\n"
        f"○ Приглашений засчитано: <b>{ref_count}</b>"
        f"</blockquote>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("✦ Пополнить", style="danger", callback_data="topup"),
                styled_btn("Пригласить друга", url="https://t.me/share/url?" + urlencode({"url":ref_link,"text":"Попробуй .split для счёта с друзьями или .quiz для игры. При первом подключении Daruv — неделя Plus бесплатно."})),
            ],
            [styled_btn("История оплат", callback_data="payment:history"),
             styled_btn("Доступ к чатам", callback_data="guide:connect")],
            [
                styled_btn("Настройки", callback_data="prefs:home"),
                styled_btn("◁ Меню", callback_data="menu"),
                styled_btn("○ Поддержка", callback_data="support:start"),
            ],
        ]
    )
    return text, kb, db.get_screen_photo("profile")


TOOL_SECTIONS = {"tools": "Расчёты и время", "txt": "Текст", "fun": "Игры и шутки"}


def build_commands_hub(query: str = "", *, matches=None, home: str = "menu") -> tuple[str, InlineKeyboardMarkup]:
    if query.strip():
        rows = matches if matches is not None else daruv_catalog.find(query)
        lines = ["<b>Поиск команд</b>"]
        if not rows:
            lines.append("Не нашёл такую задачу. Попробуй <code>/commands ужин</code> или <code>/commands обнять</code>.")
        for _, syntax, alias, about, examples, plus in rows[:6]:
            example = syntax if syntax.startswith(".dl ") else examples[0]
            badge = " · Plus" if plus else ""
            if syntax.split()[0] in daruv_catalog.CHAT_ONLY:
                badge += " · В подключённом чате"
            lines.append(f"<b>{html.escape(syntax.split()[0])}</b> · {html.escape(alias)}{badge}\n"
                         f"{html.escape(about)}\n<code>{html.escape(example)}</code>")
        if len(rows) > 6:
            lines.append("Есть ещё варианты. Уточни задачу или открой каталог.")
        if rows:
            lines.append("Нажми на пример, чтобы скопировать. Команда сама не запустится.")
        actions = []
        if len(rows) == 1:
            syntax, examples = rows[0][1], rows[0][4]
            name = syntax.split()[0]
            text = name if name == ".dl" else examples[0]
            if len(text) <= 256:
                actions.append([styled_btn(
                    f"Скопировать {name}", style="primary", copy_text=CopyTextButton(text=text)
                )])
            if name in daruv_catalog.CHAT_ONLY:
                actions.append([styled_btn("Как подключить чат", callback_data="guide:connect")])
        return "\n\n".join(lines), InlineKeyboardMarkup(inline_keyboard=[
            *actions,
            *miniapp_row("Открыть каталог", "commands"),
            [styled_btn("Все команды", callback_data="cmds"), styled_btn("К началу", callback_data=home)],
        ])
    text = (
        "<b>Команды</b>\nВыбери раздел или найди команду по задаче.\n"
        "Например, <code>/commands ужин</code>\n\n"
        "<i>В подключённом чате ответ увидит собеседник.</i>"
    )
    rows = [
        [styled_btn("Расчёты и время", callback_data="tools:tools:0"),
         styled_btn("Текст", callback_data="tools:txt:0")],
        [styled_btn("Игры и шутки", callback_data="tools:fun:0"),
         styled_btn("Чат и эффекты", callback_data="cmds:base")],
        [styled_btn("‹ К началу", callback_data=home), styled_btn("Ещё", callback_data="cmds:more")],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _more_commands() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "<b>Быстрые действия</b>\n\n"
        "<code>.pick пицца | суши</code> → случайный выбор\n"
        "<code>.remind 20m проверить пиццу</code> → напомню в личке"
    )
    rows = [
        *miniapp_row("Поиск по командам", "commands"),
        [styled_btn("Разделить счёт", callback_data="widget:split"),
         styled_btn("Напоминания", callback_data="reminders:list")],
        [styled_btn("Подключить чат", callback_data="guide:connect"),
         styled_btn("Команды Plus", callback_data="cmds:plus")],
    ]
    if GUEST_ACTIVE:
        text += f"\n\n<b>Разовый вызов</b> · отправь <code>@{BOT_USERNAME} .split 1500 4</code> в чате с поддержкой гостевого режима. Daruv ответит один раз без доступа к истории."
    if INLINE_ACTIVE:
        text += f"\n\nМожно без подключения. Введи <code>@{BOT_USERNAME} .quiz</code> в любом чате и выбери ответ."
        rows.append([styled_btn("Попробовать в другом чате", switch_inline_query_chosen_chat=daruv_inline.choose_chat(".quiz"))])
    rows.append([styled_btn("‹ Назад", callback_data="cmds")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def tools_page(section: str, page: int) -> tuple[str, InlineKeyboardMarkup]:
    items = [row for row in CATALOG if row[0] == section]
    per_page = 4
    last = (len(items) - 1) // per_page
    page = max(0, min(last, page))
    lines = [f"<b>{TOOL_SECTIONS[section]}</b>  ·  {page + 1}/{last + 1}",
             "Нажми на пример, вставь его сюда и отправь."]
    for _, syntax, alias, about, examples, _ in items[page*per_page:][:per_page]:
        lines.append(f"<b>{html.escape(syntax.split()[0])}</b> · {html.escape(alias)}\n"
                     f"{html.escape(about)}\n<code>{html.escape(examples[0])}</code>")
    nav = []
    if page:
        nav.append(styled_btn("‹ Назад", callback_data=f"tools:{section}:{page-1}"))
    if page < last:
        nav.append(styled_btn("Дальше ›", callback_data=f"tools:{section}:{page+1}"))
    rows = ([nav] if nav else []) + [[styled_btn("Все команды", callback_data="cmds")]]
    return "\n\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def build_commands_base() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "○ <b>Бесплатные команды</b>\n"
        "───────────────\n"
        f"<b>Скачать видео и фото</b> — {DL_FREE_PER_DAY} загрузок в день\n"
        "<blockquote><code>.dl ссылка</code> — TikTok, Instagram, YouTube, Pinterest.\n"
        "YouTube до 500 МБ; большие файлы — временной ссылкой.</blockquote>\n"
        "<b>Пранки и реакции · бесплатно</b>\n"
        "<blockquote><code>.troll</code> — серия шуточных фраз\n"
        "<code>.haha</code> — смех и реакция на сообщение\n"
        "<code>.dox [имя]</code> — вымышленное досье\n"
        "<code>.snos [причина]</code> — симуляция терминала\n"
        "<code>.fake typing</code> · <code>.fake voice</code> · <code>.fake video</code>\n"
        "<code>.spam [текст]</code> — анимация одного сообщения\n"
        "<code>.stop</code> — остановить текущий эффект\n"
        "<i>.dox и .snos — пранки: без поиска данных и отправки жалоб.</i></blockquote>\n"
        "<b>Чат и инструменты</b>\n"
        "<blockquote expandable><code>.mute 10m</code> · <code>.unmute</code>\n"
        "<code>.time город</code> · <code>.pass</code></blockquote>\n"
    )
    rows = [[styled_btn("Все инструменты и игры", style="primary", callback_data="cmds")],
            [styled_btn("✦ Plus команды", callback_data="cmds:plus")],
            [styled_btn("◁ Назад", callback_data="cmds")]]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def build_commands_plus(has_plus: bool) -> tuple[str, InlineKeyboardMarkup]:
    status_line = "✓ <b>Plus активен</b>" if has_plus else "✕ <b>Нужна подписка Plus</b>"
    text = (
        "✦ <b>Plus команды</b>\n"
        "───────────────\n"
        f"{status_line} · загрузки без дневного лимита\n\n"
        "<b>Чат и история</b>\n"
        "<blockquote expandable>△ Удалёнки — сохранённые удалённые сообщения\n"
        "<code>.antimute</code> · <code>.save</code> · <code>.react 🔥</code> · "
        "<code>.clear 10</code> · <code>.export</code></blockquote>\n"
        "<b>Голос и перевод</b>\n<blockquote><code>.tts Привет</code> · "
        "<code>.stt en</code> · <code>.tr ru</code></blockquote>\n"
        "<b>Поделиться</b>\n<blockquote><code>.photo</code> · <code>.geo</code></blockquote>"
    )
    rows: list[list[InlineKeyboardButton]] = []
    if not has_plus:
        rows.append([styled_btn("✦ Купить Plus", style="success", callback_data="shop")])
    rows.extend([[styled_btn("○ Бесплатные", callback_data="cmds:base")],
                 [styled_btn("◁ Назад", callback_data="cmds")]])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _monthly_saving(p_30: int, p_7: int) -> int:
    """Compare the daily rates, with the same half-up rounding as in the Mini App."""
    base = 30 * p_7
    return min(99, (100 * (base - 7 * p_30) + base // 2) // base)


def return_offer(user_id: int):
    if user_id == ADMIN_ID:
        return None
    price = db.get_plan_price(retention.PLAN)
    return retention.visit(db.conn, user_id, price)


def offer_text(offer) -> str:
    return (f"✦ <b>Твоя цена на 30 дней — {offer['price']} ★</b> вместо {offer['base']} ★.\n"
            f"До {retention.deadline(offer['expires'])}. Один платёж без продления.")


def build_shop_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    lifetime = _lifetime_plus(user_id, user)
    balance = get_tiktok_preset()["balance"] if demo else (user["balance"] if user else 0)
    status = format_plus_status(user) if user else "Не активен"
    title = "Daruv Plus · Демо" if demo else "Daruv Plus"
    text = (
        f"✦ <b>{title}</b>\n{status} · Баланс {balance} ★\n\n"
        "Переводи переписку, расшифровывай голосовые и скачивай видео без дневного лимита. "
        "С Plus также доступна история подключённых чатов, если включена запись."
    )
    rows: list[list[InlineKeyboardButton]] = []
    if lifetime and not demo:
        text += "\n\n<b>У тебя бессрочный доступ.</b> Все функции уже открыты."
        rows.append([styled_btn("Команды Plus", callback_data="cmds:plus")])
    else:
        eligible = bool(user and not (user["trial_used"] or user["stars_spent"] or db.has_plus(user_id)))
        if eligible:
            text += (f"\n\n<blockquote>🎁 <b>{TRIAL_DAYS} дней бесплатно</b>\n"
                     "Неделя начнётся после первого подключения к чатам. Карта не нужна.</blockquote>")
            rows.append([styled_btn("Попробовать бесплатно", style="primary", callback_data="guide:connect")])
        else:
            text += trial_card(user_id)
        p_7 = db.get_plan_price("7d")
        offer = return_offer(user_id)
        p_30 = offer["price"] if offer else db.get_plan_price("30d")
        if offer:
            text += "\n\n" + offer_text(offer)
            if eligible:
                text += " Скидка и пробная неделя не суммируются."
        p_unlim = db.get_plan_price("unlimited")
        saving = _monthly_saving(p_30, p_7)
        if saving > 0 and not offer:
            text += f"\n\nПри покупке на 30 дней каждый день на <b>{saving}%</b> дешевле, чем на неделю."
        text += ("\n\nРазовый платёж звёздами Telegram или с баланса. Автопродления нет. "
                 "Когда Plus закончится, базовые команды останутся.")
        rows.extend([
            [styled_btn(f"7 дней · {p_7} ★", callback_data="plan:7d"),
             styled_btn(f"30 дней · {p_30} ★", style="primary" if saving > 0 and not eligible else None,
                        callback_data="plan:30d")],
            [styled_btn(f"Навсегда · {p_unlim} ★", callback_data="plan:unlimited")],
            [styled_btn("Оставить отзыв о Plus", callback_data="feedback:ask")],
        ])
    rows.append([styled_btn("Мои платежи", callback_data="payment:history"),
                 styled_btn("В меню", callback_data="menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _lifetime_plus(user_id: int, user: sqlite3.Row | None) -> bool:
    return user_id == ADMIN_ID or (user is not None and user["plus_until"] == -1)


def build_plan_checkout_screen(user_id: int, plan_key: str) -> tuple[str, InlineKeyboardMarkup]:
    plan = SHOP_PLANS[plan_key]
    offer = return_offer(user_id) if plan_key == retention.PLAN else None
    price = offer["price"] if offer else db.get_plan_price(plan_key)
    user = db.get_user(user_id)
    if _lifetime_plus(user_id, user):
        return (
            "✦ <b>У тебя уже есть бессрочный Daruv Plus</b>\n\n"
            "Все функции открыты. Продлевать подписку не нужно.",
            InlineKeyboardMarkup(inline_keyboard=[
                [styled_btn("Мои платежи", callback_data="payment:history")],
                [styled_btn("Главное меню", callback_data="menu")],
            ]),
        )

    balance = user["balance"] if user else 0
    active = bool(user and user["plus_until"] > int(time.time()))
    duration = "Бессрочный доступ после оплаты."
    if plan_key != "unlimited":
        duration = ("Срок добавится к оставшемуся времени Plus." if active
                    else "Срок начнётся после оплаты.")
    text = (
        f"✦ <b>{plan['title']} · {price} ★</b>\n\n"
        f"{duration} Разовый платёж без автопродления.\n\n"
        f"Баланс Daruv · <b>{balance} ★</b>\n"
    )
    if offer:
        text += f"Скидка {offer['base']-price} ★ до {retention.deadline(offer['expires'])}.\n\n"
    # Telegram generates a different CallbackQuery.id on each tap. Only
    # opening a fresh checkout creates a new purchase identifier.
    quote = f"{plan_key}:{price}:{user_id}:{secrets.token_urlsafe(9)}"
    rows = [[styled_btn(f"Telegram Stars · {price} ★", style="primary", callback_data=f"pay:stars:{quote}")]]
    if balance >= price:
        text += f"После списания с баланса останется <b>{balance - price} ★</b>."
        rows.append([styled_btn(f"Списать с баланса · {price} ★", style="success", callback_data=f"pay:bal:{quote}")])
    else:
        text += f"Для оплаты с баланса не хватает <b>{price - balance} ★</b>."
        rows.append([styled_btn("Пополнить баланс", callback_data="topup")])
    rows.append([styled_btn("Назад к тарифам", callback_data="shop")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _checkout_details(data: str, user_id: int, method: str) -> tuple[str, int, str] | None:
    parts = (data or "").split(":")
    if len(parts) != 6 or parts[:2] != ["pay", method]:
        return None
    plan_key, raw_price, owner, nonce = parts[2:]
    price = _payment_number(raw_price, MAX_PLAN_STARS)
    if (plan_key not in SHOP_PLANS or price is None or owner != str(user_id)
            or not re.fullmatch(r"[A-Za-z0-9_-]{12}", nonce)):
        return None
    return plan_key, price, f"{user_id}:{nonce}"


# ============================================================================
# РОУТЕРЫ
# ============================================================================

router = Router()


async def note_private_action(handler, event, data):
    """Update the return clock only for the owner and let a new command leave the private draft editor."""
    msg = event if isinstance(event, Message) else getattr(event, "message", None)
    chat, user = getattr(msg, "chat", None), getattr(event, "from_user", None)
    if user and chat and chat.type == "private" and chat.id == user.id and not user.is_bot:
        if (isinstance(event, Message) and data.get("raw_state") in (DraftStates.text.state, PreferenceStates.reply.state)
                and (event.text or "").lstrip().startswith((".", "/"))):
            await data["state"].clear()
            data["raw_state"] = None
        if user.id != ADMIN_ID and not is_maintenance_blocked(user.id) and not getattr(msg,"successful_payment",None):
            retention.visit(db.conn, user.id, db.get_plan_price("30d"), present=False)
    return await handler(event, data)


async def require_onboarding(handler, event, data):
    """Cover saved keyboards and direct commands as well as /start."""
    if isinstance(event, CallbackQuery):
        # cb_inline_unmute separately verifies the owner, connection, exact card and revision.
        if (event.data or "").startswith("unmute:") and getattr(event.message, "business_connection_id", None):
            return await handler(event, data)
        # Forwarded menus or an inline copy must never expose someone's account in a group.
        chat = getattr(event.message, "chat", None)
        if not chat or chat.type != "private" or chat.id != event.from_user.id:
            await event.answer("Открой эту кнопку в личном чате с Daruv.", show_alert=True)
            return
    if isinstance(event, Message):
        if event.chat.type != "private" or event.successful_payment or not event.from_user:
            return await handler(event, data)
        command = (event.text or "").partition(" ")[0].partition("@")[0]
        if command == "/paysupport" or (
            data.get("raw_state") in (SupportStates.waiting_payment_issue.state, SupportStates.waiting_user_message.state) and not command.startswith("/")
        ):
            return await handler(event, data)
        if data.get("raw_state") == DraftStates.text.state:
            return await handler(event, data)
        if command in ("/version", "/demo", "/privacy", "/start", "/help", "/commands", "/connect", "/partner", "/partners", "/reminders", ".reminders", ".напоминания"):
            return await handler(event, data)
    elif event.data in ("widget:split", "guide:connect", "cmds", "payment:history", "payment:contact", "support:start", "guide:privacy", "guide:help") or (event.data or "").startswith(("hello:", "demo:", "tools:", "cmds:", "rules:", "feedback:", "sub:check:", "awards:", "newcomers:vote", "data:", "reminders:")) or event.data == "sub:check":
        return await handler(event, data)
    u = event.from_user
    if has_onboarding_access(u.id):
        return await handler(event, data)
    callback = event if isinstance(event, CallbackQuery) else None
    if is_maintenance_blocked(u.id):
        await event.answer("Обновляю Daruv. Попробуй чуть позже.")
        return
    db.upsert_user(u.id, u.username, u.full_name)
    ok, missing = await check_user_subscriptions(data["bot"], u.id)
    if not ok:
        if callback:
            await callback.answer()
        if ((callback and (event.data or "").startswith(("shop", "plan:", "pay:")))
                or getattr(data.get("command"), "command", None) == "plus"):
            entry = "shop"
        elif callback and callback.data == "profile":
            entry = "profile"
        elif not callback and (event.text or "").lstrip().startswith("."):
            # Never keep the original message or its arguments between updates.
            entry = "retry"
        else:
            entry = "home"
        text, kb, photo = build_sub_gate_screen(missing, entry)
        await render_screen(data["bot"], u.id, text, kb, photo_id=photo, callback=callback)
        acquisition.mark(db.conn, u.id, "gate")
        return
    db.set_setting(access_key(u.id), "1")
    prefs.record(db.conn, u.id, "onboarding")
    acquisition.mark(db.conn, u.id, "passed")
    await process_verified_referral(data["bot"], u.id)
    await maybe_activate_trial(data["bot"], u.id)
    # This first action already passed the check. Resume the intended command.
    token = _verified_for_update.set(u.id)
    try:
        return await handler(event, data)
    finally:
        _verified_for_update.reset(token)


router.message.outer_middleware(note_private_action)
router.callback_query.outer_middleware(note_private_action)
router.callback_query.middleware(require_onboarding)
router.message.middleware(require_onboarding)


@router.message(Command("version"), F.chat.type == "private")
async def cmd_version(message: Message) -> None:
    """Identify the running bot without requesting access or enrolling the caller."""
    rows = miniapp_row("Сверить версию Mini App", "me")
    text = f"<b>Daruv v{miniappdaruv.VERSION}</b>\n{CHAT_BUILD}\n\nПопробовать диалог — /demo."
    if rows:
        text += "\nВнизу профиля Mini App должен стоять тот же номер."
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)



# ----------------------------------------------------------------------------
# 0. ЭКСТРЕННЫЕ АДМИН-КОМАНДЫ (ВСЕГДА РАБОТАЮТ НАПРЯМУЮ)
# ----------------------------------------------------------------------------

@router.message(Command("admin"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_admin(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    text, kb = build_admin_home()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None)


@router.message(Command("tt"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_quick_tiktok(message: Message, bot: Bot, state: FSMContext) -> None:
    """Быстрый вход в TikTok-студию даже если кнопка Админ меню скрыта в кадре."""
    await state.clear()
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None)


@router.message(Command("reset"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_reset(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    cancelled = 0
    for key, task in list(ACTIVE_FX_TASKS.items()):
        if not task.done():
            task.cancel()
            cancelled += 1
        ACTIVE_FX_TASKS.pop(key, None)
    await message.answer(
        f"✓ <b>Экстренный сброс выполнен.</b>\n"
        f"○ Состояния FSM очищены\n"
        f"○ Остановлено эффектов: <b>{cancelled}</b>"
    )


@router.message(Command("stopall"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_stopall(message: Message) -> None:
    cancelled = 0
    for key, task in list(ACTIVE_FX_TASKS.items()):
        if not task.done():
            task.cancel()
            cancelled += 1
        ACTIVE_FX_TASKS.pop(key, None)
    await message.answer(f"✓ <b>Остановлено эффектов:</b> {cancelled}")


@router.message(Command("maintenance"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_maintenance(message: Message) -> None:
    enabled = db.toggle_bool_setting("maintenance_mode")
    state_str = "✓ ВКЛЮЧЁН (пользователи видят заглушку)" if enabled else "○ ВЫКЛЮЧЕН (бот открыт)"
    await message.answer(f"△ <b>Режим тех. работ:</b> {state_str}")


@router.message(Command("unmuteall"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_unmuteall(message: Message) -> None:
    cancel_mute_operations()
    count = db.clear_all_mutes()
    await message.answer(f"✓ <b>Снято всех активных мутов:</b> {count}")


@router.message(Command("giveplus"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_giveplus(message: Message, command: CommandObject, bot: Bot) -> None:
    args = (command.args or "").split()
    if (len(args) != 2 or not _payment_number(args[0], SQLITE_MAX_INT)
            or not re.fullmatch(r"-1|[0-9]{1,7}", args[1])):
        await message.answer("○ Формат: <code>/giveplus USER_ID ДНИ</code> (-1 = безлимит, 0 = снять)")
        return
    uid, days = int(args[0]), int(args[1])
    try:
        db.grant_plus(uid, days=days)
    except ValueError:
        await message.answer("Срок слишком большой. Укажи меньше дней или -1 для безлимита.")
        return
    with suppress(Exception):
        if days == -1:
            await bot.send_message(uid, "✦ <b>Тебе выдан Daruv Plus (Безлимит)!</b>")
        elif days > 0:
            await bot.send_message(uid, f"✦ <b>Тебе выдан Daruv Plus на {days} дн.!</b>")
        else:
            await bot.send_message(uid, "○ <b>Подписка Daruv Plus снята.</b>")
    await message.answer(f"✓ Plus обновлён для <code>{uid}</code> (days={days}).")


@router.message(Command("addbal"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_addbal(message: Message, command: CommandObject) -> None:
    args = (command.args or "").split()
    if (len(args) != 2 or not _payment_number(args[0], SQLITE_MAX_INT)
            or not re.fullmatch(r"-?[0-9]{1,19}", args[1])):
        await message.answer("○ Формат: <code>/addbal USER_ID СУММА</code> (можно отрицательную)")
        return
    uid, amount = int(args[0]), int(args[1])
    try:
        db.add_balance(uid, amount)
    except ValueError:
        await message.answer("Сумма слишком большая. Укажи меньше звёзд.")
        return
    u = db.get_user(uid)
    await message.answer(
        f"✓ Баланс <code>{uid}</code> изменён на <b>{amount:+} ★</b>. Текущий: <b>{u['balance']} ★</b>"
    )


@router.message(Command("backup"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_backup(message: Message) -> None:
    try:
        path = await asyncio.to_thread(create_database_backup_if_due, True)
        if not path:
            raise RuntimeError("Архив не создан")
        await message.answer_document(
            document=FSInputFile(path),
            caption="▧ Резервная копия Daruv: пользователи, подписки, настройки картинок и загруженные файлы. Сохрани архив отдельно от хостинга.",
        )
    except Exception:
        logger.exception("Не удалось создать резервную копию по запросу")
        await message.answer("✕ Не удалось создать копию. Проверь свободное место и доступность хранилища в логах.")


@router.message(Command("help_admin"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_help(message: Message) -> None:
    await message.answer(
        "△ <b>Экстренные команды администратора</b>\n"
        "───────────────\n"
        "<code>/admin</code> — открыть админ-панель\n"
        "<code>/tt</code> — настройки записи экрана\n"
        "<code>/reset</code> — сбросить FSM и остановить эффекты\n"
        "<code>/stopall</code> — остановить все эффекты\n"
        "<code>/maintenance</code> — вкл/выкл тех. работы\n"
        "<code>/unmuteall</code> — снять все муты в базе\n"
        "<code>/giveplus ID ДНИ</code> — выдать/снять Plus (-1 / 0 / N)\n"
        "<code>/addbal ID СУММА</code> — изменить баланс пользователя\n"
        "<code>/backup</code> — скачать резервную копию данных"
    )


# ----------------------------------------------------------------------------
# 1. ПОДКЛЮЧЕНИЕ АВТОМАТИЗАЦИИ ЧАТОВ (TELEGRAM BUSINESS CONNECTION)
# ----------------------------------------------------------------------------

@router.business_connection()
async def on_business_connection(event: BusinessConnection, bot: Bot) -> None:
    """
    Срабатывает мгновенно, когда пользователь подключает или отключает
    @daruv_bot в Настройки -> Автоматизация чатов / Telegram Business.
    """
    user = event.user
    db.upsert_user(user.id, user.username, user.full_name)
    if not db.set_connection(user.id, event.id, event.is_enabled):
        return
    cancel_mute_operations(user.id)
    for key, task in list(ACTIVE_FX_TASKS.items()):
        if key[0] == user.id:
            task.cancel()
    for key, item in list(ANTIMUTE_CACHE.items()):
        if item["owner_id"] == user.id:
            ANTIMUTE_CACHE.pop(key, None)

    if event.is_enabled:
        prefs.record(db.conn, user.id, "connected")
        acquisition.mark(db.conn,user.id,"connected")
        if user.id != ADMIN_ID:
            retention.visit(db.conn,user.id,db.get_plan_price("30d"), present=False)
        if not await ensure_business_access(bot, user.id) or not db.get_user_by_connection(event.id):
            return
        await maybe_activate_trial(bot, user.id)
        await process_verified_referral(bot, user.id)
        logger.info("Подключён аккаунт %s (@%s)", user.id, user.username)
        text, kb, photo_id = build_main_menu(user.id)
        await render_screen(
            bot=bot,
            user_id=user.id,
            text=f"🎉 <b>Всё готово!</b>\n{text}",
            reply_markup=kb,
            photo_id=photo_id,
        )
    else:
        logger.info("Отключён аккаунт %s (@%s)", user.id, user.username)
        text, kb, photo_id = build_onboarding_screen(user.id)
        await render_screen(
            bot=bot,
            user_id=user.id,
            text=f"○ <b>Подключение остановлено.</b>\n\n{text}",
            reply_markup=kb,
            photo_id=photo_id,
        )
        acquisition.mark(db.conn, user.id, "shown")


# ----------------------------------------------------------------------------
# 2. КОМАНДА /start, ПРОВЕРКА ПОДПИСКИ, РЕФЕРАЛЫ И ГЛАВНОЕ МЕНЮ
# ----------------------------------------------------------------------------


def newcomer_keyboard() -> InlineKeyboardMarkup | None:
    rows = []
    for resource in get_required_resources():
        if resource.get("url"):
            label = "Подписаться на канал" if resource["kind"] == "channel" else "Вступить в чат"
            rows.append([styled_btn(label, url=resource["url"])])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def newcomer_resources():
    resources = get_required_resources()
    if {r["kind"] for r in resources} != {"channel", "chat"} or not all(r.get("url") for r in resources):
        return []
    return resources


async def newcomer_subscription(bot: Bot, resources, user_id: int) -> bool | None:
    try:
        queries = [
            bot.get_chat_member(chat_id=int(raw) if raw.lstrip("-").isdigit() else raw, user_id=user_id)
            for raw in (str(res["chat_id"]) for res in resources)
        ]
        people = await asyncio.wait_for(asyncio.gather(*queries), timeout=5)
        states = [member_status(person) for person in people]
        return all(states) if None not in states else None
    except (TimeoutError, TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError,
            TelegramRetryAfter, TelegramServerError):
        return None


@router.message(Command("newcomers_on", "newcomers_off", "newcomers_status"),
                F.chat.type.in_({"group","supergroup"}))
async def cmd_group_newcomers(message: Message, command: CommandObject, bot: Bot) -> None:
    if not message.from_user or message.sender_chat or is_maintenance_blocked(message.from_user.id):
        return
    chat_id = message.chat.id
    try:
        admin = await bot.get_chat_member(chat_id=chat_id, user_id=message.from_user.id)
        if admin.status not in {"creator","administrator"}:
            return
        if command.command == "newcomers_off":
            newcomers.disable(chat_id)
            await message.reply("Проверка новичков выключена.")
            return
        if command.command == "newcomers_status":
            window = newcomers.window(chat_id)
            if window:
                left = max(1, (window[1]-int(time.time())+59)//60)
                await message.reply(f"Проверка включена. Осталось {left} мин. Рекламный пост не нужен.")
            else:
                await message.reply(f"Проверка выключена. Включить: /newcomers_on@{BOT_USERNAME}.")
            return
        hours = 12
        if command.args:
            parsed_hours = re.fullmatch(r"([0-9]{1,2})h?",command.args.strip().lower())
            if not parsed_hours or not 1 <= int(parsed_hours[1]) <= 90:
                await message.reply(f"Срок от 1 до 90 часов. Пример: /newcomers_on@{BOT_USERNAME} 12")
                return
            hours = int(parsed_hours[1])
        permissions = await bot.get_chat_member(chat_id=chat_id,user_id=bot.id)
        if permissions.status != "creator" and not (
            permissions.status == "administrator" and getattr(permissions,"can_delete_messages",False)
        ):
            await message.reply("Добавь Daruv в админы этой группы с правом «Удаление сообщений».")
            return
        resources = newcomer_resources()
        if not resources:
            await message.reply("В настройках Daruv нужны обязательные канал и чат со ссылками.")
            return
        for resource in resources:
            allowed, _ = await check_bot_resource_access(bot,str(resource["chat_id"]))
            if not allowed:
                await message.reply("Не включено: Daruv не может проверять подписку на настроенный канал или чат.")
                return
        newcomers.enable(chat_id,hours)
        await message.reply(
            f"Проверка новичков включена на {hours} ч. Новичкам нужно подписаться на канал, "
            "вступить в чат, затем можно писать. Старых участников не трогаем."
        )
    except (TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        return


@router.chat_member(F.chat.type.in_({"group","supergroup"}))
async def on_daruv_group_member(event) -> None:
    previous, current = event.old_chat_member,event.new_chat_member
    if not current.user.is_bot and member_status(previous) is False and member_status(current) is True:
        newcomers.joined(event.chat.id,current.user.id,int(event.date.timestamp()))


@router.message(F.chat.type.in_({"group","supergroup"}), F.new_chat_members)
async def on_daruv_group_join(message: Message) -> None:
    for person in message.new_chat_members:
        if not person.is_bot:
            newcomers.joined(message.chat.id,person.id,int(message.date.timestamp()))


@router.message(F.chat.type.in_({"group","supergroup"}),
                F.content_type.in_({"text","photo","video","animation","audio","document","sticker",
                                    "voice","video_note","contact","location","venue","dice","poll","game"}))
async def moderate_daruv_newcomer(message: Message, bot: Bot) -> None:
    actor, chat = message.from_user, message.chat.id
    if not actor or actor.is_bot or message.sender_chat or is_maintenance_blocked(actor.id):
        return
    at = int(message.date.timestamp())
    if not newcomers.pending(chat,actor.id,at):
        return
    resources = newcomer_resources()
    if not resources:
        return
    try:
        role = await bot.get_chat_member(chat_id=chat,user_id=actor.id)
        if role.status != "member":
            return
        subscription = await newcomer_subscription(bot,resources,actor.id)
        decision = newcomers.decide(chat,actor.id,at,subscription)
        if not decision.delete:
            return
        await message.delete()
        if decision.notify:
            name = "@"+actor.username if actor.username else actor.first_name
            mention = f'<a href="tg://user?id={actor.id}">{html.escape(name)}</a>'
            link = f"https://t.me/{BOT_USERNAME}?start=group_newcomer"
            await bot.send_message(
                chat, f"{mention}, для начала зайди в Daruv по кнопке ниже. Подпишись на канал, "
                "вступи в чат. Как сделаешь, можешь сразу писать сюда.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[styled_btn("Открыть Daruv",url=link)]]),
            )
            newcomers.mark_notified(chat,actor.id)
    except (TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        return


def partner_buttons():
    if not MINIAPP_URL.startswith("https://"):
        return []
    base = MINIAPP_URL.rstrip("/") + "/partners"
    return [[styled_btn("Партнёрка",web_app=WebAppInfo(url=base)),
             styled_btn("Правила",web_app=WebAppInfo(url=base+"?rules"))]]


@router.message(Command("partner", "partners"), F.chat.type == "private")
async def partner_menu(message: Message):
    u = message.from_user
    if is_maintenance_blocked(u.id):
        return await message.answer("Идут технические работы. Попробуй позже.")
    db.upsert_user(u.id,u.username,u.full_name)
    balance=partners.account(db.conn,u.id)
    with db.conn:
        author_url=partners.link(db.conn,u.id)
    value=balance['available']
    held=balance['held']
    rows=partner_buttons()
    rows.append([styled_btn("Скопировать ссылку",copy_text=CopyTextButton(text=author_url)),
                 styled_btn("Поддержка",callback_data="support:start")])
    await message.answer(
        "<b>Партнёрка Daruv</b>\n\n"
        "Сними видео с #daruv_bot, добавь свою ссылку из кабинета в профиль. "
        "В середине каждой минуты вставь баннер на 6 секунд с озвучкой без зелёного фона.\n\n"
        "<b>5 ₽ за 1 000 просмотров</b> после проверки · вывод от 50 ₽.\n"
        f"Бюджет всех авторов — 200 ₽ в неделю. Осталось {balance['remaining']:,} просмотров. Сброс в пн 00:00 МСК. Сверх остатка оплата не начисляется.\n"
        f"Доступно {value//100},{value%100:02d} ₽ · в заявке {held//100},{held%100:02d} ₽\n\n"
        + ("Статистика авторов, ролики и выплаты во вкладке «Проверка»." if u.id==ADMIN_ID else
           "Открой кабинет, чтобы добавить видео и отслеживать заявки."),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.inline_query()
async def inline_tools(query: InlineQuery) -> None:
    """Reply with private previews; no access to the destination chat is requested."""
    uid = query.from_user.id
    if is_maintenance_blocked(uid):
        await query.answer([], cache_time=5, is_personal=True)
        return
    if not has_onboarding_access(uid) and get_required_resources():
        await query.answer([], cache_time=1, is_personal=True,
                           button=InlineQueryResultsButton(text="Открыть доступ к Daruv", start_parameter="inline"))
        return
    try:
        results = daruv_inline.suggestions(query.query, public_url=MINIAPP_URL)
        await query.answer(results, cache_time=0, is_personal=True,
                           button=InlineQueryResultsButton(
                               text="Как пользоваться Daruv" if results else "Команда не подошла · посмотреть примеры",
                               start_parameter="inline"))
    except (TelegramBadRequest, TelegramRetryAfter):
        # Telegram drops stale queries while the user is typing.
        return
    if results and query.query.strip():
        _note_owner_activity(uid)


@router.chosen_inline_result()
async def inline_chosen(chosen: ChosenInlineResult) -> None:
    """Only explicit choices count as use. Telegram must have inline feedback enabled."""
    uid = chosen.from_user.id
    if not chosen.from_user.is_bot and db.get_user(uid) and not is_maintenance_blocked(uid):
        _tool_used(uid)


async def setup_telegram(bot: Bot, me) -> None:
    """Only update public UI metadata once deployed with an actual token."""
    global INLINE_ACTIVE, GUEST_ACTIVE
    INLINE_ACTIVE = bool(getattr(me, "supports_inline_queries", False))
    if not INLINE_ACTIVE and os.getenv("DARUV_INLINE", "1") == "1" and hasattr(bot, "set_my_settings"):
        try:
            INLINE_ACTIVE = bool(await bot.set_my_settings(
                supports_inline_queries=True,
                inline_query_placeholder="Попробуй .quiz или .split 1500 4 10",
            ))
        except Exception as exc:
            logger.warning("Inline-режим недоступен (%s). Его можно включить через BotFather.", type(exc).__name__)
    GUEST_ACTIVE = bool(getattr(me, "supports_guest_queries", False))
    if not GUEST_ACTIVE and os.getenv("DARUV_GUEST", "1") == "1" and hasattr(bot, "set_my_settings"):
        try:
            GUEST_ACTIVE = bool(await bot.set_my_settings(supports_guest_queries=True))
        except Exception as exc:
            logger.info("Нет гостевого режима (%s). Доступны личные команды.", type(exc).__name__)
    if (not getattr(me, "can_connect_to_business", False)
            and os.getenv("DARUV_BUSINESS", "1") == "1" and hasattr(bot, "set_my_settings")):
        try:
            await bot.set_my_settings(can_connect_to_business=True)
        except Exception as exc:
            logger.warning("Включи подключение к аккаунтам в BotFather (%s)", type(exc).__name__)
    if os.getenv("DARUV_PROFILE_TEXT", "1") == "1":
        # No calls to setMyProfilePhoto. Preserve the owner's avatar.
        try:
            await bot.set_my_description(description=(
                "Саша пишет «Я уже у входа. Ты где? 👀»\n\n"
                "Нажми «Старт», выбери стиль ответа или попробуй свою фразу. "
                "Первый пример видишь только ты. Подключать чаты не нужно.\n\n"
                "В своих чатах можно настроить автоответ и оформление сообщений."
            ))
            await bot.set_my_short_description(short_description=(
                "Примерь стиль на своей фразе, включи автоответ или отправь объятия. Попробуй на примере в личке."
            ))
        except Exception as exc:
            logger.warning("Не удалось обновить описание Daruv (%s)", type(exc).__name__)


PRIVATE_COMMANDS = daruv_catalog.PRIVATE_COMMANDS


def demo_screen(name: str, *, home: str = "menu") -> tuple[str, InlineKeyboardMarkup]:
    examples = {
        "split": ("🍕 Ужин с друзьями", ".split 1500 4 10",
                  "Счёт 1 500, вас четверо, чаевые 10%.",
                  "По <b>412,50</b> с человека. Всего 1 650."),
        "layout": ("⌨️ Забыл переключить язык?", ".layout Ghbdtn!",
                   "Вставь текст после команды. Можно просто ответить на сообщение словом .layout.",
                   "<b>Привет!</b>"),
        "quiz": ("🎲 Угадай пословицу", ".quiz эмодзи",
                 "Открывай ответ нажатием на спойлер. Новая команда — новая загадка.",
                 "🐺 😨 🌲 🚫\n<tg-spoiler>Волков бояться — в лес не ходить.</tg-spoiler>"),
        "debt": ("💸 Кто кому должен?", ".debt Аня 900 | Лев 450 | Лиза 0",
                 "Укажи, сколько потратил каждый. Разделяй друзей знаком |.",
                 "Каждый платит по <b>450</b>. Лиза переводит Ане 450."),
    }
    title, code, hint, result = examples.get(name, examples["split"])
    text = (f"<b>{title}</b>\n\n{hint}\n\n<code>{code}</code>\n"
            f"<blockquote>{result}</blockquote>\n\nЭтот пример видишь только ты. Измени его и отправь сюда после /start.")
    next_name = {"split":"debt","debt":"layout","layout":"quiz","quiz":"split"}.get(name, "split")
    rows = [
        [styled_btn("Скопировать пример", style="primary", copy_text=CopyTextButton(text=code))],
        [styled_btn("Следующий пример ›", callback_data="demo:"+next_name)],
        [styled_btn("К командам", callback_data="cmds"), styled_btn("‹ К началу", callback_data=home)],
    ]
    if name == "split":
        rows.insert(0, [styled_btn("Посчитать свой счёт", style="success", callback_data="widget:split")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.guest_message()
async def guest_tools(message: Message, bot: Bot) -> None:
    """A single direct answer to a Telegram Guest Mode summon."""
    caller = message.from_user
    if (not message.guest_query_id or not caller or caller.is_bot or not message.text
            or message.has_protected_content or is_maintenance_blocked(caller.id)
            or not _pk_cooldown(("guest", caller.id), 1.5)):
        return
    allowed = has_onboarding_access(caller.id) or not get_required_resources()
    result, used = daruv_guest.response(message.text, BOT_USERNAME, can_use=allowed)
    try:
        await bot.answer_guest_query(guest_query_id=message.guest_query_id, result=result)
    except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter):
        # A summon can only be answered once. Never fall back to sending a message to another chat.
        return
    if used and db.get_user(caller.id):
        _tool_used(caller.id)
    else:
        _note_owner_activity(caller.id)


async def send_split_widget(bot: Bot, uid: int) -> None:
    example = ".split 1500 4 10"
    help_text = "Введи свой счёт кнопками. Если виджет не виден, отправь <code>" + example + "</code>."
    if hasattr(bot, "send_widget") and os.getenv("DARUV_WIDGETS", "1") == "1":
        try:
            await bot.send_widget(chat_id=uid, html=miniappdaruv.SPLIT_WIDGET_HTML,
                                  caption=help_text, allow_queries=False)
            prefs.record(db.conn, uid, "widget")
            return
        except TelegramBadRequest:
            pass
    text, kb = demo_screen("split", home=_home_action(uid))
    await bot.send_message(uid, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb.inline_keyboard[1:]))


@router.message(Command("split"), F.chat.type == "private")
async def split_widget(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if is_maintenance_blocked(message.from_user.id):
        await message.answer("Обновляю Daruv. Попробуй позже.")
        return
    await send_split_widget(bot, message.from_user.id)


@router.callback_query(F.data == "widget:split", F.message.chat.type == "private")
async def split_widget_button(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    uid = callback.from_user.id
    if is_maintenance_blocked(uid) or not _pk_cooldown(("widget", uid), 2):
        await callback.answer("Подожди немного")
        return
    await callback.answer()
    await send_split_widget(bot, uid)


def guide_screen(uid: int, key: str) -> tuple[str, InlineKeyboardMarkup]:
    if key == "connect":
        return connection_guide(uid)
    if key == "invite":
        prefs.record(db.conn, uid, "invite")
        link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
        count = db.count_verified_referrals(uid)
        share = "Попробуй разные ответы на «Ты где?». В Daruv есть .debt, игры и неделя Plus при первом подключении."
        text = (f"🎁 <b>День Plus за друга</b>\n\n"
                "Друг впервые открывает бота по твоей ссылке, проходит проверку подписок и подключает чат. "
                "Получишь 24 часа Plus. Сроки складываются.\n\n"
                f"Засчитано друзей — <b>{count}</b>\n<code>{link}</code>")
        rows = [[styled_btn("Поделиться в Telegram", style="primary",
                            url="https://t.me/share/url?" + urlencode({"url": link, "text": share}))],
                [styled_btn("Скопировать ссылку", copy_text=CopyTextButton(text=link))]]
    elif key == "privacy":
        enabled = prefs.history_enabled(db.conn, uid)
        text = RULES_TEXT + ("\n\n<b>Запись включена</b>" if enabled else "\n\n<b>Запись на паузе</b>")
        rows = [
            [styled_btn("Приостановить запись" if enabled else "Возобновить запись",
                        callback_data="data:pause" if enabled else "data:resume")],
            [styled_btn("Очистить историю…", callback_data="data:clear")],
            [_action("Отключить напоминание" if retention.subscribed(db.conn,uid) else "Напоминание о скидке",
                     "off" if retention.subscribed(db.conn,uid) else "reminder")],
            [styled_btn("Обратиться в поддержку", callback_data="support:start")],
        ]
    else:
        text = (
            "<b>Как пользоваться Daruv</b>\n\n"
            "<b>В этом чате</b> попробуй <code>.quiz</code> или <code>.layout Ghbdtn!</code>. "
            "Нажми на пример и отправь его мне.\n\n"
            "<b>В переписке</b> подключи Daruv к выбранному чату. Пиши с точкой. "
            "Команда исчезнет, если у бота есть право удалять твои сообщения. Результат увидит собеседник.\n\n"
            "<b>Голосовые</b> — ответь на голосовое командой <code>.stt</code> с Plus. "
            "Для перевода выбери сообщение и напиши <code>.tr ru</code>.\n\n"
            "<b>Не сработало?</b> Проверь выбранный чат, право на ответы и разрешения Telegram. "
            "Бот может отвечать в личных чатах, где за последние 24 часа собеседник писал тебе."
        )
        rows = [
            [styled_btn("Попробовать", callback_data="demo:layout"), styled_btn("Команды", callback_data="cmds")],
            [styled_btn("Подключение", callback_data="guide:connect"), styled_btn("Поддержка", callback_data="support:start")],
            [styled_btn("Данные и доступ", callback_data="guide:privacy")],
        ]
    rows.append([styled_btn("‹ К началу", callback_data=_home_action(uid))])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _record_result(uid: int):
    # Telegram accepted the preview. It is not proof of a read or a real command.
    prefs.record(db.conn, uid, "demo")
    if not acquisition.mark(db.conn, uid, "result"):
        acquisition.mark(db.conn, uid, "second")


def _note_owner_activity(uid: int):
    """Activity on a tool never starts the discount window by itself."""
    if uid != ADMIN_ID:
        retention.visit(db.conn, uid, db.get_plan_price(retention.PLAN), present=False)


def _tool_used(uid: int):
    prefs.record(db.conn, uid, "used_tool")
    acquisition.mark(db.conn, uid, "real")
    retention.used_after_return(db.conn, uid)
    _note_owner_activity(uid)


DRAFT_PROMPT = (
    "<b>Какую фразу примерим?</b>\n\nПришли одну реплику до 120 знаков. Например, «Я скучаю, давай встретимся». "
    "Покажу варианты здесь. Никому их не перешлю.\n\nНе отправляй личные данные и коды."
)


def _draft_choices():
    return InlineKeyboardMarkup(inline_keyboard=[[_action("Назад к диалогу", "start")]])


@router.message(DraftStates.text, F.chat.type == "private", ~F.successful_payment,
                ~F.text.startswith("/"), ~F.text.startswith("."))
async def preview_own_text(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    if is_maintenance_blocked(uid):
        await state.clear()
        return
    variants = welcome.variants(message.text or "")
    if not variants:
        await message.answer("Подойдёт обычная фраза до 120 знаков. Попробуй «Я уже у двери!». "
                             "Телефоны, коды и ссылки не нужны.", reply_markup=_draft_choices())
        return
    await state.clear()
    text = "<b>Твоя фраза в разных стилях</b>\n\n" + "\n\n".join(
        f"<b>{title}</b>\n<code>{html.escape(value)}</code>" for title,value in variants)
    rows = [[_copy("Копировать · "+title, value)] for title,value in variants]
    rows.append([_action("Ещё одна фраза", "write")])
    rows.extend(_next_step(uid))
    # Do not place the user's draft in callback_data, analytics or any DB.
    await message.answer(text+"\n\n<i>Только для тебя. Стиль чатов не менялся.</i>",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                         disable_web_page_preview=True)
    _record_result(uid)


@router.callback_query(F.data.startswith("hello:"))
async def first_conversation(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    user = callback.from_user
    uid = user.id
    action, _, key = callback.data[6:].partition(":")
    if is_maintenance_blocked(uid) and action!="off":
        await callback.answer("Идёт обновление. Попробуй позже.")
        return
    await callback.answer()
    await state.clear()
    db.upsert_user(uid, user.username, user.full_name)
    delivered = False
    if action=="pick" and key in {*welcome.TITLES, "split", "media", "history", "quiz", "hug"}:
        acquisition.mark(db.conn,uid,"reply")
        if key=="hug":
            text = "Я рядом ♡\n\nСкопируй <code>.обнять Я рядом</code> или напиши свою подпись."
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [_copy("Скопировать команду", ".обнять Я рядом")], *_next_step(uid)])
            if _pk_cooldown(("preview_hug",uid),4) and await _send_hug(bot,uid,text,{"reply_markup":kb}):
                _record_result(uid)
                return
            text = "ʕっ•ᴥ•ʔっ " + text
        else:
            text,kb = _result_card(uid,key)
        delivered = True
    elif action=="write":
        acquisition.mark(db.conn,uid,"reply")
        text, kb = DRAFT_PROMPT, _draft_choices()
    elif action == "more":
        text, kb = _try_more(uid, key)
    elif action == "examples":
        text, kb = _preview_examples(key)
    elif action == "account":
        text, kb = _preview_account(uid, key)
    elif action=="feedback":
        text = "<b>Что мешает начать?</b>\n\nМожно пропустить. Если выберешь причину, она попадёт в общую статистику."
        rows = [[_action(label, "reason:"+name)] for name,(label,_) in welcome.FEEDBACK.items()]
        rows.append([_action("Пропустить","start")])
        kb = InlineKeyboardMarkup(inline_keyboard=rows)
    elif action=="reason" and key in welcome.FEEDBACK:
        acquisition.mark(db.conn,uid,"feedback_"+key)
        text = welcome.FEEDBACK[key][1]
        rows = []
        if key=="setup":
            rows.append([styled_btn("Показать шаги",callback_data="guide:connect")])
        if key=="privacy":
            rows.append([styled_btn("Управление данными",callback_data="guide:privacy")])
        if key in {"later","value"} and uid!=ADMIN_ID:
            rows.append([_action("Напомнить позже", "reminder")])
        rows.extend([[_action("Своя фраза","write"),_action("К диалогу","start")],
                     [styled_btn("Обратиться в поддержку",callback_data="support:start")]])
        kb = InlineKeyboardMarkup(inline_keyboard=rows)
    elif action in {"reminder", "on", "off"}:
        if action in {"on", "off"} and uid!=ADMIN_ID:
            retention.opt_in(db.conn,uid,action=="on")
        if action=="off":
            text = "Напоминание отключено. Открыть пример в любое время можно через /demo."
            kb = _draft_choices()
        else:
            text,kb = _offer_settings(uid)
    else:
        text, kb = _opening(uid, key if action == "start" and key in welcome.AD_LINKS else "chat")
    changed = await render_screen(bot,uid,text,kb,callback=callback)
    if changed is False:
        return
    if action == "write":
        await state.set_state(DraftStates.text)
    if delivered:
        _record_result(uid)
    elif action == "start":
        acquisition.mark(db.conn, uid, "shown")


@router.message(Command("help", "commands", "connect", "privacy", "demo", "invite", "plus"), F.chat.type == "private")
async def quick_action(message: Message, command: CommandObject, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    u = message.from_user
    if is_maintenance_blocked(u.id):
        await message.answer("Обновляю Daruv. Загляни чуть позже.")
        return
    db.upsert_user(u.id, u.username, u.full_name)
    key = command.command
    if key == "demo":
        text, kb = _opening(u.id)
    elif key == "commands":
        text, kb = build_commands_hub(command.args or "", home=_home_action(u.id))
    elif key == "plus":
        await continue_onboarding(bot, u.id, "shop")
        return
    else:
        text, kb = guide_screen(u.id, key)
    await render_screen(bot, u.id, text, kb)
    if key == "demo":
        acquisition.mark(db.conn,u.id,"shown")
    if key == "connect":
        acquisition.mark(db.conn,u.id,"guide")


@router.callback_query(F.data.startswith(("demo:", "guide:", "tools:")), F.message.chat.type == "private")
async def quick_callback(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    uid = callback.from_user.id
    if is_maintenance_blocked(uid):
        await callback.answer("Обновляю Daruv. Загляни чуть позже.", show_alert=True)
        return
    await callback.answer()
    await state.clear()
    kind, key, *tail = callback.data.split(":")
    if kind == "demo":
        prefs.record(db.conn, uid, "demo")
        text, kb = demo_screen(key, home=_home_action(uid))
    elif kind == "tools" and key in TOOL_SECTIONS and tail and tail[0].isdigit():
        text, kb = tools_page(key, int(tail[0]))
    else:
        text, kb = guide_screen(uid, key)
    await render_screen(bot, uid, text, kb, callback=callback)
    if key == "connect":
        acquisition.mark(db.conn,uid,"guide")


async def send_reminder_screen(bot: Bot, uid: int, cmd: str, arg: str = "", callback=None, page=0) -> None:
    rows = []
    if cmd == ".remind":
        try:
            job, at, created = reminders.create(db.conn, uid, arg, int(time.time()))
        except ValueError as exc:
            text = f"{html.escape(str(exc))}\n\n{reminders.HELP}"
        else:
            text = ("🔔 Напомню " if created else "Уже запланировано на ") + f"<b>{html.escape(reminders.label(at, arg))}</b>"
            rows.append([styled_btn("Отменить", callback_data=f"reminders:cancel:{job}")])
            _tool_used(uid)
        rows.append([styled_btn("Мои напоминания", callback_data="reminders:list")])
    else:
        jobs = reminders.upcoming(db.conn, uid)
        page = max(0, min(page, (len(jobs) - 1) // 5))
        text = reminders.HELP
        if jobs:
            text = f"<b>Мои напоминания · {len(jobs)}</b>\n"
            for n, (job, at, body) in enumerate(jobs[page*5:][:5], 1):
                text += f"\n{n}. <b>{reminders.label(at)}</b>\n{reminders.preview(body)}\n"
                rows.append([styled_btn(f"Отменить №{n}", callback_data=f"reminders:cancel:{job}:{page}")])
            nav = []
            if page:
                nav.append(styled_btn("‹ Назад", callback_data=f"reminders:list:{page-1}"))
            if (page+1)*5 < len(jobs):
                nav.append(styled_btn("Дальше ›", callback_data=f"reminders:list:{page+1}"))
            if nav:
                rows.append(nav)
            text += "\nДобавить ещё — <code>.remind 20m проверить пиццу</code>"
    rows.append([styled_btn("Все команды", callback_data="cmds")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if callback:
        await render_screen(bot, uid, text, kb, callback=callback)
    else:
        await bot.send_message(uid, text, reply_markup=kb, disable_web_page_preview=True)


@router.message(StateFilter(None), F.chat.type == "private",
                F.text.regexp(r"(?i)^(?:\.(?:remind|напомни|reminders|напоминания)|/remind(?:ers)?(?:@\w+)?)(?:\s|$)"))
async def personal_reminder(message: Message, bot: Bot) -> None:
    if is_maintenance_blocked(message.from_user.id):
        await message.answer("Идёт обновление. Попробуй позже.")
        return
    cmd, *args = message.text.split(maxsplit=1)
    await send_reminder_screen(bot, message.from_user.id, reminders.ALIASES.get(cmd.lower().partition("@")[0].replace("/", ".", 1), ".reminders"),
                               args[0] if args else "")


@router.callback_query(F.data.regexp(r"^reminders:(list(:[0-9])?|cancel:[0-9]{1,18}(:[0-9])?)$"), F.message.chat.type=="private")
async def cb_reminders(callback: CallbackQuery, bot: Bot) -> None:
    uid = callback.from_user.id
    _, action, *params = callback.data.split(":")
    notice = None
    if action == "cancel":
        notice = reminders.cancel_message(db.conn, uid, int(params.pop(0)))
    await callback.answer(notice)
    await send_reminder_screen(bot, uid, ".reminders", callback=callback, page=int(params[0]) if params else 0)


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(
    message: Message, command: CommandObject, bot: Bot, state: FSMContext
) -> None:
    await state.clear()
    u = message.from_user

    if is_maintenance_blocked(u.id):
        await message.answer(
            "△ <b>Технические работы</b>\n"
            "───────────────\n"
            "Бот временно обновляется. Попробуй зайти через пару минут."
        )
        return

    first_visit = db.get_user(u.id) is None
    db.upsert_user(u.id, u.username, u.full_name)

    prefs.record(db.conn,u.id,"start")
    # Обработка реферального параметра (/start ref_123456)
    arg = (command.args or "").strip()
    if u.id != ADMIN_ID and arg != "group_newcomer":
        if first_visit:
            acquisition.begin(db.conn, u.id, welcome.source(arg))
        retention.visit(db.conn,u.id,db.get_plan_price("30d"),create=True, present=False)
    partners.track(db.conn,u.id,arg,first_visit)
    if arg == "partner":
        return await partner_menu(message)
    if arg == "group_newcomer":
        await message.answer(
            "Подпишись на канал, вступи в чат. "
            "Потом просто вернись в группу и напиши. Дополнительной кнопки нет.",
            reply_markup=newcomer_keyboard(),
        )
        return
    if first_visit and arg.startswith("ref_"):
        ref_str = arg[4:]
        if re.fullmatch(r"[0-9]{1,16}", ref_str):
            db.set_referrer_if_new(u.id, int(ref_str))
    elif first_visit and re.fullmatch(r"[0-9]{1,16}", arg):
        db.set_referrer_if_new(u.id, int(arg))

    if arg == "draft":
        await render_screen(bot, u.id, DRAFT_PROMPT, _draft_choices())
        await state.set_state(DraftStates.text)
        acquisition.mark(db.conn, u.id, "shown")
        acquisition.mark(db.conn, u.id, "reply")
        return
    if arg == "return":
        text, kb = _offer_settings(u.id)
        return await render_screen(bot, u.id, text, kb)
    if arg in {"privacy", "connect"}:
        text, kb = guide_screen(u.id, arg)
        await render_screen(bot, u.id, text, kb)
        if arg == "connect":
            acquisition.mark(db.conn, u.id, "guide")
        return
    if arg == "support":
        await state.set_state(SupportStates.waiting_user_message)
        return await message.answer("Опиши проблему. Можешь приложить скриншот. Не отправляй пароли и токены. Для отмены нажми /start.")
    entry = arg if arg in {"shop", "invite", "inline", "commands", "access"} else "home"
    if arg.startswith("try_") and arg[4:] in SHARE_TITLES:
        entry = arg
    # No getChatMember, trial, channel or chat permission prompt before the first private reply.
    user_row = db.get_user(u.id)
    if (arg in welcome.AD_LINKS or (entry == "home" and not user_row["is_connected"] and u.id != ADMIN_ID)):
        if not get_required_resources() and not has_onboarding_access(u.id):
            db.set_setting(access_key(u.id), "1")
            prefs.record(db.conn, u.id, "onboarding")
        text,kb = _opening(u.id,arg if arg in welcome.AD_LINKS else "chat")
        await render_screen(bot, u.id, text, kb)
        acquisition.mark(db.conn,u.id,"shown")
        return
    await continue_onboarding(bot, u.id, entry)


async def continue_onboarding(
    bot: Bot, user_id: int, entry: str = "home",
    callback: CallbackQuery | None = None,
) -> None:
    if entry.startswith("try_") and entry[4:] in SHARE_TITLES:
        # Never put the sender's names, captions or amounts in a public link.
        tool = entry[4:]
        _, _, alias, about, examples, _ = next(r for r in TOOL_CATALOG if r[1].split()[0] == "." + tool)
        text = (f"<b>{SHARE_TITLES[tool]}</b>\n{html.escape(about)}\n\n"
                f"Скопируй пример, измени его и отправь мне.\n<code>{html.escape(examples[0])}</code>\n\n"
                f"Можно и по-русски — <code>{alias}</code>.")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            *miniapp_row("Попробовать в приложении", "lab_" + tool),
            [styled_btn("Скопировать пример", copy_text=CopyTextButton(text=examples[0]))],
            [styled_btn("Все команды", callback_data="cmds"), styled_btn("К началу", callback_data=_home_action(user_id))],
        ])
        prefs.record(db.conn, user_id, "opened_share")
        await render_screen(bot, user_id, text, kb, callback=callback)
        acquisition.mark(db.conn, user_id, "shown")
        return
    sub_ok, missing = await check_user_subscriptions(bot, user_id)
    if not sub_ok:
        text, kb, photo_id = build_sub_gate_screen(missing, entry)
        await render_screen(bot, user_id, text, kb, photo_id=photo_id, callback=callback)
        acquisition.mark(db.conn,user_id,"gate")
        return

    if not has_onboarding_access(user_id):
        db.set_setting(access_key(user_id), "1")
    prefs.record(db.conn,user_id,"onboarding")
    if get_required_resources():
        acquisition.mark(db.conn,user_id,"passed")
    await process_verified_referral(bot, user_id)
    await maybe_activate_trial(bot, user_id)

    if entry == "access":
        # Someone returning from a locked Mini App should land back in the app.
        kb = InlineKeyboardMarkup(inline_keyboard=[
            *miniapp_row("Вернуться в Daruv", "me"),
            [styled_btn("Команды", callback_data="cmds"),
             styled_btn("Как подключить чаты", callback_data="guide:connect")],
        ])
        await render_screen(bot, user_id, "<b>Доступ открыт!</b> Теперь можно открыть профиль Daruv.",
                            kb, callback=callback)
        return

    # Кнопка «Продлить / Оплатить» в Mini App открывает магазин
    if entry == "shop":
        shop_text, shop_kb = build_shop_screen(user_id)
        await render_screen(
            bot=bot, user_id=user_id, text=shop_text, reply_markup=shop_kb,
            photo_id=db.get_screen_photo("shop"), callback=callback,
        )
        return

    user_row = db.get_user(user_id)
    if entry in {"connect", "invite"}:
        text, kb = guide_screen(user_id, entry)
        photo_id = None
    elif entry == "profile":
        text, kb, photo_id = build_profile_screen(user_id)
    elif entry in {"commands", "inline", "retry"}:
        text, kb = build_commands_hub(home=_home_action(user_id))
        if entry == "retry":
            text = "<b>Доступ открыт!</b> Отправь свою команду ещё раз. Я не сохранял текст.\n\n" + text
        photo_id = None
    elif user_row["is_connected"] or user_id == ADMIN_ID:
        text, kb, photo_id = build_main_menu(user_id)
    else:
        text, kb, photo_id = build_onboarding_screen(user_id)

    await render_screen(
        bot=bot,
        user_id=user_id,
        text=text,
        reply_markup=kb,
        photo_id=photo_id, callback=callback,
    )
    if entry == "connect":
        acquisition.mark(db.conn, user_id, "guide")
    elif entry not in {"invite", "profile", "commands", "inline", "retry"} and not user_row["is_connected"]:
        acquisition.mark(db.conn, user_id, "shown")


# Old keyboards reopen onboarding without redirecting users to any third party.
@router.callback_query(F.data.startswith(("sub:check", "rules:", "awards:")) | (F.data == "newcomers:vote"))
async def cb_old_onboarding(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer()
    u = callback.from_user
    if is_maintenance_blocked(u.id):
        return
    db.upsert_user(u.id, u.username, u.full_name)
    entry = callback.data.split(":")[-1]
    await continue_onboarding(bot, u.id, entry, callback)


@router.callback_query(F.data == "check_connection")
async def cb_check_connection(callback: CallbackQuery, bot: Bot) -> None:
    u = callback.from_user
    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        await callback.answer("Проверь, какие шаги остались.", show_alert=True)
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
        return

    user_row = db.get_user(u.id)
    if user_row and (user_row["is_connected"] or u.id == ADMIN_ID):
        await process_verified_referral(bot,u.id)
        await maybe_activate_trial(bot,u.id)
        await callback.answer("✓ Подключение активно")
        text, kb, photo_id = build_main_menu(u.id)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
    else:
        await callback.answer(
            "○ Бот ещё не подключён.\nОткрой Настройки → Изм. (Edit) → Автоматизация чатов и добавь тег бота.",
            show_alert=True,
        )


@router.callback_query(F.data.in_({"menu", "menu:more", "menu:chats", "menu:bonus"}))
async def cb_main_menu(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    u = callback.from_user
    if is_maintenance_blocked(u.id):
        await callback.answer("△ Идут тех. работы", show_alert=True)
        return

    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
        await callback.answer()
        return

    user_row = db.upsert_user(u.id, u.username, u.full_name)
    if not user_row["is_connected"] and u.id != ADMIN_ID:
        text, kb, photo_id = build_onboarding_screen(u.id)
    elif callback.data == "menu":
        text, kb, photo_id = build_main_menu(u.id)
    else:
        text, kb, photo_id = _menu_section(u.id, callback.data)

    await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
    if not user_row["is_connected"]:
        acquisition.mark(db.conn, u.id, "shown")
    await callback.answer()


# ----------------------------------------------------------------------------
# 2.5. ПРОФИЛЬ, ПОПОЛНЕНИЕ БАЛАНСА И ТЕХ. ПОДДЕРЖКА (С МЕДИА И КНОПКОЙ «ОТВЕТИТЬ»)
# ----------------------------------------------------------------------------

@router.callback_query(F.data == "profile")
async def cb_profile(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    u = callback.from_user
    db.upsert_user(u.id, u.username, u.full_name)
    text, kb, photo_id = build_profile_screen(u.id)
    await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
    await callback.answer()


def build_payment_history(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    rows = db.recent_payments(user_id)
    text = ["<b>Платежи Daruv</b>"]
    if rows:
        text.append("Последние операции · время МСК\n")
        for item in rows:
            stamp = time.strftime("%d.%m.%Y %H:%M", time.gmtime(item["processed_at"] + 3 * 3600))
            kind, _, key = item["payload"].partition(":")
            if item["payload"].startswith(retention.PREFIX):
                key = retention.PLAN
            name = "Пополнение" if kind == "daruv_topup" else SHOP_PLANS.get(key, {}).get("title", "Daruv Plus")
            method = "Баланс Daruv" if item["method"] == "balance" else "Telegram Stars"
            text.append(f"<b>{name} · {item['amount']} ★</b>\n{stamp} · {method}")
    else:
        text.append("У этого аккаунта пока нет платежей в истории Daruv.")
    text.append(
        "\nЕсли звёзды списались, а покупки нет, не плати повторно. "
        "Открой «Настройки → Мои звёзды» в Telegram и найди квитанцию."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [styled_btn("Помощь с оплатой", style="primary", callback_data="payment:contact")],
        [styled_btn("В профиль", callback_data="profile")],
    ])
    return "\n".join(text), kb


@router.message(Command("paysupport"), F.chat.type == "private")
async def cmd_paysupport(message: Message, state: FSMContext) -> None:
    await state.clear()
    text, kb = build_payment_history(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.in_({"payment:history", "payment:contact"}))
async def cb_payment_help(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    user_id = callback.from_user.id
    if not isinstance(callback.message, Message) or callback.message.chat.id != user_id:
        await callback.answer("Напиши /paysupport в личном чате с ботом.", show_alert=True)
        return
    await state.clear()
    if callback.data == "payment:contact":
        text = (
            "<b>Помощь с оплатой</b>\n\n"
            "Опиши проблему в одном сообщении. Укажи дату, сумму и способ оплаты. "
            "Можешь приложить скриншот квитанции, скрыв личные данные.\n\n"
            "Сообщение получит администратор Daruv. Никому не отправляй пароли или коды входа."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [styled_btn("Отмена", callback_data="payment:history")],
        ])
    else:
        text, kb = build_payment_history(user_id)
    # Preserve the support agent's answer when a buyer asks a follow-up.
    source_text = callback.message.text or callback.message.caption or ""
    if "Ответ тех. поддержки" in source_text:
        await callback.message.answer(text, reply_markup=kb)
    else:
        await render_screen(bot, user_id, text, kb, callback=callback)
    if callback.data == "payment:contact":
        await state.set_state(SupportStates.waiting_payment_issue)
    await callback.answer()


@router.callback_query(F.data == "topup")
async def cb_topup_menu(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    u = db.get_user(callback.from_user.id)
    bal = u["balance"] if u else 0
    text = (
        f"✦ <b>Пополнение баланса</b>\n"
        f"───────────────\n"
        f"⋆ Текущий баланс: <b>{bal} ★</b>\n\n"
        f"Выбери сумму пополнения через Telegram Stars (★) или введи свою:"
    )
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(TOPUP_PRESETS), 3):
        chunk = TOPUP_PRESETS[i : i + 3]
        rows.append(
            [
                styled_btn(f"{amt} ★", style="primary", callback_data=f"topup:buy:{amt}")
                for amt in chunk
            ]
        )
    rows.append([styled_btn("◇ Своя сумма", style="success", callback_data="topup:custom")])
    rows.append([styled_btn("◁ Назад в профиль", callback_data="profile")])
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        InlineKeyboardMarkup(inline_keyboard=rows),
        photo_id=db.get_screen_photo("profile"),
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data == "topup:custom")
async def cb_topup_custom(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.set_state(TopUpStates.waiting_custom_amount)
    text = (
        "◇ <b>Пополнение на свою сумму</b>\n"
        "───────────────\n"
        "Отправь число звёзд от <b>1</b> до <b>10000</b>:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="topup")]]
    )
    await render_screen(bot, callback.from_user.id, text, kb, photo_id=None, callback=callback)
    await callback.answer()


_INVOICE_USERS: set[int] = set()


async def _send_invoice_once(
    bot: Bot, user_id: int, old_msg_id: int | None, *, title: str, description: str,
    payload: str, amount: int, label: str, cancel: str,
) -> str | None:
    """Coalesce double taps. Leave the previous menu usable if Telegram fails."""
    if user_id in _INVOICE_USERS:
        return "Счёт уже создаётся."
    user = db.get_user(user_id)
    if old_msg_id and user and user["last_menu_msg_id"] not in (None, old_msg_id):
        return "Эта кнопка устарела. Используй последнее сообщение бота."

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Оплатить {amount} ⭐", pay=True)],
        [styled_btn("Отмена", callback_data=cancel)],
    ])
    _INVOICE_USERS.add(user_id)
    try:
        sent = await bot.send_invoice(
            chat_id=user_id, title=title, description=description, payload=payload,
            provider_token="", currency="XTR", prices=[LabeledPrice(label=label, amount=amount)],
            reply_markup=kb,
        )
        db.set_last_menu_msg(user_id, sent.message_id)
    except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter, TelegramNetworkError, TelegramServerError) as exc:
        logger.warning("Не удалось отправить счёт Stars (%s)", type(exc).__name__)
        return "Не удалось получить счёт. Проверь чат и попробуй снова."
    finally:
        _INVOICE_USERS.discard(user_id)

    if old_msg_id and old_msg_id != sent.message_id:
        with suppress(TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
            await safe_delete_message(bot, user_id, old_msg_id)
    return None


async def send_topup_invoice(
    bot: Bot, user_id: int, amount: int, old_msg_id: int | None = None
) -> str | None:
    if type(amount) is not int or not 1 <= amount <= MAX_TOPUP_STARS:
        return "Укажи целое число от 1 до 10 000."
    return await _send_invoice_once(
        bot, user_id, old_msg_id, title=f"Баланс Daruv · {amount} ★",
        description=f"На баланс Daruv поступит {amount} ★. Это пополнение, подписка оформляется отдельно.",
        payload=f"daruv_topup:{amount}", amount=amount, label="Баланс Daruv", cancel="cancel_topup",
    )


@router.callback_query(F.data.startswith("topup:buy:"))
async def cb_topup_buy(callback: CallbackQuery, bot: Bot) -> None:
    amount = _payment_number(callback.data.removeprefix("topup:buy:"), MAX_TOPUP_STARS)
    if amount not in TOPUP_PRESETS:
        await callback.answer("Открой пополнение и выбери сумму заново.", show_alert=True)
        return
    old_id = callback.message.message_id if callback.message else None
    error = await send_topup_invoice(bot, callback.from_user.id, amount, old_msg_id=old_id)
    await callback.answer(error, show_alert=bool(error))


@router.message(TopUpStates.waiting_custom_amount, F.chat.type == "private", ~F.successful_payment)
async def on_topup_custom_amount(message: Message, bot: Bot, state: FSMContext) -> None:
    amount = _payment_number((message.text or "").strip(), MAX_TOPUP_STARS)
    if amount is None:
        await message.answer("Укажи целое число от 1 до 10 000.")
        return
    user = db.get_user(message.from_user.id)
    old_id = user["last_menu_msg_id"] if user else None
    error = await send_topup_invoice(bot, message.from_user.id, amount, old_msg_id=old_id)
    if error:
        await message.answer(error)
        return
    await state.clear()


@router.callback_query(F.data == "cancel_topup")
async def cb_cancel_topup(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    text, kb, photo_id = build_profile_screen(user_id)
    await render_screen(bot, user_id, text, kb, photo_id=photo_id, callback=callback)
    await callback.answer("○ Пополнение отменено")


# ---------- Техническая поддержка (двусторонняя, фото/видео/файлы + «Ответить») ----------

@router.callback_query(F.data == "support:start")
async def cb_support_start(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.set_state(SupportStates.waiting_user_message)
    text = (
        "○ <b>Техническая поддержка · DARUV</b>\n"
        "───────────────\n"
        "Напиши свой вопрос или отправь <b>скриншот, фото, видео, голосовое или файл</b>.\n"
        "Администратор получит его мгновенно и ответит прямо сюда."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена · Профиль", style="danger", callback_data="profile")]]
    )
    # Если кнопка «Ответить» была под ответом админа — отправляем новый запрос, не ломая историю переписки
    if callback.message and callback.message.text and "Ответ тех. поддержки" in callback.message.text:
        await render_screen(
            bot, callback.from_user.id, text, kb, photo_id=db.get_screen_photo("support")
        )
    else:
        await render_screen(
            bot,
            callback.from_user.id,
            text,
            kb,
            photo_id=db.get_screen_photo("support"),
            callback=callback,
        )
    await callback.answer()


@router.message(SupportStates.waiting_payment_issue, F.chat.type == "private", ~F.successful_payment)
@router.message(SupportStates.waiting_user_message, F.chat.type == "private", ~F.successful_payment)
async def on_support_user_message(message: Message, bot: Bot, state: FSMContext) -> None:
    current_state = await state.get_state()
    payment_issue = current_state == SupportStates.waiting_payment_issue.state
    u = message.from_user
    db.upsert_user(u.id, u.username, u.full_name)
    uname = f"@{u.username}" if u.username else "без юзернейма"

    admin_header = (
        f"◈ <b>{'Вопрос по оплате' if payment_issue else 'Обращение в тех. поддержку'}</b>\n"
        f"───────────────\n"
        f"○ От: <b>{html.escape(u.full_name or 'Пользователь')}</b> ({uname})\n"
        f"○ ID: <code>{u.id}</code>"
    )
    reply_data = f"sup:reply_user:{u.id}" + (":payment" if payment_issue else "")
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("▷ Ответить", style="success", callback_data=reply_data),
                styled_btn("◇ Карточка", style="primary", callback_data=f"adm:u:{u.id}:0"),
            ]
        ]
    )

    try:
        await relay_media_message(bot, message, ADMIN_ID, admin_header, admin_kb)
    except Exception as e:
        logger.warning("Ошибка доставки в тех. поддержку (%s)", type(e).__name__)
        await message.answer(
            "Сообщение не доставлено. Попробуй ещё раз или отправь только текст.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                styled_btn("Отмена", callback_data="payment:history" if payment_issue else "profile"),
            ]]),
        )
        return
    if await state.get_state() == current_state:
        await state.clear()

    user_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("Написать ещё", style="primary", callback_data="payment:contact" if payment_issue else "support:start")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    await message.answer(
        "✓ <b>Сообщение отправлено в тех. поддержку!</b>\n"
        "<i>Ответ придёт прямо в этот чат.</i>",
        reply_markup=user_kb,
    )


@router.callback_query(F.data.startswith("sup:reply_user:"))
async def cb_admin_reply_support(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    match = re.fullmatch(r"sup:reply_user:([0-9]{1,19})(:payment)?", callback.data)
    if not match or not _payment_number(match[1], SQLITE_MAX_INT):
        await callback.answer("Получатель не найден.", show_alert=True)
        return
    target_id = int(match[1])
    await state.set_state(SupportStates.waiting_admin_reply)
    await state.update_data(reply_target_id=target_id, payment_support=bool(match[2]))

    u = db.get_user(target_id)
    label = f"@{u['username']}" if (u and u["username"]) else str(target_id)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Отмена", style="danger", callback_data="admin")]]
    )
    await bot.send_message(
        chat_id=ADMIN_ID,
        text=(
            f"▷ <b>Ответ пользователю {html.escape(label)}</b> (<code>{target_id}</code>)\n"
            f"───────────────\n"
            f"Отправь текст, скриншот, фото, видео, голосовое или файл:"
        ),
        reply_markup=kb,
    )
    await callback.answer()


@router.message(SupportStates.waiting_admin_reply, F.from_user.id == ADMIN_ID, F.chat.type == "private", ~F.successful_payment)
async def on_admin_support_reply_send(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    target_id = data.get("reply_target_id")
    payment_support = data.get("payment_support", False)
    await state.clear()
    if not target_id:
        await message.answer("✕ Получатель не найден.")
        return

    user_header = "◈ <b>Ответ тех. поддержки · DARUV</b>\n───────────────"
    reply_data = f"sup:reply_user:{target_id}" + (":payment" if payment_support else "")
    user_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("▷ Ответить", style="primary", callback_data="payment:contact" if payment_support else "support:start")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    try:
        await relay_media_message(bot, message, int(target_id), user_header, user_kb)
        await message.answer(
            f"✓ <b>Ответ доставлен</b> пользователю <code>{target_id}</code>.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [styled_btn("▷ Написать ещё", style="primary", callback_data=reply_data)],
                    [styled_btn("◈ Админ меню", callback_data="admin")],
                ]
            ),
        )
    except Exception as e:
        await message.answer(f"✕ Не удалось доставить ответ: {html.escape(str(e))}")


# ----------------------------------------------------------------------------
# 3. РАЗДЕЛ «КОМАНДЫ» (ОБЫЧНЫЕ + PLUS)
# ----------------------------------------------------------------------------

@router.callback_query(F.data.in_({"cmds", "cmds:more"}))
async def cb_cmds_hub(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if callback.data == "cmds:more":
        text, kb = _more_commands()
    else:
        text, kb = build_commands_hub(home=_home_action(callback.from_user.id))
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        kb,
        photo_id=db.get_screen_photo("cmds"),
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data == "cmds:base")
async def cb_cmds_base(callback: CallbackQuery, bot: Bot) -> None:
    text, kb = build_commands_base()
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        kb,
        photo_id=db.get_screen_photo("cmds"),
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("cmds:plus"))
async def cb_cmds_plus(callback: CallbackQuery, bot: Bot) -> None:
    # startswith — чтобы работали и старые кнопки вида cmds:plus:fx
    text, kb = build_commands_plus(db.has_plus(callback.from_user.id))
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        kb,
        photo_id=db.get_screen_photo("cmds_plus"),
        callback=callback,
    )
    await callback.answer()


# ----------------------------------------------------------------------------
# 4. DARUV SHOP — ОПЛАТА ЧЕРЕЗ TELEGRAM STARS (XTR) И С БАЛАНСА
# ----------------------------------------------------------------------------

@router.callback_query(F.data == "shop")
async def cb_shop(callback: CallbackQuery, bot: Bot) -> None:
    prefs.record(db.conn,callback.from_user.id,"shop")
    text, kb = build_shop_screen(callback.from_user.id)
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        kb,
        photo_id=db.get_screen_photo("shop"),
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("plan:"))
async def cb_plan_checkout(callback: CallbackQuery, bot: Bot) -> None:
    plan_key = callback.data.split(":", 1)[1]
    if plan_key not in SHOP_PLANS:
        await callback.answer("✕ Тариф не найден", show_alert=True)
        return
    text, kb = build_plan_checkout_screen(callback.from_user.id, plan_key)
    await render_screen(
        bot,
        callback.from_user.id,
        text,
        kb,
        photo_id=db.get_screen_photo("shop"),
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("pay:bal:"))
async def cb_pay_from_balance(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    checkout = _checkout_details(callback.data, user_id, "bal")
    if checkout is None:
        await callback.answer("Счёт устарел. Выбери тариф заново.", show_alert=True)
        return
    plan_key, expected, request_id = checkout
    try:
        # The transaction uses its own connection and may wait for a SQLite writer.
        result = await asyncio.to_thread(
            db.purchase_plus_with_balance, user_id, plan_key, request_id, expected_price=expected,
        )
    except (ValueError, sqlite3.Error, StorageError) as exc:
        logger.error("Не удалось проверить оплату с баланса (%s)", type(exc).__name__)
        await callback.answer("Не удалось проверить покупку. Посмотри историю в /paysupport.", show_alert=True)
        return

    price = result["price"]
    if result["duplicate"]:
        await callback.answer("Эта покупка уже обработана.")
        return
    if not result["applied"]:
        errors = {
            "price": f"Цена изменилась на {price} ★. Выбери тариф заново.",
            "pending": "Уже подтверждается оплата в Stars. Проверь /paysupport перед новой попыткой.",
            "forever": "У тебя уже есть бессрочный Plus.",
            "funds": "Недостаточно средств. Можно пополнить баланс в профиле.",
        }
        await callback.answer(errors[result["reason"]] + " Списания не было.", show_alert=True)
        return

    prefs.record(db.conn, user_id, "paid_balance")
    with suppress(TelegramBadRequest, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        await callback.answer("Plus активирован!")
    user = db.get_user(user_id)
    plus_status = format_plus_status(user)
    plan = SHOP_PLANS[plan_key]
    text = (
        f"✦ <b>Daruv Plus активирован</b>\n\n"
        f"{plan['title']} · {plus_status}\n"
        f"Списано с баланса <b>{price} ★</b>, осталось <b>{user['balance']} ★</b>."
    )
    await asyncio.gather(
        notify_admin_purchase(bot, user_id, plan["title"], price, "с баланса",
                              extra_line=f"Статус · <b>{plus_status}</b>"),
        render_screen(
            bot, user_id, text, _paid_plus_keyboard(), photo_id=db.get_screen_photo("menu"),
            effect_id=CELEBRATION_EFFECT_ID,
        ),
    )


def _paid_plus_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [styled_btn("Команды Plus", style="primary", callback_data="cmds:plus"),
         styled_btn("Удалёнки", callback_data="deleted:0")],
        [styled_btn("Мои платежи", callback_data="payment:history"),
         styled_btn("Главное меню", style="success", callback_data="menu")],
    ])


@router.callback_query(F.data.startswith("pay:stars:"))
async def cb_buy_plan_stars(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    checkout = _checkout_details(callback.data, user_id, "stars")
    if checkout is None:
        await callback.answer("Счёт устарел. Выбери тариф заново.", show_alert=True)
        return
    plan_key, price, _ = checkout
    if _lifetime_plus(user_id, db.get_user(user_id)):
        await callback.answer("У тебя уже есть бессрочный Plus.", show_alert=True)
        return
    try:
        if retention.payment_pending(db.conn, user_id):
            await callback.answer("Есть незавершённый платёж. Проверь /paysupport.", show_alert=True)
            return
        offer = retention.touch(db.conn, user_id, db.get_plan_price(plan_key)) if plan_key == retention.PLAN else None
    except sqlite3.Error:
        await callback.answer("Не удалось проверить цену. Попробуй позже.", show_alert=True)
        return
    current_price = offer["price"] if offer else db.get_plan_price(plan_key)
    if price != current_price:
        await callback.answer(f"Цена изменилась на {current_price} ★. Выбери тариф заново.", show_alert=True)
        return

    plan = SHOP_PLANS[plan_key]
    old_msg_id = callback.message.message_id if callback.message else None
    error = await _send_invoice_once(
        bot, user_id, old_msg_id, title=f"Daruv Plus · {plan['short']}",
        description=f"{plan['title']}. Разовый платёж без автопродления.",
        payload=retention.payload(user_id, offer) if offer else f"daruv_plus:{plan_key}",
        amount=price, label=plan["title"], cancel="cancel_invoice",
    )
    if not error:
        prefs.record(db.conn, user_id, "invoice")
    await callback.answer(error, show_alert=bool(error))


@router.callback_query(F.data == "cancel_invoice")
async def cb_cancel_invoice(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    text, kb = build_shop_screen(user_id)
    await render_screen(
        bot, user_id, text, kb, photo_id=db.get_screen_photo("shop"), callback=callback
    )
    await callback.answer("○ Оплата отменена")


@router.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    payload = query.invoice_payload
    amount = query.total_amount
    error = "Платёж недоступен. Открой магазин заново."
    if (query.currency == "XTR" and type(amount) is int and 1 <= amount <= MAX_PLAN_STARS
            and isinstance(payload, str)):
        kind, _, key = payload.partition(":")
        try:
            if kind == "daruv_plus" and key in SHOP_PLANS:
                if _lifetime_plus(query.from_user.id, db.get_user(query.from_user.id)):
                    error = "У тебя уже есть бессрочный Daruv Plus."
                elif amount != db.get_plan_price(key):
                    error = "Цена изменилась. Открой магазин заново."
                elif retention.payment_pending(db.conn, query.from_user.id):
                    error = "Уже подтверждается платёж. Перед новой попыткой проверь /paysupport."
                elif key == retention.PLAN and (deal := retention.touch(db.conn, query.from_user.id, amount)):
                    error = f"Цена изменилась на {deal['price']} ★. Открой магазин заново."
                else:
                    error = None
            elif kind == "daruv_return" and query.from_user.id != ADMIN_ID:
                if retention.reserve(db.conn, query.from_user.id, db.get_plan_price(retention.PLAN),
                                     payload, amount, getattr(query, "id", "")):
                    error = None
                else:
                    error = "Проверь цену и прошлые оплаты в /paysupport. Этот счёт больше недоступен."
            elif kind == "daruv_topup" and _payment_number(key, MAX_TOPUP_STARS) == amount:
                error = None
        except sqlite3.Error:
            error = "Не удалось проверить покупку. Попробуй позже."
    if error:
        await query.answer(ok=False, error_message=error)
    else:
        await query.answer(ok=True)


@router.message(F.successful_payment)
async def on_successful_payment(message: Message, bot: Bot) -> None:
    payment = message.successful_payment
    user_id = message.from_user.id
    amount = payment.total_amount
    try:
        result = await asyncio.to_thread(
            db.apply_stars_payment,
            charge_id=payment.telegram_payment_charge_id,
            provider_charge_id=payment.provider_payment_charge_id or "",
            user_id=user_id, payload=payment.invoice_payload, currency=payment.currency, amount=amount,
            username=message.from_user.username or "", full_name=message.from_user.full_name,
        )
    except (ValueError, sqlite3.Error, StorageError) as exc:
        logger.error("Квитанция Stars требует проверки: user=%s (%s)", user_id, type(exc).__name__)
        await asyncio.gather(
            message.answer("Не удалось проверить платёж. Не плати повторно. Открой /paysupport и приложи квитанцию Telegram."),
            bot.send_message(ADMIN_ID, f"Требуется ручная проверка платежа Stars · <code>{user_id}</code> · {amount} ★"),
            return_exceptions=True,
        )
        return
    if not result["applied"]:
        logger.info("Повторная квитанция Stars уже обработана: user=%s", user_id)
        return

    # The receipt is durable before any Telegram request is made.
    user = db.get_user(user_id)
    if result["kind"] == "topup":
        title = "Пополнение баланса"
        extra = f"Новый баланс · <b>{user['balance']} ★</b>"
        text = (
            f"✦ <b>На баланс Daruv поступило {amount} ★</b>\n\n"
            f"{extra}\nТеперь можешь оплатить Plus с баланса."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [styled_btn("Выбрать тариф", style="success", callback_data="shop")],
            [styled_btn("Мои платежи", callback_data="payment:history"),
             styled_btn("Профиль", callback_data="profile")],
        ])
        slot = "profile"
    else:
        prefs.record(db.conn, user_id, "paid")
        title = SHOP_PLANS[result["plan_key"]]["title"]
        extra = f"Статус · <b>{format_plus_status(user)}</b>"
        text = (
            f"✦ <b>Daruv Plus активирован</b>\n\n"
            f"{title} · {amount} ★\n{extra}"
        )
        if result["needs_review"]:
            extra += "\nПроверь платёж. При зачислении у пользователя уже был бессрочный Plus."
            text = (
                f"<b>Платёж {amount} ★ получен</b>\n\nУ тебя уже был бессрочный Plus. "
                "Обратись в /paysupport, чтобы проверить платёж."
            )
        kb = _paid_plus_keyboard()
        slot = "menu"

    await asyncio.gather(
        notify_admin_purchase(bot, user_id, title, amount, "Telegram Stars", extra_line=extra),
        render_screen(
            bot, user_id, text, kb, photo_id=db.get_screen_photo(slot),
            effect_id=None if result["needs_review"] else CELEBRATION_EFFECT_ID,
        ),
    )


# ----------------------------------------------------------------------------
# 5. РАЗДЕЛ «УДАЛЁНКИ» (ТОЛЬКО С PLUS)
# ----------------------------------------------------------------------------

@router.callback_query(F.data.startswith("deleted:"))
async def cb_deleted_peers(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    page = int(callback.data.split(":")[1])
    del_photo = db.get_screen_photo("deleted")

    if not db.has_plus(user_id):
        count = db.count_deleted_for_owner(user_id)
        text = (
            f"△ <b>Удалёнки · Только с Plus</b>\n"
            f"───────────────\n"
            f"Сохранено удалённых сообщений: <b>{count}</b>\n\n"
            f"Купи <b>Daruv Plus</b>, чтобы открывать собеседников "
            f"и читать всё, что они удалили."
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn("✦ Купить Plus", style="success", callback_data="shop")],
                [styled_btn("◁ Назад", callback_data="menu")],
            ]
        )
        await render_screen(bot, user_id, text, kb, photo_id=del_photo, callback=callback)
        await callback.answer()
        return

    peers, total = db.get_deleted_peers(user_id, page, PEERS_PER_PAGE)
    total_pages = max(1, (total + PEERS_PER_PAGE - 1) // PEERS_PER_PAGE)

    if not peers:
        text = (
            "△ <b>Удалёнки</b>\n"
            "───────────────\n"
            "Пока никто не удалял сообщения в подключённых чатах.\n\n"
            "<i>Как только собеседник удалит сообщение — оно появится здесь.</i>"
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("◁ Назад", callback_data="menu")]]
        )
        await render_screen(bot, user_id, text, kb, photo_id=del_photo, callback=callback)
        await callback.answer()
        return

    text = (
        f"△ <b>Удалёнки</b> · стр. {page + 1}/{total_pages}\n"
        f"───────────────\n"
        f"Выбери собеседника, чтобы посмотреть его удалённые сообщения:"
    )

    rows: list[list[InlineKeyboardButton]] = []
    for p in peers:
        label = format_peer_label(p["peer_username"], p["peer_name"], p["chat_id"])
        rows.append(
            [
                styled_btn(
                    f"○ {label} · {p['cnt']}",
                    style="primary",
                    callback_data=f"del_peer:{p['chat_id']}:0",
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(styled_btn("◁", callback_data=f"deleted:{page - 1}"))
    nav.append(styled_btn(f"{page + 1}/{total_pages}", callback_data="noop"))
    if page + 1 < total_pages:
        nav.append(styled_btn("▷", callback_data=f"deleted:{page + 1}"))
    if total_pages > 1:
        rows.append(nav)

    rows.append([styled_btn("◁ Главное меню", callback_data="menu")])

    await render_screen(
        bot, user_id, text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id=del_photo, callback=callback
    )
    await callback.answer()


@router.callback_query(F.data.startswith("del_peer:"))
async def cb_deleted_peer_messages(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    if not db.has_plus(user_id):
        await callback.answer("✦ Доступно только с Daruv Plus", show_alert=True)
        return

    _, peer_chat_str, page_str = callback.data.split(":")
    peer_chat_id = int(peer_chat_str)
    page = int(page_str)

    msgs, total = db.get_deleted_by_peer(user_id, peer_chat_id, page, DELETED_PER_PAGE)
    total_pages = max(1, (total + DELETED_PER_PAGE - 1) // DELETED_PER_PAGE)

    if not msgs:
        await callback.answer("○ Список пуст")
        text, kb, photo_id = build_main_menu(user_id)
        await render_screen(bot, user_id, text, kb, photo_id=photo_id, callback=callback)
        return

    peer_label = format_peer_label(
        msgs[0]["peer_username"], msgs[0]["peer_name"], peer_chat_id
    )

    lines = [
        f"△ <b>Удалёнки · {html.escape(peer_label)}</b>",
        "───────────────",
    ]
    media_buttons: list[InlineKeyboardButton] = []

    for idx, m in enumerate(msgs, start=1):
        ts = datetime.fromtimestamp(m["deleted_at"]).strftime("%d.%m %H:%M")
        ctype = m["content_type"]
        body = m["text_content"] or ""
        content = html.escape(body[:300] + ("…" if len(body) > 300 else ""))
        if ctype == "text":
            lines.append(f"○ <code>{ts}</code>\n{content}\n")
        else:
            caption_part = f" — {content}" if content else ""
            lines.append(f"○ <code>{ts}</code> · <i>[{ctype}]</i>{caption_part}\n")
            if m["file_id"]:
                media_buttons.append(
                    styled_btn(
                        f"◇ Медиа #{idx}",
                        style="primary",
                        callback_data=f"del_media:{m['id']}",
                    )
                )

    rows: list[list[InlineKeyboardButton]] = []
    if media_buttons:
        # Раскладываем кнопки медиа по 2 в ряд
        for i in range(0, len(media_buttons), 2):
            rows.append(media_buttons[i : i + 2])

    if total_pages > 1:
        nav: list[InlineKeyboardButton] = []
        if page > 0:
            nav.append(styled_btn("◁", callback_data=f"del_peer:{peer_chat_id}:{page - 1}"))
        nav.append(styled_btn(f"{page + 1}/{total_pages}", callback_data="noop"))
        if page + 1 < total_pages:
            nav.append(styled_btn("▷", callback_data=f"del_peer:{peer_chat_id}:{page + 1}"))
        rows.append(nav)

    rows.append(
        [
            styled_btn("✕ Очистить", style="danger", callback_data=f"del_clear:{peer_chat_id}"),
            styled_btn("◁ К списку", callback_data="deleted:0"),
        ]
    )

    await render_screen(
        bot,
        user_id,
        "\n".join(lines),
        InlineKeyboardMarkup(inline_keyboard=rows),
        photo_id=None,
        callback=callback,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("del_media:"))
async def cb_send_deleted_media(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    if not db.has_plus(user_id):
        await callback.answer("✦ Доступно только с Daruv Plus", show_alert=True)
        return

    rec_id = int(callback.data.split(":")[1])
    row = db.conn.execute(
        "SELECT * FROM deleted_messages WHERE id = ? AND owner_id = ?",
        (rec_id, user_id),
    ).fetchone()
    if not row or not row["file_id"]:
        await callback.answer("✕ Медиафайл недоступен", show_alert=True)
        return

    ctype = row["content_type"]
    fid = row["file_id"]
    cap = html.escape(row["text_content"] or "") or None
    close_kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
    )

    try:
        if ctype == "photo":
            await bot.send_photo(user_id, fid, caption=cap, reply_markup=close_kb)
        elif ctype == "video":
            await bot.send_video(user_id, fid, caption=cap, reply_markup=close_kb)
        elif ctype == "voice":
            await bot.send_voice(user_id, fid, caption=cap, reply_markup=close_kb)
        elif ctype == "video_note":
            await bot.send_video_note(user_id, fid, reply_markup=close_kb)
        elif ctype == "audio":
            await bot.send_audio(user_id, fid, caption=cap, reply_markup=close_kb)
        elif ctype == "sticker":
            await bot.send_sticker(user_id, fid, reply_markup=close_kb)
        elif ctype == "animation":
            await bot.send_animation(user_id, fid, caption=cap, reply_markup=close_kb)
        else:
            await bot.send_document(user_id, fid, caption=cap, reply_markup=close_kb)
        await callback.answer("✓ Медиа отправлено")
    except Exception:
        await callback.answer("✕ Не удалось загрузить медиа", show_alert=True)


@router.callback_query(F.data.regexp(r"^del_clear:-?[0-9]{1,16}(:yes)?$"))
async def cb_clear_peer_deleted(callback: CallbackQuery, bot: Bot) -> None:
    uid = callback.from_user.id
    cid = int(callback.data.split(":")[1])
    if not callback.data.endswith(":yes"):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [styled_btn("Отмена", callback_data=f"del_peer:{cid}:0")],
            [styled_btn("Очистить список", style="danger", callback_data=f"del_clear:{cid}:yes")],
        ])
        await callback.answer()
        await render_screen(bot, uid, "Очистить «Удалёнки» для этого чата? "
                            "Общий журнал останется. Удалить всю историю можно через /privacy.", kb,
                            callback=callback)
        return
    db.clear_deleted_by_peer(uid, cid)
    # Aiogram's callback object is frozen. Pass a copy and answer only once.
    await cb_deleted_peers(callback.model_copy(update={"data":"deleted:0"}).as_(bot), bot)


@router.callback_query(F.data == "delete_this")
async def cb_delete_this(callback: CallbackQuery, bot: Bot) -> None:
    if callback.message:
        await safe_delete_message(bot, callback.from_user.id, callback.message.message_id)
    await callback.answer()


@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    await callback.answer()


# ----------------------------------------------------------------------------
# 6. АДМИН-ПАНЕЛЬ (ПОЛЬЗОВАТЕЛИ, НАПИСАТЬ, ФОТО ЭКРАНОВ, ЦЕНЫ, ПОДПИСКИ, TIKTOK, ЭКСТРЕННЫЕ)
# ----------------------------------------------------------------------------

def is_admin_callback(callback: CallbackQuery) -> bool:
    return callback.from_user.id == ADMIN_ID


def build_admin_home() -> tuple[str, InlineKeyboardMarkup]:
    st = db.get_stats()
    demo = is_tiktok_demo_stats()
    preset = get_tiktok_preset()
    tt_status = "✓ ВКЛ" if is_tiktok_mode() else "○ ВЫКЛ"
    maint_status = "✓ ВКЛ" if db.get_bool_setting("maintenance_mode") else "○ ВЫКЛ"

    users_v = preset["adm_users"] if demo else st["total_users"]
    conn_v = preset["adm_conn"] if demo else st["connected"]
    plus_v = preset["adm_plus"] if demo else st["plus_active"]
    stars_v = preset["adm_stars"] if demo else st["stars_total"]
    del_v = preset["adm_del"] if demo else st["deleted_total"]

    text = (
        f"◈ <b>Админ-панель · DARUV</b>{' · Демо' if demo else ''}\n"
        f"───────────────\n"
        f"○ Пользователей: <b>{users_v}</b>\n"
        f"✓ Подключено: <b>{conn_v}</b>\n"
        f"✦ Активных Plus: <b>{plus_v}</b>\n"
        f"⋆ Всего звёзд: <b>{stars_v} ★</b>\n"
        f"△ Удалёнок в базе: <b>{del_v}</b>\n\n"
        f"◇ TikTok режим: <b>{tt_status}</b> · Тех. работы: <b>{maint_status}</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("◇ Пользователи", style="primary", callback_data="adm:users:0"),
                styled_btn("▷ Написать", style="success", callback_data="adm:msg_by_id"),
            ],
            [
                styled_btn("○ Фото экранов", style="primary", callback_data="adm:photos"),
                styled_btn("⋆ Редактор цен", style="primary", callback_data="adm:prices"),
            ],
            [
                styled_btn("◇ Канал и чат", style="primary", callback_data="adm:sub"),
                styled_btn("✦ TikTok режим", style="success", callback_data="adm:tiktok"),
            ],
            [
                styled_btn("▷ Рассылка", style="primary", callback_data="adm:broadcast"),
                styled_btn("△ Экстренные", style="danger", callback_data="adm:emerg"),
            ],
            [styled_btn("Первый вход и возвраты",style="primary",callback_data="visits:all")],
            [styled_btn("Подключения и отзывы",callback_data="adm:funnel")],
            [styled_btn("▧ Резервные копии", style="primary", callback_data="adm:backups")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    return text, kb





@router.callback_query(F.data.startswith("feedback:"))
async def feedback(callback: CallbackQuery) -> None:
    reason=callback.data.split(":",1)[1]
    if reason=="ask":
        rows=[[styled_btn(label,callback_data="feedback:"+key)] for key,label in prefs.FEEDBACK_REASONS.items()]
        await callback.message.answer("Что помешало? Можно выбрать одну причину.",reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    elif reason in prefs.FEEDBACK_REASONS:
        prefs.save_feedback(db.conn, callback.from_user.id, reason)
        await callback.message.edit_text("Спасибо. Твой ответ учтён.")
    await callback.answer()


@router.callback_query(F.data.startswith("visits:"), F.from_user.id==ADMIN_ID)
async def first_visit_report(callback: CallbackQuery) -> None:
    await callback.answer()
    selected = callback.data.split(":",1)[1]
    if selected == "links":
        text = ("<b>Ссылки для рекламы</b>\n\n"
                "Выбери обещание из рекламы и поставь соответствующую ссылку в объявление. "
                "До /start счётчик Telegram недоступен. Смотри клики у площадки и сравнивай с новыми запусками.\n\n"
                "Кнопки ниже копируют ссылку. Источник закрепляется при первом запуске.")
        rows = [[_copy(title, f"https://t.me/{BOT_USERNAME}?start={key}") for key,title in pair]
                for pair in _source_pairs(welcome.AD_LINKS)]
        rows.append([styled_btn("К статистике",callback_data="visits:all")])
    else:
        source=selected if selected in acquisition.SOURCES else None
        text = acquisition.report(db.conn,source)
        if source is None:
            issued, notices, used = retention.summary(db.conn)
            complete, active, sold = retention.outcomes(db.conn)
            text += (f"\n\n<b>Персональная цена · за всё время</b>\n"
                     f"Выдано скидок {issued} · Попыток напомнить {notices} · Применили {used}")
            if complete:
                text += (f"\nПрошло 48 ч после выдачи · {complete}. За это время применили команду "
                         f"{active}, оплатили со скидкой {sold}.")
        rows = [[styled_btn(("✓ " if source==key else "")+title,callback_data="visits:"+key)
                 for key,title in pair] for pair in _source_pairs(acquisition.SOURCES)]
        rows.insert(0,[styled_btn("Все входы",callback_data="visits:all"),
                       styled_btn("Ссылки для рекламы",style="primary",callback_data="visits:links")])
    rows.append([styled_btn("‹ Админка", callback_data="admin")])
    # Using render_screen handles repeated filter taps as well as a photo-based admin menu.
    await render_screen(callback.bot, ADMIN_ID, text, InlineKeyboardMarkup(inline_keyboard=rows), callback=callback)


def _source_pairs(source):
    items=list(source.items())
    return [items[i:i+2] for i in range(0,len(items),2)]


@router.callback_query(F.data=="adm:funnel", F.from_user.id==ADMIN_ID)
async def funnel_report(callback: CallbackQuery) -> None:
    counts=dict(db.conn.execute("SELECT stage,COUNT(*) FROM daruv_activity GROUP BY stage"))
    reasons=dict(db.conn.execute("SELECT reason,COUNT(*) FROM daruv_feedback GROUP BY reason"))
    labels={"start":"Запустили бот","onboarding":"Прошли проверку подписки","demo":"Открыли пример","widget":"Открыли виджет счёта","connected":"Подключили бота","trial":"Начали пробную неделю","used_tool":"Применили инструмент","invite":"Открыли приглашение","shop":"Открыли магазин","invoice":"Запросили счёт","paid":"Оплатили Plus звёздами","paid_balance":"Оплатили Plus с баланса"}
    report=["<b>Люди на каждом шаге с момента обновления</b>"]
    report.extend(f"{label} · {counts.get(key,0)}" for key,label in labels.items())
    growth = prefs.growth(db.conn)
    report.append(f"Открыли команду из общего сообщения · {growth['opened']}")
    report.append("\n<b>Новые за 30 дней</b>")
    report.append(f"Применили инструмент в первые сутки · {growth['started']}")
    for day, label in ((1,"На вторые сутки"), (7,"На восьмые сутки")):
        total = growth[f"eligible{day}"]
        returned = growth[f"returned{day}"]
        value = f"{returned} из {total} ({returned/total:.0%})" if total else "пока нет данных"
        report.append(f"{label} · {value}")
    report.append("<i>Считаем повторное применение. Учитываем только завершённые сутки с момента регистрации.</i>")
    report.append("\n<b>Что помешало · ответы пользователей</b>")
    report.extend(f"{label} · {reasons.get(key,0)}" for key,label in prefs.FEEDBACK_REASONS.items())
    await callback.message.answer("\n".join(report))
    await callback.answer()


@router.callback_query(F.data.startswith("prefs:"))
async def native_preferences(callback: CallbackQuery,state: FSMContext) -> None:
    uid=callback.from_user.id
    action=callback.data.split(":",1)[1]
    await state.clear()
    cfg=prefs.settings(db.conn,uid)
    back=styled_btn("Назад",callback_data="prefs:home")
    if action=="reply" or action.startswith("delay_"):
        await state.set_state(PreferenceStates.reply)
        mode=daruv_auto.auto_mode(db.conn,uid)
        delay=mode["delay_minutes"]
        if action.startswith("delay_") and action[6:] in {str(n) for n in daruv_auto.DELAY_MINUTES}:
            delay=int(action[6:])
            if mode["delayed"]:
                daruv_auto.save_delayed_reply(db.conn, uid, mode["text"], delay)
        await state.update_data(delay_minutes=delay)
        value=html.escape(mode["text"]) if mode["delayed"] else "Выключен"
        text=f"<b>Автоответ через {delay} мин.</b>\n{value}\n\nВыбери задержку и пришли текст длиной до 500 символов. Если успеешь ответить сам, бот промолчит."
        buttons=[styled_btn(("✓ " if n==delay else "")+f"{n} мин",callback_data=f"prefs:delay_{n}") for n in (1,5,10,30,60)]
        rows=[buttons[:3],buttons[3:],[styled_btn("Выключить",callback_data="prefs:off"),back]]
    elif action=="off":
        daruv_auto.save_delayed_reply(db.conn,uid,"")
        text="Автоответ по таймеру выключен.";rows=[[back]]
    elif action=="styles":
        text="<b>Стиль сообщения</b>\nВыбранный стиль применяется к твоим обычным исходящим сообщениям в подключённых чатах."
        buttons=[styled_btn(("✓ " if k==cfg["outgoing_style"] else "")+v[1]+" "+v[0],callback_data="prefs:apply_"+k) for k,v in prefs.STYLES.items()]
        rows=[buttons[i:i+2] for i in range(0,len(buttons),2)]+[[back]]
    elif action.startswith("apply_") and action[6:] in prefs.STYLES:
        key = action[6:]
        prefs.save(db.conn, uid, "outgoing_style", key)
        rows = [[styled_btn("Выбрать другой стиль", callback_data="prefs:styles"), back]]
        text = "Стиль выключен."
        if key != "natural":
            acquisition.mark(db.conn, uid, "configured")
            connected = bool(db.get_user(uid)["is_connected"])
            text = prefs.STYLES[key][0] + (" · включён для твоих исходящих." if connected
                  else " · сохранён. Начнёт работать после подключения чата.")
            if not connected:
                rows.insert(0,[styled_btn("Как подключить чаты", callback_data="guide:connect")])
    else:
        if action=="sound":
            cfg=prefs.save(db.conn,uid,"sound",not cfg["sound"])
        text="<b>Настройки Daruv</b>"
        rows=[[styled_btn("Автоответчик",callback_data="prefs:reply"),styled_btn("Стиль сообщения",callback_data="prefs:styles")],
              [styled_btn("Звуки интерфейса · "+("вкл" if cfg["sound"] else "выкл"),callback_data="prefs:sound")],
              [styled_btn("Чаты",callback_data="history:0"),
               styled_btn("Запись · "+("вкл" if cfg["history"] else "пауза"),callback_data="guide:privacy")],
              [styled_btn("В профиль",callback_data="profile")]]
    await render_screen(callback.bot,uid,text,InlineKeyboardMarkup(inline_keyboard=rows),callback=callback)
    await callback.answer()


@router.message(PreferenceStates.reply, F.chat.type=="private", F.text)
async def native_reply_text(message: Message,state: FSMContext) -> None:
    text=message.text.strip()
    if not text or len(text)>500:
        await message.answer("Пришли от 1 до 500 символов.");return
    delay=(await state.get_data()).get("delay_minutes")
    saved=daruv_auto.save_delayed_reply(db.conn,message.from_user.id,text,delay)
    acquisition.mark(db.conn, message.from_user.id, "configured")
    await state.clear()
    uid = message.from_user.id
    rows = [[styled_btn("Настройки", callback_data="prefs:home")]]
    result = f"Готово! Автоответ сработает через {saved['delay_minutes']} мин. без ответа."
    owner = db.get_user(uid)
    if not owner or not owner["is_connected"]:
        result = (f"Автоответ сохранён. Когда подключишь чат, я буду отвечать за тебя, "
                  f"если ты молчишь {saved['delay_minutes']} мин.")
        rows.insert(0,[styled_btn("Как подключить чаты", callback_data="guide:connect")])
    await message.answer(result, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


# One private, short-lived confirmation per account. A replacement request
# invalidates the old keyboard without ever broadening its message selection.
_cleanup_requests: dict[int, tuple[str, float, str, int, tuple[int, ...]]] = {}


async def _ask_cleanup(bot: Bot, owner_id: int, message: Message, ids: list[int]) -> None:
    now = time.monotonic()
    for uid, (_, expires, *_) in list(_cleanup_requests.items()):
        if expires <= now:
            _cleanup_requests.pop(uid, None)
    if not prefs.history_enabled(db.conn, owner_id):
        await _mute_owner_notice(bot, owner_id, "Запись истории на паузе. Удали сообщения вручную в Telegram.")
        return
    token = secrets.token_urlsafe(12)
    request = (token, now + 90, message.business_connection_id, message.chat.id, tuple(ids))
    _cleanup_requests[owner_id] = request
    peer = html.escape(message.chat.full_name or str(message.chat.id))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [styled_btn("Оставить сообщения", callback_data="clean:cancel:" + token)],
        [styled_btn("Удалить в Telegram", style="danger", callback_data="clean:yes:" + token)],
    ])
    try:
        await bot.send_message(
            owner_id,
            f"<b>Удалить сообщения в чате «{peer}»?</b>\n\n"
            f"Выбрано сообщений за последние 48 часов — {len(ids)}. "
            "Они исчезнут у обоих участников. Новые сообщения останутся. "
            "Это действие нельзя отменить.\n\nПодтверждение действует 90 секунд.",
            reply_markup=kb,
        )
    except Exception as exc:
        if _cleanup_requests.get(owner_id) == request:
            _cleanup_requests.pop(owner_id, None)
        logger.warning("Не удалось запросить подтверждение очистки (%s)", type(exc).__name__)


@router.callback_query(F.data.startswith("clean:"))
async def confirm_cleanup(callback: CallbackQuery, bot: Bot) -> None:
    uid = callback.from_user.id
    action, _, token = callback.data[6:].partition(":")
    request = _cleanup_requests.get(uid)
    if (action not in ("yes", "cancel") or not request
            or not secrets.compare_digest(request[0].encode(), token.encode())
            or request[1] <= time.monotonic()):
        await callback.answer("Подтверждение устарело. Напиши .clear заново.", show_alert=True)
        return
    _, _, bc_id, chat_id, ids = _cleanup_requests.pop(uid)
    with suppress(Exception):
        await callback.answer()
    status = "Отменено. Все сообщения остались в чате."
    if action == "yes":
        owner = db.get_user_by_connection(bc_id)
        allowed = (owner and owner["user_id"] == uid and db.has_plus(uid)
                   and prefs.history_enabled(db.conn, uid) and not is_maintenance_blocked(uid))
        if allowed:
            placeholders = ",".join("?" for _ in ids)
            count = db.conn.execute(
                f"SELECT COUNT(*) FROM chat_log WHERE owner_id=? AND chat_id=? AND deleted=0 "
                f"AND ts>? AND message_id IN ({placeholders})",
                (uid, chat_id, int(time.time()) - 48 * 3600, *ids),
            ).fetchone()[0]
            allowed = count == len(ids)
        if not allowed:
            status = "Изменились сообщения или доступ к чату. Очистка отменена."
        else:
            for mid in ids:
                mark_self_deleted(bc_id, mid)
            try:
                await bot.delete_business_messages(business_connection_id=bc_id, message_ids=list(ids))
            except Exception:
                for mid in ids:
                    SELF_DELETED_IDS.pop((bc_id, mid), None)
                status = "Очистка не подтверждена. Проверь сообщения и права Daruv в Telegram."
            else:
                with db.conn:
                    db.conn.executemany(
                        "UPDATE chat_log SET deleted=1 WHERE owner_id=? AND chat_id=? AND message_id=?",
                        [(uid, chat_id, mid) for mid in ids],
                    )
                _tool_used(uid)
                status = f"Telegram принял запрос на удаление. Выбрано сообщений — {len(ids)}."
    with suppress(Exception):
        await callback.message.edit_text(status)


_clear_tickets: dict[int, tuple[str, float]] = {}


@router.callback_query(F.data.startswith("data:"), F.message.chat.type == "private")
async def privacy_controls(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    uid = callback.from_user.id
    action = callback.data.partition(":")[2]
    await state.clear()
    now = time.monotonic()
    for key, (_, expires) in list(_clear_tickets.items()):
        if expires < now:
            _clear_tickets.pop(key, None)
    if action == "clear":
        token = secrets.token_urlsafe(12)
        _clear_tickets[uid] = (token, now + 120)
        text = (
            "<b>Очистить всю историю Daruv?</b>\n\n"
            "Из рабочей базы исчезнут чаты, кэш и список удалённых сообщений. Запись встанет на паузу. "
            "Отменить это действие нельзя.\n\n"
            "Сообщения в Telegram, твои настройки и платежи останутся. "
            "Данные могут оставаться в 30 последних резервных копиях."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [styled_btn("Оставить историю", callback_data="data:cancel:" + token)],
            [styled_btn("Очистить и остановить запись", style="danger", callback_data="data:confirm:" + token)],
        ])
        await callback.answer()
    else:
        ticket = _clear_tickets.get(uid)
        if action.startswith("confirm:"):
            if not ticket or not secrets.compare_digest(action[8:].encode(), ticket[0].encode()):
                await callback.answer("Подтверждение устарело. Открой /privacy заново.", show_alert=True)
                return
            _clear_tickets.pop(uid, None)
            _cleanup_requests.pop(uid, None)
            history.clear(db.conn, uid)
            notice = "История очищена. Запись на паузе."
        elif action.startswith("cancel:"):
            if ticket and secrets.compare_digest(action[7:].encode(), ticket[0].encode()):
                _clear_tickets.pop(uid, None)
            notice = "Без изменений"
        elif action in ("pause", "resume"):
            _clear_tickets.pop(uid, None)
            if action == "pause":
                _cleanup_requests.pop(uid, None)
            prefs.save(db.conn, uid, "history", action == "resume")
            notice = "Запись возобновлена" if action == "resume" else "Запись на паузе"
        else:
            notice = "Без изменений"
        if not prefs.history_enabled(db.conn, uid):
            for key, value in list(ANTIMUTE_CACHE.items()):
                if value["owner_id"] == uid:
                    ANTIMUTE_CACHE.pop(key, None)
        await callback.answer(notice)
        text, kb = guide_screen(uid, "privacy")
    await render_screen(bot, uid, text, kb, callback=callback)


@router.callback_query(F.data.startswith("history:"))
async def native_history(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    uid = callback.from_user.id
    if not db.has_plus(uid):
        await callback.message.answer("История чатов входит в Daruv Plus.", reply_markup=_buy_keyboard(uid))
        await callback.answer()
        return
    import daruv_miniapp_server as api
    match = re.fullmatch(r"history:(?:(-?[0-9]{1,16}):)?([0-9]{1,7})", callback.data)
    if not match:
        await callback.answer("Открой раздел заново.")
        return
    page = int(match[2])
    rows = []
    if match[1] is None:
        result = await asyncio.to_thread(api.api_chats, uid, limit=8, offset=page*8)
        title = "<b>Чаты</b>" if result["chats"] else "Пока нет сохранённых чатов."
        if not prefs.history_enabled(db.conn, uid):
            title += "\nЗапись приостановлена. Изменить можно через /privacy."
        for c in result["chats"]:
            name = c["name"] or c["username"] or str(c["id"])
            rows.append([styled_btn(name[:60], callback_data=f"history:{c['id']}:0")])
        prefix = "history:"
    else:
        cid = int(match[1])
        peer = db.conn.execute("SELECT name,username FROM chat_peers WHERE owner_id=? AND chat_id=?",
                               (uid, cid)).fetchone()
        if not peer:
            await callback.answer("Чат недоступен")
            return
        try:
            result = await asyncio.to_thread(api.api_chat, uid, cid, limit=6, offset=page*6)
        except PermissionError:
            await callback.answer("Проверь подписку в профиле.")
            return
        lines = ["<b>" + html.escape(peer["name"] or peer["username"] or "Чат") + "</b> · МСК"]
        for item in result["messages"]:
            sender = "Ты" if item["o"] else "Собеседник"
            stamp = time.strftime("%d.%m %H:%M", time.gmtime(item["ts"] + 10800))
            marker = " · удалено" if item["d"] else (" · изменено" if item["e"] else "")
            content = item["t"] or item["k"]
            preview = content[:220] + ("…" if len(content) > 220 else "")
            lines.append(f"<b>{sender}</b> · {stamp}{marker}\n{html.escape(preview)}")
            if item["f"]:
                rows.append([styled_btn("Вложение · " + stamp, callback_data=f"historyfile:{cid}:{item['id']}")])
        title = "\n\n".join(lines)
        rows.append([styled_btn("Профиль собеседника", callback_data=f"peer:{cid}"),
                     styled_btn("Все чаты", callback_data="history:0")])
        prefix = f"history:{cid}:"
    nav = []
    if page:
        nav.append(styled_btn("‹ Новее", callback_data=prefix+str(page-1)))
    if result.get("next_before"):
        nav.append(styled_btn("Раньше ›", callback_data=prefix+str(page+1)))
    if nav:
        rows.append(nav)
    rows.append([styled_btn("Запись истории", callback_data="guide:privacy"), styled_btn("Меню", callback_data="menu")])
    await render_screen(callback.bot, uid, title, InlineKeyboardMarkup(inline_keyboard=rows), callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("historyfile:"))
async def native_file(callback: CallbackQuery,bot: Bot) -> None:
    uid=callback.from_user.id
    match=re.fullmatch(r"historyfile:(-?[0-9]{1,16}):([0-9]{1,16})",callback.data)
    if not match or not db.has_plus(uid):
        await callback.answer("Нет доступа");return
    row=db.conn.execute("SELECT content_type,file_id FROM chat_log WHERE owner_id=? AND chat_id=? AND message_id=? AND deleted=1",(uid,*map(int,match.groups()))).fetchone()
    if not row or not row["file_id"]:
        await callback.answer("Файл недоступен");return
    await callback.answer()
    await _send_deleted_notice(bot,uid,{"peer_label":"Собеседник","content_type":row["content_type"],"text":"","file_id":row["file_id"]},None)


@router.callback_query(F.data.regexp(r"^peer:-?[0-9]{1,16}$"))
async def native_peer(callback: CallbackQuery,bot: Bot) -> None:
    uid=callback.from_user.id;cid=int(callback.data.split(":")[1])
    peer=db.conn.execute("SELECT name,username FROM chat_peers WHERE owner_id=? AND chat_id=?",(uid,cid)).fetchone()
    if not peer or not db.has_plus(uid):
        await callback.answer("Чат недоступен");return
    await callback.answer()
    text=html.escape(peer["name"] or "Собеседник");photo=None
    try:
        info=await bot.get_chat(cid)
        username=info.username or peer["username"]
        photo=info.photo.small_file_id if info.photo else None
        bio=info.bio or "Описание недоступно"
    except Exception:
        username=peer["username"];bio="Описание недоступно"
    caption=text+("\n@"+html.escape(username) if username else "")+"\n"+html.escape(bio)
    if photo:
        try:
            await bot.send_photo(uid,photo,caption=caption);return
        except TelegramBadRequest:
            pass
    await bot.send_message(uid,caption)


@router.callback_query(F.data == "adm:backups")
async def cb_admin_backups(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    try:
        await asyncio.to_thread(create_database_backup_if_due)
        files = list_backups(STORAGE, limit=30)
        text = (
            "▧ <b>Резервные копии Daruv</b>\n"
            "───────────────\n"
            f"Файлов: <b>{len(files)}</b> · Автосохранение: <b>раз в 24 часа</b>\n"
            "ZIP содержит базу и загруженные файлы. Сохраняй свежую копию отдельно от хостинга перед обновлениями.\n\n"
        )
        rows = []
        for item in files[:10]:
            name = item["name"]
            size_mb = item["size_mb"]
            stamp = item["created"]
            text += f"• <b>{stamp}</b> · {size_mb:.2f} МБ\n"
            rows.append([styled_btn(f"↓ {stamp} · {size_mb:.1f} MB", callback_data=f"adm:backup:get:{name}")])
        if not files:
            text += "Пока нет копий. Первая будет создана автоматически."
        rows.append([styled_btn("◁ Админ меню", callback_data="admin")])
        await render_screen(bot, ADMIN_ID, text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id=None, callback=callback)
        await callback.answer()
    except Exception as exc:
        logger.error("Не удалось показать резервные копии: %s", type(exc).__name__)
        await callback.answer("✕ Не удалось открыть архив", show_alert=True)


@router.callback_query(F.data.startswith("adm:backup:get:"))
async def cb_admin_download_backup(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    name = callback.data.split(":", 3)[-1]
    if not is_backup_filename(name):
        await callback.answer("✕ Некорректное имя файла", show_alert=True)
        return
    path = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(path):
        await callback.answer("✕ Файл уже отсутствует", show_alert=True)
        return
    await bot.send_document(
        chat_id=ADMIN_ID,
        document=FSInputFile(path),
        caption=f"▧ Резервная копия Daruv · {datetime.fromtimestamp(os.path.getmtime(path)):%d.%m.%Y %H:%M}",
    )
    await callback.answer("✓ Отправлено по запросу")


@router.callback_query(F.data == "admin")
async def cb_admin_home(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    await state.clear()
    text, kb = build_admin_home()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data == "adm:preview_connect")
async def cb_admin_preview_connect(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    text, kb, photo_id = build_onboarding_screen(ADMIN_ID)
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=photo_id, callback=callback)
    await callback.answer()


# ---------- Управление пользователями со стрелками + кнопка «Написать» ----------

@router.callback_query(F.data.startswith("adm:users:"))
async def cb_admin_users(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    page = int(callback.data.split(":")[2])
    users, total = db.get_all_users_paginated(page, USERS_PER_PAGE)
    total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)

    text = (
        f"◇ <b>Управление пользователями</b> · {page + 1}/{total_pages}\n"
        f"───────────────\n"
        f"Всего: <b>{total}</b> · нажми на пользователя для управления:"
    )

    rows: list[list[InlineKeyboardButton]] = []
    for u in users:
        if is_tiktok_mode():
            uname = f"user_{mask_id_for_tiktok(u['user_id'])}"
        else:
            uname = f"@{u['username']}" if u["username"] else (u["full_name"] or str(u["user_id"]))
        plus_mark = "✦" if db.has_plus(u["user_id"]) else "○"
        conn_mark = "✓" if u["is_connected"] else "·"
        btn_style = "success" if db.has_plus(u["user_id"]) else None
        rows.append(
            [
                styled_btn(
                    f"{plus_mark} {uname} [{conn_mark}]",
                    style=btn_style,
                    callback_data=f"adm:u:{u['user_id']}:{page}",
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(styled_btn("◁ Назад", style="primary", callback_data=f"adm:users:{page - 1}"))
    nav.append(styled_btn(f"{page + 1} / {total_pages}", callback_data="noop"))
    if page + 1 < total_pages:
        nav.append(styled_btn("Вперёд ▷", style="primary", callback_data=f"adm:users:{page + 1}"))
    rows.append(nav)

    rows.append([styled_btn("◁ Админ меню", callback_data="admin")])

    await render_screen(
        bot, ADMIN_ID, text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id=None, callback=callback
    )
    await callback.answer()


def build_admin_user_card(target_id: int, back_page: int) -> tuple[str, InlineKeyboardMarkup]:
    u = db.get_user(target_id)
    if not u:
        return "✕ Пользователь не найден.", InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("◁ Назад", callback_data=f"adm:users:{back_page}")]]
        )

    uname = f"@{u['username']}" if u["username"] else "—"
    fname = html.escape(u["full_name"] or "—")
    conn = "✓ Подключён" if u["is_connected"] else "○ Не подключён"
    del_cnt = db.count_deleted_for_owner(target_id)
    refs_cnt = db.count_verified_referrals(target_id)

    text = (
        f"◈ <b>Карточка пользователя</b>\n"
        f"───────────────\n"
        f"○ ID: <code>{mask_id_for_tiktok(u['user_id'])}</code>\n"
        f"○ Имя: <b>{fname}</b>\n"
        f"○ Тег: <b>{uname}</b>\n"
        f"○ Подключение: <b>{conn}</b>\n"
        f"✦ Plus: <b>{format_plus_status(u)}</b>\n"
        f"⋆ Баланс: <b>{u['balance']} ★</b> · Потрачено: <b>{u['stars_spent']} ★</b>\n"
        f"◇ Друзей подключено: <b>{refs_cnt}</b> · по дню Plus за друга\n"
        f"△ Удалёнок: <b>{del_cnt}</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    "▷ Написать человеку",
                    style="primary",
                    callback_data=f"adm:msg:{target_id}:{back_page}",
                )
            ],
            [
                styled_btn(
                    "✦ Выдать Безлимит",
                    style="success",
                    callback_data=f"adm:grant:{target_id}:-1:{back_page}",
                )
            ],
            [
                styled_btn(
                    "+30 дней",
                    style="primary",
                    callback_data=f"adm:grant:{target_id}:30:{back_page}",
                ),
                styled_btn(
                    "+10 дней",
                    style="primary",
                    callback_data=f"adm:grant:{target_id}:10:{back_page}",
                ),
                styled_btn(
                    "+1 день",
                    style="primary",
                    callback_data=f"adm:grant:{target_id}:1:{back_page}",
                ),
            ],
            [
                styled_btn(
                    "✕ Забрать Plus",
                    style="danger",
                    callback_data=f"adm:grant:{target_id}:0:{back_page}",
                )
            ],
            [styled_btn("◁ К списку", callback_data=f"adm:users:{back_page}")],
        ]
    )
    return text, kb


@router.callback_query(F.data.startswith("adm:u:"))
async def cb_admin_user_card(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    _, _, uid_str, page_str = callback.data.split(":")
    text, kb = build_admin_user_card(int(uid_str), int(page_str))
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:grant:"))
async def cb_admin_grant_plus(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    _, _, uid_str, days_str, page_str = callback.data.split(":")
    target_id = int(uid_str)
    days = int(days_str)
    back_page = int(page_str)

    db.grant_plus(target_id, days=days)

    with suppress(TelegramBadRequest, TelegramForbiddenError):
        if days == -1:
            await bot.send_message(target_id, "✦ <b>Тебе выдан Daruv Plus (Безлимит)!</b>")
        elif days > 0:
            await bot.send_message(target_id, f"✦ <b>Тебе выдан Daruv Plus на {days} дн.!</b>")
        else:
            await bot.send_message(target_id, "○ <b>Подписка Daruv Plus отключена администратором.</b>")

    await callback.answer("✓ Обновлено")
    text, kb = build_admin_user_card(target_id, back_page)
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)


# ---------- Кнопка «Написать» пользователю (из карточки или по ID/@username) ----------

@router.callback_query(F.data == "adm:msg_by_id")
async def cb_admin_msg_by_id(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.set_state(AdminStates.waiting_direct_target)
    text = (
        "▷ <b>Написать пользователю</b>\n"
        "───────────────\n"
        "Введи <b>ID</b> или <b>@username</b> человека, которому хочешь написать:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="admin")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_direct_target, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_direct_target(message: Message, bot: Bot, state: FSMContext) -> None:
    query = (message.text or "").strip()
    user = db.find_user_by_query(query)
    if not user:
        await message.answer("✕ Пользователь не найден в базе. Попробуй другой ID или @username:")
        return
    target_id = int(user["user_id"])
    await state.set_state(AdminStates.waiting_direct_message)
    await state.update_data(direct_target_id=target_id)
    label = f"@{user['username']}" if user["username"] else (user["full_name"] or str(target_id))
    await message.answer(
        f"▷ <b>Сообщение для {html.escape(label)}</b> (<code>{target_id}</code>)\n"
        f"───────────────\n"
        f"Отправь текст, фото/скриншот, видео, голосовое или файл:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[styled_btn("✕ Отмена", style="danger", callback_data="admin")]]
        ),
    )


@router.callback_query(F.data.startswith("adm:msg:"))
async def cb_admin_msg_from_card(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    parts = callback.data.split(":")
    target_id = int(parts[2])
    await state.set_state(AdminStates.waiting_direct_message)
    await state.update_data(direct_target_id=target_id)

    u = db.get_user(target_id)
    label = f"@{u['username']}" if (u and u["username"]) else str(target_id)
    text = (
        f"▷ <b>Написать пользователю {html.escape(label)}</b>\n"
        f"───────────────\n"
        f"Отправь текст, скриншот, фото, видео, голосовое или документ:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="admin")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_direct_message, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_direct_send(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    target_id = data.get("direct_target_id")
    await state.clear()
    if not target_id:
        return

    user_header = "◈ <b>Сообщение от администратора · DARUV</b>\n───────────────"
    user_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("▷ Ответить", style="primary", callback_data="support:start")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    try:
        await relay_media_message(bot, message, int(target_id), user_header, user_kb)
        await message.answer(
            f"✓ <b>Сообщение отправлено</b> пользователю <code>{target_id}</code>.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [styled_btn("▷ Написать ещё", style="primary", callback_data=f"adm:msg:{target_id}:0")],
                    [styled_btn("◈ Админ меню", callback_data="admin")],
                ]
            ),
        )
    except Exception as e:
        await message.answer(f"✕ Не удалось отправить: {html.escape(str(e))}")


# ---------- Фото для ВСЕХ экранов (инлайн-кнопки по каждому разделу) ----------

@router.callback_query(F.data == "adm:photos")
async def cb_admin_photos_hub(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.clear()

    text = (
        "○ <b>Фото экранов · DARUV</b>\n"
        "───────────────\n"
        "Нажми на любой раздел ниже, чтобы поставить или удалить фото этого экрана:"
    )
    rows: list[list[InlineKeyboardButton]] = []
    slot_items = list(PHOTO_SLOTS.items())
    for i in range(0, len(slot_items), 2):
        row: list[InlineKeyboardButton] = []
        for slot_key, slot_title in slot_items[i : i + 2]:
            has_p = bool(db.get_screen_photo(slot_key))
            mark = "✓" if has_p else "○"
            row.append(
                styled_btn(
                    f"{mark} {slot_title}",
                    style="success" if has_p else "primary",
                    callback_data=f"adm:photo:{slot_key}",
                )
            )
        rows.append(row)
    rows.append([styled_btn("◁ Админ меню", callback_data="admin")])

    await render_screen(
        bot, ADMIN_ID, text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id=None, callback=callback
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:photo:"))
async def cb_admin_photo_prompt(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    slot = callback.data.split(":")[2]
    if slot not in PHOTO_SLOTS:
        await callback.answer("✕ Неизвестный экран", show_alert=True)
        return

    await state.set_state(AdminStates.waiting_slot_photo)
    await state.update_data(photo_slot=slot)

    title = PHOTO_SLOTS[slot]
    current = db.get_screen_photo(slot)

    text = (
        f"◇ <b>Фото экрана: {title}</b>\n"
        f"───────────────\n"
        f"Отправь новое фото прямо в этот чат (именно как фото, не как файл) — оно сразу привяжется к разделу.\n"
        + (
            "Эта картинка показывается собеседнику на карточке «Вы замучены».\n"
            if slot == "mute"
            else ""
        )
        + f"<i>Текущее состояние: "
        f"{'✓ установлено' if current else ('○ стандартная картинка' if slot == 'mute' else '○ не задано')}</i>"
    )
    rows: list[list[InlineKeyboardButton]] = []
    if current:
        rows.append(
            [styled_btn("✕ Удалить текущее фото", style="danger", callback_data=f"adm:delphoto:{slot}")]
        )
    rows.append([styled_btn("◁ К списку экранов", callback_data="adm:photos")])

    await render_screen(
        bot, ADMIN_ID, text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id=current, callback=callback
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm:delphoto:"))
async def cb_admin_delete_photo(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    slot = callback.data.split(":")[2]
    db.set_screen_photo(slot, None)
    await state.clear()
    await callback.answer("✓ Фото удалено")
    await cb_admin_photos_hub(callback, bot, state)


@router.message(AdminStates.waiting_slot_photo, F.photo, F.from_user.id == ADMIN_ID)
async def on_admin_slot_photo(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    slot = data.get("photo_slot", "menu")
    file_id = message.photo[-1].file_id
    db.set_screen_photo(slot, file_id)
    await state.clear()

    title = PHOTO_SLOTS.get(slot, slot)
    text, kb = build_admin_home()
    await render_screen(
        bot,
        ADMIN_ID,
        f"✓ <b>Фото для «{title}» обновлено!</b>\n\n{text}",
        kb,
        photo_id=None,
    )


# ---------- Редактор цен Daruv Shop ----------

def build_admin_prices_screen() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "⋆ <b>Редактор цен · Daruv Shop</b>\n"
        "───────────────\n"
        "Нажми на тариф, чтобы изменить его цену в звёздах ★:"
    )
    rows: list[list[InlineKeyboardButton]] = []
    for key, plan in SHOP_PLANS.items():
        if key == "trial":
            continue
        price = db.get_plan_price(key)
        rows.append(
            [
                styled_btn(
                    f"◇ {plan['short']} · {price} ★",
                    style="success" if key == "unlimited" else "primary",
                    callback_data=f"adm:price:{key}",
                )
            ]
        )
    rows.append([styled_btn("◁ Админ меню", callback_data="admin")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:prices")
async def cb_admin_prices(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.clear()
    text, kb = build_admin_prices_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:price:"))
async def cb_admin_price_prompt(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    plan_key = callback.data.split(":")[2]
    if plan_key not in SHOP_PLANS:
        return
    await state.set_state(AdminStates.waiting_price_value)
    await state.update_data(price_plan_key=plan_key)
    cur = db.get_plan_price(plan_key)
    text = (
        f"⋆ <b>Новая цена · {SHOP_PLANS[plan_key]['title']}</b>\n"
        f"───────────────\n"
        f"Текущая цена: <b>{cur} ★</b>\n"
        f"Отправь новое целое число звёзд (например: <code>150</code>):"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="adm:prices")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_price_value, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_price_value(message: Message, bot: Bot, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    price = _payment_number(raw, MAX_PLAN_STARS)
    if price is None:
        await message.answer("○ Введи целое число от 1 до 100000.")
        return
    data = await state.get_data()
    plan_key = data.get("price_plan_key")
    await state.clear()
    if plan_key in SHOP_PLANS:
        db.set_plan_price(plan_key, price)
    text, kb = build_admin_prices_screen()
    await render_screen(
        bot,
        ADMIN_ID,
        f"✓ <b>Цена обновлена: {raw} ★</b>\n\n{text}",
        kb,
        photo_id=None,
    )


# ---------- Настройка обязательных канала и чата Daruv ----------

async def build_admin_sub_screen(bot: Bot) -> tuple[str, InlineKeyboardMarkup]:
    ch_id = db.get_setting("sub_channel_id")
    ch_url = db.get_setting("sub_channel_url") or "—"
    chat_id = db.get_setting("sub_chat_id")
    chat_url = db.get_setting("sub_chat_url") or "—"

    if ch_id:
        ch_norm_id, ch_norm_url = normalize_sub_target(ch_id, ch_url if ch_url != "—" else "")
        _, ch_diag = await check_bot_resource_access(bot, ch_norm_id)
    else:
        ch_norm_id, ch_norm_url, ch_diag = "○ не задан", "—", "○ выключено"

    if chat_id:
        chat_norm_id, chat_norm_url = normalize_sub_target(chat_id, chat_url if chat_url != "—" else "")
        _, chat_diag = await check_bot_resource_access(bot, chat_norm_id)
    else:
        chat_norm_id, chat_norm_url, chat_diag = "○ не задан", "—", "○ выключено"

    text = (
        f"◇ <b>Обязательная подписка (Канал + Чат)</b>\n"
        f"───────────────\n"
        f"Доступ к боту настраивается здесь. Реферал засчитывается после подключения Daruv к аккаунту друга.\n\n"
        f"○ <b>Официальный канал:</b>\n"
        f"  Цель: <code>{html.escape(ch_norm_id)}</code>\n"
        f"  Ссылка: {html.escape(ch_norm_url or '—')}\n"
        f"  Статус: <b>{html.escape(ch_diag)}</b>\n\n"
        f"○ <b>Официальный чат:</b>\n"
        f"  Цель: <code>{html.escape(chat_norm_id)}</code>\n"
        f"  Ссылка: {html.escape(chat_norm_url or '—')}\n"
        f"  Статус: <b>{html.escape(chat_diag)}</b>\n\n"
        f"<i>Важно: для проверки канала бот @{BOT_USERNAME} обязан быть в нём <b>администратором</b>!</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("◇ Задать канал", style="primary", callback_data="adm:sub_set:channel"),
                styled_btn("✕ Сбросить канал", style="danger", callback_data="adm:sub_clear:channel"),
            ],
            [
                styled_btn("◇ Задать чат", style="primary", callback_data="adm:sub_set:chat"),
                styled_btn("✕ Сбросить чат", style="danger", callback_data="adm:sub_clear:chat"),
            ],
            [styled_btn("↻ Проверить права бота", style="success", callback_data="adm:sub")],
            [styled_btn("◁ Админ меню", callback_data="admin")],
        ]
    )
    return text, kb


@router.callback_query(F.data == "adm:sub")
async def cb_admin_sub(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.clear()
    text, kb = await build_admin_sub_screen(bot)
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:sub_set:"))
async def cb_admin_sub_set(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    kind = callback.data.split(":")[2]  # channel | chat
    await state.set_state(AdminStates.waiting_sub_resource)
    await state.update_data(sub_kind=kind)
    label = "Официальный канал Daruv" if kind == "channel" else "Официальный чат Daruv"
    text = (
        f"◇ <b>Настройка: {label}</b>\n"
        f"───────────────\n"
        f"Выбери любой удобный способ:\n"
        f"• Отправь <code>@username</code> или ссылку <code>https://t.me/username</code>\n"
        f"• Для закрытого: <code>-1001234567890 https://t.me/+ссылка</code>\n"
        f"• Или просто <b>перешли сюда пост</b> из этого канала!\n\n"
        f"<i>Не забудь добавить @{BOT_USERNAME} в администраторы канала.</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="adm:sub")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:sub_clear:"))
async def cb_admin_sub_clear(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    kind = callback.data.split(":")[2]
    db.set_setting(f"sub_{kind}_id", None)
    db.set_setting(f"sub_{kind}_url", None)
    await callback.answer("✓ Сброшено")
    text, kb = await build_admin_sub_screen(bot)
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)


@router.message(AdminStates.waiting_sub_resource, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_sub_resource(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    kind = data.get("sub_kind", "channel")

    chat_ident = ""
    url = ""

    # Способ 1: админ переслал пост из канала или чата
    fwd_chat = message.forward_from_chat
    if fwd_chat:
        chat_ident = f"@{fwd_chat.username}" if fwd_chat.username else str(fwd_chat.id)
        if fwd_chat.username:
            url = f"https://t.me/{fwd_chat.username}"
        else:
            with suppress(Exception):
                full_chat = await bot.get_chat(fwd_chat.id)
                if full_chat.invite_link:
                    url = full_chat.invite_link
    else:
        parts = (message.text or "").strip().split(maxsplit=1)
        if not parts:
            await message.answer("○ Отправь @username, ссылку, ID + ссылку или перешли пост из канала.")
            return
        raw_first = parts[0]
        raw_second = parts[1].strip() if len(parts) > 1 else ""
        chat_ident, url = normalize_sub_target(raw_first, raw_second)

    # Проверяем, не прислал ли админ приватную ссылку без ID
    if chat_ident.startswith(("http://", "https://", "t.me/")) and "+" in chat_ident:
        await message.answer(
            "△ <b>Это закрытая ссылка-приглашение.</b>\n"
            "Для закрытого канала/чата нужно указать и ID, и ссылку:\n"
            "<code>-1001234567890 https://t.me/+твоя_ссылка</code>\n"
            "<i>Или просто добавь бота в админы и перешли сюда пост из канала.</i>"
        )
        return

    db.set_setting(f"sub_{kind}_id", chat_ident)
    db.set_setting(f"sub_{kind}_url", url)
    await state.clear()

    ok, diag = await check_bot_resource_access(bot, chat_ident)
    prefix = f"✓ <b>Сохранено!</b> ({diag})" if ok else f"△ <b>Сохранено, но проверь права:</b> {diag}"
    text, kb = await build_admin_sub_screen(bot)
    await render_screen(bot, ADMIN_ID, f"{prefix}\n\n{text}", kb, photo_id=None)


# ---------- TikTok Режим (Студия съёмки роликов PRO) ----------

def build_admin_tiktok_screen() -> tuple[str, InlineKeyboardMarkup]:
    tt = is_tiktok_mode()
    demo = db.get_bool_setting("tiktok_demo_stats", False)
    hide_adm = db.get_bool_setting("tiktok_hide_admin", False)
    preset = get_tiktok_preset()
    text = (
        "◈ <b>Режим записи экрана</b>\n"
        "───────────────\n"
        f"○ Маскировка ID и имён: <b>{'✓ ВКЛ' if tt else '○ ВЫКЛ'}</b>\n"
        f"◇ Демонстрационные цифры ({preset['label']}): <b>{'✓ ВКЛ' if demo else '○ ВЫКЛ'}</b>\n"
        f"◇ Скрыть кнопку админки: <b>{'✓ ВКЛ' if hide_adm else '○ ВЫКЛ'}</b>\n\n"
        "<i>Демонстрационные цифры видит только администратор; реальные данные не меняются.</i>\n"
        "<i>Быстрый вход: <code>/tt</code></i>"
    )
    rows = [
        [styled_btn("Выключить маскировку" if tt else "Включить маскировку",
                    callback_data="adm:tt:toggle:tiktok_mode")],
        [styled_btn(f"Демо-цифры: {'ВКЛ' if demo else 'ВЫКЛ'}", callback_data="adm:tt:toggle:tiktok_demo_stats"),
         styled_btn(f"Пресет: {preset['label']}", callback_data="adm:tt:preset")],
        [styled_btn(f"Скрыть админку: {'ВКЛ' if hide_adm else 'ВЫКЛ'}", callback_data="adm:tt:toggle:tiktok_hide_admin")],
        [styled_btn("Превью подключения", callback_data="adm:preview_connect")],
        [styled_btn("◁ Админ меню", callback_data="admin")],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:tiktok")
async def cb_admin_tiktok(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.clear()
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:tt:toggle:"))
async def cb_admin_tt_toggle(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    field = callback.data.split(":")[3]
    if field in ("tiktok_mode", "tiktok_demo_stats", "tiktok_hide_admin"):
        db.toggle_bool_setting(field)
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer("✓ Обновлено")


@router.callback_query(F.data == "adm:tt:preset")
async def cb_admin_tt_preset(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    order = ["low", "mid", "max"]
    cur = db.get_setting("tiktok_preset", "mid") or "mid"
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "mid"
    db.set_setting("tiktok_preset", nxt)
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer(f"⋆ Пресет: {TIKTOK_PRESETS[nxt]['label']}")


# ---------- Панель экстренных команд и действий ----------

def build_admin_emergency_screen() -> tuple[str, InlineKeyboardMarkup]:
    maint = db.get_bool_setting("maintenance_mode", False)
    text = (
        f"△ <b>Экстренное управление</b>\n"
        f"───────────────\n"
        f"Активных эффектов: <b>{len(ACTIVE_FX_TASKS)}</b>\n"
        f"Режим тех. работ: <b>{'✓ ВКЛ' if maint else '○ ВЫКЛ'}</b>\n\n"
        f"<b>Команды на экстренный случай:</b>\n"
        f"<code>/admin</code> — открыть админку\n"
        f"<code>/reset</code> — сброс FSM и остановка эффектов\n"
        f"<code>/stopall</code> — остановить все эффекты\n"
        f"<code>/maintenance</code> — режим тех. работ\n"
        f"<code>/unmuteall</code> — снять все муты\n"
        f"<code>/giveplus ID ДНИ</code> — выдать Plus\n"
        f"<code>/addbal ID СУММА</code> — изменить баланс\n"
        f"<code>/backup</code> — скачать БД"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("✕ Остановить эффекты", style="danger", callback_data="adm:emerg:stopall"),
                styled_btn("○ Снять все муты", style="danger", callback_data="adm:emerg:unmuteall"),
            ],
            [
                styled_btn(
                    "✓ Выкл тех. работы" if maint else "△ Вкл тех. работы",
                    style="success" if maint else "danger",
                    callback_data="adm:emerg:maint",
                ),
                styled_btn("◇ Бэкап БД", style="primary", callback_data="adm:emerg:backup"),
            ],
            [styled_btn("◁ Админ меню", callback_data="admin")],
        ]
    )
    return text, kb


@router.callback_query(F.data == "adm:emerg")
async def cb_admin_emerg(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    text, kb = build_admin_emergency_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:emerg:"))
async def cb_admin_emerg_action(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    action = callback.data.split(":")[2]

    if action == "stopall":
        cancelled = 0
        for key, task in list(ACTIVE_FX_TASKS.items()):
            if not task.done():
                task.cancel()
                cancelled += 1
            ACTIVE_FX_TASKS.pop(key, None)
        await callback.answer(f"✓ Остановлено эффектов: {cancelled}", show_alert=True)
    elif action == "unmuteall":
        cancel_mute_operations()
        cnt = db.clear_all_mutes()
        await callback.answer(f"✓ Снято мутов: {cnt}", show_alert=True)
    elif action == "maint":
        st = db.toggle_bool_setting("maintenance_mode")
        await callback.answer("△ Тех. работы ВКЛ" if st else "✓ Тех. работы ВЫКЛ", show_alert=True)
    elif action == "backup":
        try:
            path = await asyncio.to_thread(create_database_backup_if_due, True)
            if not path:
                raise RuntimeError("Архив не создан")
            await bot.send_document(
                chat_id=ADMIN_ID,
                document=FSInputFile(path),
                caption="▧ Резервная копия Daruv: база и загруженные файлы. Сохрани архив отдельно от хостинга.",
            )
            await callback.answer("✓ Копия отправлена")
        except Exception:
            logger.exception("Не удалось создать резервную копию из админ-панели")
            await callback.answer("✕ Не удалось создать копию", show_alert=True)

    text, kb = build_admin_emergency_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)


# ---------- Рассылка ----------

@router.callback_query(F.data == "adm:broadcast")
async def cb_admin_broadcast(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.set_state(AdminStates.waiting_broadcast)
    text = (
        "▷ <b>Рассылка пользователям</b>\n"
        "───────────────\n"
        "Отправь текст или фото с подписью для рассылки всем пользователям бота."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="admin")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_broadcast, F.from_user.id == ADMIN_ID)
async def on_admin_broadcast_send(message: Message, bot: Bot, state: FSMContext) -> None:
    """Отправляет одну копию сообщения каждому пользователю, максимум 7000 получателей."""
    await state.clear()

    # get_all_user_ids() возвращает уникальные user_id из таблицы users.
    all_user_ids = list(dict.fromkeys(db.get_all_user_ids()))
    user_ids = all_user_ids[:MAX_BROADCAST_RECIPIENTS]
    skipped_limit = max(0, len(all_user_ids) - len(user_ids))

    sent_ok = 0
    blocked_or_failed = 0
    flood_waits = 0

    for uid in user_ids:
        try:
            await message.copy_to(chat_id=uid)
            sent_ok += 1
        except TelegramRetryAfter as exc:
            # При flood-wait сообщение ещё не принято Telegram — ждём и повторяем
            # только эту отправку, чтобы не создавать дубликаты в остальных чатах.
            flood_waits += 1
            await asyncio.sleep(min(float(exc.retry_after), 60.0))
            try:
                await message.copy_to(chat_id=uid)
                sent_ok += 1
            except Exception:
                blocked_or_failed += 1
        except (TelegramForbiddenError, TelegramBadRequest):
            # Пользователь заблокировал бота или чат больше недоступен.
            blocked_or_failed += 1
        except Exception:
            # Сетевые/непредвиденные ошибки не повторяем: результат запроса
            # может быть неизвестен, а повтор способен создать дубликат.
            blocked_or_failed += 1

        await asyncio.sleep(BROADCAST_DELAY_SECONDS)

    await safe_delete_message(bot, ADMIN_ID, message.message_id)
    text, kb = build_admin_home()
    details = (
        f"✓ <b>Рассылка завершена.</b>\n"
        f"Отправлено: <b>{sent_ok}</b> из {len(user_ids)}.\n"
        f"Ошибки/недоступные чаты: <b>{blocked_or_failed}</b>."
    )
    if skipped_limit:
        details += f"\nЛимит 7000: пропущено <b>{skipped_limit}</b>."
    if flood_waits:
        details += f"\nОжиданий Telegram: <b>{flood_waits}</b>."
    await render_screen(
        bot,
        ADMIN_ID,
        f"{details}\n\n{text}",
        kb,
        photo_id=None,
    )


# ----------------------------------------------------------------------------
# 7. КНОПКА «РАЗМУТИТЬ» ВНУТРИ ЛИЧНОГО ЧАТА
# ----------------------------------------------------------------------------

@router.callback_query(F.data.startswith("unmute:"))
async def cb_inline_unmute(callback: CallbackQuery, bot: Bot) -> None:
    parts = (callback.data or "").split(":")
    try:
        if len(parts) not in (3, 4) or parts[0] != "unmute":
            raise ValueError
        owner_id, chat_id = int(parts[1]), int(parts[2])
    except (TypeError, ValueError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    if callback.from_user.id != owner_id:
        await callback.answer("Снять мут может только владелец чата.", show_alert=True)
        return
    message = callback.message
    user = db.get_user(owner_id)
    bc_id = user["business_connection_id"] if user else None
    mute = db.get_mute(owner_id, chat_id)
    if (not user or not user["is_connected"] or not bc_id or not message or not mute
            or getattr(getattr(message, "chat", None), "id", None) != chat_id
            or getattr(message, "business_connection_id", None) != bc_id
            or getattr(message, "message_id", None) != mute["notice_msg_id"]
            or (len(parts) == 4 and parts[3] != mute["revision"])):
        await callback.answer("Эта карточка мута уже неактивна.", show_alert=True)
        return
    # Old three-part buttons remain valid only when bound to the exact active card.
    cancel_mute_operations(owner_id, chat_id)
    db.remove_mute(owner_id, chat_id)
    await callback.answer("Мут снят.")
    await _discard_mute_notice(bot, bc_id, mute["notice_msg_id"])


# ----------------------------------------------------------------------------
# 8. ОБРАБОТКА СООБЩЕНИЙ В ПОДКЛЮЧЁННЫХ ЧАТАХ (КОМАНДЫ, МУТ, АНТИМУТ, КЭШ)
# ----------------------------------------------------------------------------

async def send_temp_business_notice(
    bot: Bot, bc_id: str, chat_id: int, text: str, delay: float = 4.0
) -> None:
    """Отправляет короткое уведомление в бизнес-чат и сам удаляет его (без мусора)."""
    _wm_token = _WM_SKIP.set(True)  # служебные уведомления без подписи
    try:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text,
            business_connection_id=bc_id,
        )
        await asyncio.sleep(delay)
        mark_self_deleted(bc_id, sent.message_id)
        with suppress(Exception):
            await bot.delete_business_messages(
                business_connection_id=bc_id,
                message_ids=[sent.message_id],
            )
    except Exception:
        pass
    finally:
        _WM_SKIP.reset(_wm_token)


def _format_elapsed_ru(seconds: int) -> str:
    """Форматирует длительность отсутствия для .afk."""
    seconds = max(0, seconds)
    if seconds < 60:
        return f"{seconds} сек."
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} мин."
    hours = minutes // 60
    rem_min = minutes % 60
    if hours < 24:
        return f"{hours} ч. {rem_min} мин." if rem_min else f"{hours} ч."
    days = hours // 24
    return f"{days} дн. {hours % 24} ч."


async def _safe_edit_business(
    bot: Bot, bc_id: str, chat_id: int, message_id: int, text: str
) -> bool:
    """Respect Telegram rate limits. A stopped or stale animation is never restarted."""
    for attempt in range(2):
        try:
            await bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text,
                business_connection_id=bc_id, disable_web_page_preview=True,
            )
            return True
        except TelegramRetryAfter as exc:
            if attempt or exc.retry_after > 10:
                return False
            await asyncio.sleep(exc.retry_after + 0.3)
        except TelegramBadRequest as exc:
            return "message is not modified" in str(exc).lower()
        except Exception:
            return False
    return False


def _register_fx_task(owner_id: int, chat_id: int, coro: Any) -> None:
    """One effect per owner and chat. Cancelling before its first tick is safe."""
    key = (owner_id, chat_id)
    old = ACTIVE_FX_TASKS.get(key)
    if old and not old.done():
        old.cancel()

    def finish(task: asyncio.Task) -> None:
        if ACTIVE_FX_TASKS.get(key) is task:
            ACTIVE_FX_TASKS.pop(key, None)
        if task.cancelled():
            return
        if error := task.exception():
            logger.debug("Ошибка в FX-задаче (%s)", type(error).__name__)
        elif task.result() is True:
            _tool_used(owner_id)

    task = asyncio.create_task(coro)
    ACTIVE_FX_TASKS[key] = task
    task.add_done_callback(finish)


async def _play_frames(
    bot: Bot, bc_id: str, chat_id: int, frames: list[str], delay: float
) -> bool:
    sent = await bot.send_message(
        chat_id=chat_id, text=frames[0], business_connection_id=bc_id, disable_web_page_preview=True,
    )
    for frame in frames[1:]:
        await asyncio.sleep(delay)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, frame):
            return False
    return True


async def run_fake_action(bot: Bot, bc_id: str, chat_id: int, mode: str) -> bool:
    """Бесплатный эффект: статус «печатает / ГС / кружок» около 30 секунд."""
    action_map = {
        "typing": "typing",
        "печать": "typing",
        "voice": "record_voice",
        "гс": "record_voice",
        "video": "record_video_note",
        "кружок": "record_video_note",
    }
    action = action_map.get(mode.lower().strip(), "typing")
    sent = False
    for _ in range(7):
        with suppress(Exception):
            await bot.send_chat_action(
                chat_id=chat_id,
                action=action,
                business_connection_id=bc_id,
            )
            sent = True
        await asyncio.sleep(4.2)
    return sent


async def run_dox_prank(bot: Bot, bc_id: str, chat_id: int, target_label: str) -> bool:
    """Киношный вымышленный терминал: никаких запросов и персональных данных."""
    target = html.escape(target_label[:80])
    head = "◈ <b>DARUV // BLACK BOX</b>\n<b>ПРАНК / СИМУЛЯЦИЯ</b>\n───────────────\n"
    frames = [
        head + f"Сценарий для <b>{target}</b>\n\n<code>&gt; ВХОДЯЩИЙ СИГНАЛ…\n&gt; канал D-07 открыт\n[░░░░░░░░░░] 00%</code>",
        head + "<b>СИГНАЛ ПЕРЕХВАЧЕН</b>\n\n<code>&gt; эхо: 07 / 19 / 31\n&gt; собираю цепь фрагментов\n[██░░░░░░░░] 23%</code>",
        head + "<b>ТЁМНЫЙ АРХИВ // D-07</b>\n\n<code>▒░ 7A · FF · 03 · 9C ░▒\n&gt; зашифрованный слой найден\n[█████░░░░░] 51%</code>",
        head + "<b>△ КРИТИЧЕСКИЙ ПОРОГ</b>\n\n<code>&gt; защита макета: 02%\n&gt; второй контур отключён\n[████████░░] 84%</code>",
        head + "<b>ДОСЬЕ ГОТОВО К ОТКРЫТИЮ</b>\n\n<code>&gt; последний фрагмент…\n████ ▒▒▒▒ ████ ░░░░\n[█████████░] 99%</code>",
        head + f"◉ <b>BLACK BOX РАСКРЫТ</b>\n\nОбъект сцены: <b>{target}</b>\nАрхив: <code>DARUV-07 / FICTION</code>\n<code>[██████████] 100%</code>\n\n<i>Это пранк. Реального поиска и личных данных здесь нет.</i>",
    ]
    return await _play_frames(bot, bc_id, chat_id, frames, 1.0)


async def run_snos_prank(bot: Bot, bc_id: str, chat_id: int, target_label: str, reason: str) -> bool:
    """Напряжённая сцена разрушения виртуального щита, без действий с аккаунтом."""
    target = html.escape(target_label[:80])
    plot = html.escape((reason or "Испытание виртуального щита")[:160])
    head = "△ <b>DARUV // RED PROTOCOL</b>\n<b>ПРАНК / СИМУЛЯЦИЯ</b>\n───────────────\n"
    frames = [
        head + f"Сценарий для <b>{target}</b>\nСюжет: <i>{plot}</i>\n\n<code>&gt; виртуальный контур создан\n[░░░░░░░░░░] 00%</code>",
        head + "<b>КРАСНЫЙ ПРОТОКОЛ АКТИВЕН</b>\n\n<code>&gt; давление на щит: 21%\n&gt; первый рубеж пройден\n[██░░░░░░░░] 21%</code>",
        head + "<b>△ КОНТУР НЕСТАБИЛЕН</b>\n\n<code>СЕКТОР A  ████  OFFLINE\nСЕКТОР B  ▓▓▒░  WARNING\n[█████░░░░░] 57%</code>",
        head + "<b>КРИТИЧЕСКАЯ НАГРУЗКА</b>\n\n<code>&gt; виртуальный щит: 03%\n&gt; финальный импульс готов\n[████████░░] 86%</code>",
        head + "<b>ИМПУЛЬС // 03 · 02 · 01</b>\n\n<code>▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓\n&gt; разрыв контура…\n[█████████░] 99%</code>",
        head + f"◈ <b>ВИРТУАЛЬНЫЙ КОНТУР ОБРУШЕН</b>\n\nСценарий для <b>{target}</b> завершён.\n<code>[██████████] 100%</code>\n\n<i>Это пранк. Аккаунт в порядке: жалобы не отправлялись, блокировок нет.</i>",
    ]
    return await _play_frames(bot, bc_id, chat_id, frames, 1.0)


async def schedule_secret_delete(
    bot: Bot, bc_id: str, message_id: int, delay_sec: int
) -> None:
    """Команда .secret — автоматически удаляет сообщение владельца через delay_sec секунд."""
    await asyncio.sleep(delay_sec)
    mark_self_deleted(bc_id, message_id)
    with suppress(Exception):
        await bot.delete_business_messages(
            business_connection_id=bc_id,
            message_ids=[message_id],
        )


async def send_saved_copy_to_owner(
    bot: Bot, owner_id: int, target_msg: Message, chat_peer_label: str
) -> bool:
    """Команда .save — сохраняет выбранное сообщение или медиа в ЛС владельца с ботом."""
    ts = datetime.now().strftime("%d.%m.%Y %H:%M")
    header = (
        f"◇ <b>Сохранённое сообщение (.save)</b>\n"
        f"───────────────\n"
        f"○ Чат: <b>{html.escape(chat_peer_label)}</b> · <code>{ts}</code>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Удалить сейв", style="danger", callback_data="delete_this")]]
    )
    try:
        await relay_media_message(bot, target_msg, owner_id, header, kb)
        return True
    except Exception as e:
        logger.debug("Ошибка .save: %s", e)
        return False


# ============================================================================
# КАТАЛОГ КОМАНД · бесплатные эффекты и инструменты Plus
# ============================================================================

FREE_EFFECT_ALIASES: dict[str, str] = {
    ".troll": "troll", ".тролль": "troll",
    ".haha": "haha", ".хаха": "haha",
    ".dox": "dox", ".докс": "dox",
    ".snos": "snos", ".снос": "snos",
    ".fake": "fake", ".фейк": "fake",
    ".spam": "spam", ".спам": "spam",
}

PACK_ALIASES: dict[str, str] = {
    ".tr": "tr", ".перевод": "tr",
    ".tts": "tts", ".голос": "tts",
    ".stt": "stt", ".расшифровка": "stt",
    ".export": "export", ".экспорт": "export",
    ".photo": "photo", ".фото": "photo",
    ".geo": "geo", ".гео": "geo",
}

PACK_TZ_DEFAULT: int = 3  # UTC+3 по умолчанию для .night / .bday / .stats
PACK_COOLDOWN: dict[tuple, float] = {}

KNOWN_OWNER_CMDS: tuple[str, ...] = tuple(sorted(
    set(PACK_ALIASES) | set(FREE_EFFECT_ALIASES) | {
        ".mute", ".мут", ".unmute", ".размут", ".stop", ".стоп",

        ".react", ".реакция", ".save", ".сейв", ".antimute", ".антимут", ".clear", ".очистить",
    }, key=len, reverse=True,
))
# ============================================================================
# БЕСПЛАТНЫЕ ИНСТРУМЕНТЫ И СТАТИЧЕСКИЕ ИГРОВЫЕ ОТВЕТЫ
# ============================================================================

from datetime import UTC, timedelta, timezone

import daruv_commands as chat_tools
import daruv_voice as voice_tools

FREE_ALIASES: dict[str, str] = {
    ".time": "time", ".время": "time",
    ".pass": "pass", ".пароль": "pass",
    **chat_tools.ALIASES,
}
_RU_DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
_RU_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]
_QUOTE_SLOTS = asyncio.Semaphore(2)


def _free_now(arg: str) -> tuple[datetime, str] | None:
    try:
        return chat_tools.local_time(arg)
    except chat_tools.UsageError:
        return None


async def _send_private_password(bot: Bot, owner_id: int, arg: str) -> bool:
    """Deliver only in the owner's private bot chat, including all errors."""
    import string
    if arg and not re.fullmatch(r"[0-9]{1,2}", arg):
        await _pk_dm(bot, owner_id, "Выбери длину от 8 до 64 символов, например <code>.pass 24</code>.")
        return False
    length = max(8, min(64, int(arg) if arg else 16))
    groups = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%*-_+=?")
    alphabet = "".join(groups)
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(ch in group for ch in password) for group in groups):
            break
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        styled_btn("Скопировать", copy_text=CopyTextButton(text=password)),
        styled_btn("Удалить", callback_data="delete_this"),
    ]])
    try:
        await bot.send_message(
            chat_id=owner_id,
            text=(f"🔐 <b>Пароль · {length} симв.</b>\n<tg-spoiler>{html.escape(password)}</tg-spoiler>\n"
                  "<i>Только в этом чате. Сохрани в менеджере паролей и удали сообщение.</i>"),
            reply_markup=keyboard, protect_content=True,
        )
    except Exception as exc:
        logger.warning("Не удалось отправить пароль (%s)", type(exc).__name__)
        return False
    return True


# Telegram file IDs are scoped to a bot. Reuse only this public, uncaptioned asset.
_HUG_FILES: dict[int, str] = {}


async def _send_hug(bot: Bot, chat_id: int, caption: str, extra: dict) -> bool:
    cached = _HUG_FILES.get(bot.id)
    for file_id in ((cached, None) if cached else (None,)):
        try:
            sent = await bot.send_animation(
                chat_id=chat_id, animation=file_id or BufferedInputFile(miniappdaruv.HUG_MP4, "daruv-hug.mp4"),
                caption=caption, width=480, height=480, duration=3, **extra,
            )
        except TelegramBadRequest as exc:
            # Retry a rejected cached ID only. A timeout may already have reached the chat.
            if file_id and any(s in str(exc).casefold() for s in ("file id", "file_id", "file identifier", "file reference")):
                _HUG_FILES.pop(bot.id, None)
                continue
            return False
        new_id = getattr(getattr(sent, "animation", None), "file_id", None)
        if isinstance(new_id, str) and new_id:
            _HUG_FILES[bot.id] = new_id
        return True
    return False


async def handle_free_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str | None, chat_id: int,
    name: str, arg: str, peer_label: str,
) -> bool:
    """One local answer per command. Usage hints and passwords go only to the owner."""
    if name == "pass":
        return await _send_private_password(bot, owner_id, arg.strip())
    extra = {"business_connection_id": bc_id} if bc_id else {}
    if name == "time":
        result = _free_now(arg)
        if result is None:
            await _pk_dm(bot, owner_id, "Не узнал город или часовой пояс. Попробуй "
                         "<code>.время Новая Зеландия</code> или <code>.time UTC+3</code>.")
            return False
        now, label = result
        output = (f"🕒 <b>{now:%H:%M}</b> · {html.escape(label)}\n"
                  f"{now.day} {_RU_MONTHS[now.month-1]} {now.year}, {_RU_DAYS[now.weekday()]}")
    else:
        reply = message.reply_to_message
        source = ""
        if reply and not reply.has_protected_content and reply.chat.id == chat_id:
            source = (reply.text or reply.caption or "").strip()
        try:
            output = chat_tools.render(name, arg, reply=source)
        except chat_tools.UsageError as exc:
            await _pk_dm(bot, owner_id, chat_tools.usage(name, exc))
            return False
        if name == "hug" and await _send_hug(bot, chat_id, output, extra):
            return True
        if name == "quote":
            async with _QUOTE_SLOTS:
                card = await asyncio.to_thread(render_quote_png, arg.strip() or source, "")
            if card:
                await bot.send_photo(chat_id=chat_id, photo=BufferedInputFile(card, "daruv-quote.png"), **extra)
                return True
    await bot.send_message(chat_id=chat_id, text=output, disable_web_page_preview=True, **extra)
    return True


def _is_private_tool(message: Message) -> bool:
    text = (message.text or "").strip()
    return text.startswith(".") and split_owner_command(normalize_dot_command(text))[0] in FREE_ALIASES


@router.message(StateFilter(None), F.chat.type == "private", _is_private_tool)
async def private_free_command(message: Message, bot: Bot) -> None:
    user = message.from_user
    if not user or user.is_bot:
        return
    if is_maintenance_blocked(user.id):
        await message.answer("Идёт обновление. Попробуй позже.")
        return
    db.upsert_user(user.id, user.username, user.full_name)
    sub_ok, missing = await check_user_subscriptions(bot, user.id)
    if not sub_ok:
        text, keyboard, photo = build_sub_gate_screen(missing)
        await render_screen(bot, user.id, text, keyboard, photo_id=photo)
        return
    cmd, arg = split_owner_command(normalize_dot_command(message.text.strip()))
    try:
        if await handle_free_command(bot, message, user.id, None, user.id, FREE_ALIASES[cmd], arg, ""):
            _tool_used(user.id)
    except TelegramRetryAfter:
        return  # Do not issue a second request while Telegram is limiting this chat.
    except Exception as exc:
        logger.warning("Ошибка команды %s (%s)", cmd, type(exc).__name__)
        await _pk_dm(bot, user.id, "Не удалось отправить ответ. Попробуй позже или открой /help.")


_KNOWN_CMD_SET = frozenset(KNOWN_OWNER_CMDS) | frozenset(FREE_ALIASES) | frozenset(reminders.ALIASES)


def normalize_dot_command(text: str) -> str:
    """". mute 10m" -> ".mute 10m": убираем пробелы между точкой и командой (если это известная команда)."""
    m = re.match(r"^\.\s+(\S.*)$", text, re.DOTALL)
    if not m:
        return text
    candidate = "." + m.group(1)
    cmd, _ = split_owner_command(candidate)
    extra = ("DL_ALIASES",)
    known = cmd in _KNOWN_CMD_SET or any(cmd in globals().get(n, {}) for n in extra)
    return candidate if known else text


def split_owner_command(raw_text: str) -> tuple[str, str]:
    """Разбор команды: работает и с пробелом (.mute 10m), и без него (.mute10m)."""
    parts = raw_text.split(maxsplit=1)
    if not parts:
        return "", ""
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    if cmd in _KNOWN_CMD_SET or any(
        cmd in globals().get(n, {}) for n in ("DL_ALIASES",)
    ):
        return cmd, arg
    for known in KNOWN_OWNER_CMDS:
        if cmd.startswith(known) and len(cmd) > len(known):
            rest = parts[0][len(known):]
            # Склеенный числовой аргумент (.mute10m) допустим. Произвольный
            # буквенный хвост — другая команда: .ttstory не должна стать .tts.
            if rest[0].isdigit() or not rest[0].isalpha():
                return known, (rest + (" " + arg if arg else "")).strip()
    return cmd, arg


def _pack_init_tables() -> None:
    db.conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS pk_scheduled (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            text TEXT NOT NULL, run_at INTEGER NOT NULL, kind TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pk_autoreply (
            owner_id INTEGER NOT NULL, keyword TEXT NOT NULL, reply TEXT NOT NULL,
            PRIMARY KEY (owner_id, keyword)
        );
        CREATE TABLE IF NOT EXISTS pk_greet (owner_id INTEGER PRIMARY KEY, text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pk_greeted (
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            PRIMARY KEY (owner_id, chat_id)
        );
        CREATE TABLE IF NOT EXISTS pk_night (
            owner_id INTEGER PRIMARY KEY, start_h INTEGER NOT NULL, end_h INTEGER NOT NULL,
            tz INTEGER NOT NULL, text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pk_tpl (
            owner_id INTEGER NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY (owner_id, name)
        );
        CREATE TABLE IF NOT EXISTS pk_bday (
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL, label TEXT DEFAULT '',
            day INTEGER NOT NULL, month INTEGER NOT NULL, text TEXT DEFAULT '',
            last_year INTEGER DEFAULT 0, PRIMARY KEY (owner_id, chat_id)
        );
        CREATE TABLE IF NOT EXISTS pk_watch (
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            PRIMARY KEY (owner_id, chat_id)
        );
        CREATE TABLE IF NOT EXISTS pk_names (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            username TEXT DEFAULT '', name TEXT DEFAULT '', seen_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pk_stats (
            owner_id INTEGER NOT NULL, chat_id INTEGER NOT NULL, day TEXT NOT NULL,
            hour INTEGER NOT NULL, mine INTEGER NOT NULL, cnt INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (owner_id, chat_id, day, hour, mine)
        );
        CREATE TABLE IF NOT EXISTS pk_prank_links (
            token TEXT PRIMARY KEY,
            owner_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            used_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_pk_prank_owner ON pk_prank_links(owner_id, created_at);
        CREATE TABLE IF NOT EXISTS pk_share_links (
            token TEXT PRIMARY KEY,
            owner_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('photo','geo')),
            created_at INTEGER NOT NULL,
            used_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_pk_share_owner ON pk_share_links(owner_id, created_at);
        """
    )
    db.conn.commit()


_pack_init_tables()
reminders.init(db.conn)
daruv_auto.init_schema(db.conn)
partners.init(db.conn)
prefs.ensure(db.conn)
retention.setup(db.conn)
acquisition.setup(db.conn)


# ---------- общие помощники ----------

def _pk_local_now(tz: int = PACK_TZ_DEFAULT) -> datetime:
    return datetime.fromtimestamp(time.time(), timezone(timedelta(hours=tz)))


def _pk_note(bot: Bot, bc_id: str, chat_id: int, text: str, delay: float = 4.0) -> None:
    if bc_id:
        asyncio.create_task(send_temp_business_notice(bot, bc_id, chat_id, text, delay=delay))
    else:
        asyncio.create_task(bot.send_message(chat_id, text))


async def _pk_dm(bot: Bot, owner_id: int, text: str) -> None:
    with suppress(Exception):
        await bot.send_message(owner_id, text)


async def _pk_say(
    bot: Bot, bc_id: str, chat_id: int, text: str, reply_to: int | None = None
) -> Message | None:
    kwargs: dict[str, Any] = {}
    if reply_to:
        kwargs["reply_to_message_id"] = reply_to
    try:
        return await bot.send_message(
            chat_id=chat_id, text=text, business_connection_id=bc_id, **kwargs
        )
    except TelegramBadRequest:
        if reply_to:  # исходное сообщение могло быть удалено — отправляем без ответа
            return await bot.send_message(
                chat_id=chat_id, text=text, business_connection_id=bc_id
            )
        raise


def _pk_cooldown(key: tuple, seconds: float) -> bool:
    """Expire stale limits without letting the map grow indefinitely."""
    now = time.monotonic()
    if PACK_COOLDOWN.get(key, 0.0) > now:
        return False
    if len(PACK_COOLDOWN) >= 4096:
        for stale in [k for k, expires in PACK_COOLDOWN.items() if expires <= now]:
            PACK_COOLDOWN.pop(stale, None)
        if len(PACK_COOLDOWN) >= 4096:
            return False
    PACK_COOLDOWN[key] = now + seconds
    return True


def _pk_have(*modules: str) -> str | None:
    for m in modules:
        if importlib.util.find_spec(m) is None:
            return m
    return None


def _pk_ffmpeg() -> str | None:
    import shutil
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        return None


# ---------- безопасный калькулятор ----------

safe_calc = chat_tools.safe_calc


# ---------- красивые шрифты ----------

_FONT_RANGES: dict[str, tuple[int, int, int]] = {
    # name: (upper_start, lower_start, digit_start или 0)
    "bold": (0x1D400, 0x1D41A, 0x1D7CE),
    "italic": (0x1D434, 0x1D44E, 0),
    "bolditalic": (0x1D468, 0x1D482, 0),
    "script": (0x1D4D0, 0x1D4EA, 0),
    "gothic": (0x1D56C, 0x1D586, 0),
    "double": (0x1D538, 0x1D552, 0x1D7D8),
    "mono": (0x1D670, 0x1D68A, 0x1D7F6),
    "bubble": (0x24B6, 0x24D0, -1),
    "wide": (0xFF21, 0xFF41, 0xFF10),
}
_FONT_HOLES: dict[str, dict[str, str]] = {
    "italic": {"h": "ℎ"},
    "double": {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"},
}
_SMALLCAPS = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"))
FONT_NAMES: list[str] = list(_FONT_RANGES) + ["smallcaps"]


def stylize_text(style: str, text: str) -> str:
    out: list[str] = []
    for ch in text:
        if style == "smallcaps":
            out.append(_SMALLCAPS.get(ch.lower(), ch) if ch.isascii() and ch.isalpha() else ch)
            continue
        up, lo, dg = _FONT_RANGES[style]
        if ch in _FONT_HOLES.get(style, {}):
            out.append(_FONT_HOLES[style][ch])
        elif "A" <= ch <= "Z":
            out.append(chr(up + ord(ch) - 65))
        elif "a" <= ch <= "z":
            out.append(chr(lo + ord(ch) - 97))
        elif "0" <= ch <= "9" and dg:
            if dg == -1:
                out.append("⓪" if ch == "0" else chr(0x2460 + int(ch) - 1))
            else:
                out.append(chr(dg + int(ch)))
        elif ch == " " and style == "wide":
            out.append("\u3000")
        else:
            out.append(ch)
    return "".join(out)


# ---------- картинка-цитата ----------

def render_quote_png(text: str, author: str = "") -> bytes | None:
    """Use Telegram's native blockquote if Pillow or a suitable font is missing."""
    try:
        return chat_tools.quote_card(text, miniappdaruv.LOGO_DATA, author)
    except (ImportError, OSError, ValueError, AttributeError):
        return None


# ---------- хуки на входящие / исходящие сообщения ----------

async def deliver_auto_reply(bot, owner_id, chat_id, bc_id, due_ts, text):
    try:
        await _pk_say(bot, bc_id, chat_id, html.escape(text))
    except TelegramRetryAfter as exc:
        daruv_auto.auto_retry(db.conn, owner_id, chat_id, due_ts, int(time.time()) + max(1, int(exc.retry_after)))
    except Exception as exc:
        logger.warning("Auto reply delivery failed (%s)", type(exc).__name__)


async def pack_on_peer_message(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int, ctype: str, content: str
) -> None:
    sender = message.from_user
    if not sender or getattr(message, "sender_business_bot", None) or getattr(sender, "is_bot", False):
        return
    plus = db.has_plus(owner_id)
    mode = daruv_auto.auto_mode(db.conn, owner_id)
    if chat_id > 0 and sender.id == chat_id:
        if plus and daruv_auto.auto_is_inactive(db.conn, owner_id, mode):
            now = int(time.time())
            if daruv_auto.auto_queue(db.conn, owner_id, chat_id, bc_id, now, immediate=True):
                await deliver_auto_reply(bot, owner_id, chat_id, bc_id, now, mode["text"])
            return
        if mode["delayed"]:
            daruv_auto.auto_queue(db.conn, owner_id, chat_id, bc_id)
            return
# ---------- планировщик (.later / .remind / .bday) ----------

async def deliver_scheduled(bot: Bot, now: int) -> None:
    baseline, started = now, time.monotonic()
    for _ in range(20):
        now = baseline + int(time.monotonic() - started)
        row = reminders.claim_due(db.conn, now)
        if row is None:
            return
        retry_at = None
        try:
            uid = row["owner_id"]
            if row["kind"] == "remind":
                await bot.send_message(uid, reminders.render(row["text"], row["run_at"], now), disable_web_page_preview=True)
            elif row["kind"] == "later" and now - row["run_at"] < 86400:
                owner = db.get_user(uid)
                if owner and owner["is_connected"] and owner["business_connection_id"] and not is_maintenance_blocked(uid):
                    await bot.send_message(chat_id=row["chat_id"], text=html.escape(row["text"]),
                                           business_connection_id=owner["business_connection_id"])
        except (TelegramForbiddenError, TelegramBadRequest):
            logger.warning("Недоступен получатель задания %s", row["id"])
        except Exception as exc:
            if row["attempts"] < 9 and (row["kind"] == "remind" or now - row["run_at"] < 86400):
                retry_at = now + max(int(getattr(exc, "retry_after", 0)) + 1, min(3600, 15 * 2**row["attempts"]))
            logger.warning("Доставка задания %s: %s", row["id"], type(exc).__name__)
        reminders.finish(db.conn, row, retry_at)
        if retry_at:
            return


async def maintenance_loop(bot: Bot) -> None:
    """Backup and subscription reminders must not delay scheduled messages."""
    while True:
        try:
            history.prune(db.conn)
            newcomers.clean()
            await billing_reminders(bot)
            await offer_reminders(bot)
        except Exception as exc:
            logger.warning("Не удалось обновить напоминания Plus (%s)", type(exc).__name__)
        try:
            await asyncio.to_thread(create_database_backup_if_due)
        except Exception:
            logger.exception("Не удалось создать ежедневную резервную копию Daruv")
        await asyncio.sleep(60)


async def pack_scheduler_loop(bot: Bot) -> None:
    last_day = ""
    while True:
        try:
            now = int(time.time())
            for uid, chat_id, bc_id, due_ts in daruv_auto.auto_due(db.conn, now):
                mode = daruv_auto.auto_mode(db.conn, uid)
                owner = db.get_user(uid)
                enabled = mode["delayed"] or (db.has_plus(uid) and daruv_auto.auto_is_inactive(db.conn, uid, mode))
                valid = (enabled and owner and owner["business_connection_id"] == bc_id
                         and not db.get_mute(uid, chat_id) and not is_maintenance_blocked(uid))
                if daruv_auto.auto_claim(db.conn, uid, chat_id, due_ts) and valid:
                    await deliver_auto_reply(bot, uid, chat_id, bc_id, due_ts, mode["text"])
            await deliver_scheduled(bot, int(time.time()))

            # дни рождения: каждый день после 09:00 по местному времени
            local = _pk_local_now()
            today = local.strftime("%Y-%m-%d")
            if local.hour >= 9:
                for b in db.conn.execute(
                    "SELECT * FROM pk_bday WHERE day=? AND month=? AND last_year<>?",
                    (local.day, local.month, local.year),
                ).fetchall():
                    db.conn.execute(
                        "UPDATE pk_bday SET last_year=? WHERE owner_id=? AND chat_id=?",
                        (local.year, b["owner_id"], b["chat_id"]),
                    )
                    db.conn.commit()
                    owner = db.get_user(b["owner_id"])
                    if not owner or not db.has_plus(b["owner_id"]):
                        continue
                    name = b["label"] or ""
                    greet = (b["text"] or "С днём рождения, {name}! 🎉 Желаю ярких эмоций, крепкого здоровья и исполнения желаний!").replace("{name}", name)
                    status = "Чат отключён. Поздравь вручную."
                    if owner["is_connected"] and owner["business_connection_id"]:
                        try:
                            await bot.send_message(
                                chat_id=b["chat_id"], text=html.escape(greet),
                                business_connection_id=owner["business_connection_id"],
                            )
                        except Exception as exc:
                            status = "Доставка не подтверждена. Проверь переписку."
                            logger.warning("Поздравление не подтверждено (%s)", type(exc).__name__)
                        else:
                            status = "Поздравление отправлено."
                    await _pk_dm(bot, b["owner_id"], f"◈ <b>День рождения · {html.escape(name)}</b>\n{status}")

            if today != last_day:  # раз в сутки чистим старую статистику
                last_day = today
                old = datetime.fromtimestamp(time.time() - 60 * 86400, UTC).strftime("%Y-%m-%d")
                with db.conn:
                    db.conn.execute("DELETE FROM pk_stats WHERE day < ?", (old,))
                    db.conn.execute("DELETE FROM dl_usage WHERE day < ?", (old,))
                    db.conn.execute("DELETE FROM billing_notices WHERE ts<?", (now - 14*86400,))
                    db.conn.execute("DELETE FROM pk_share_links WHERE created_at<?", (now - 30*86400,))
                    db.conn.execute("DELETE FROM daruv_auto_pending WHERE due_ts<?", (now - 86400,))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Ошибка планировщика (%s)", type(exc).__name__)
        await asyncio.sleep(5)


# ---------- .haha / .troll (шуточные эффекты) ----------

TROLL_LINES: list[str] = [
    "Ты как Wi-Fi в метро: вроде есть, а толку ноль 📶",
    "Ты такой медленный, что загрузка на 99% тебя обгоняет 🐌",
    "Твоя уверенность как зарядка на 1%: ничем не подкреплена 🔋",
    "Ты как капча: все раздражаются, но терпят 🤖",
    "Твои шутки как обновления Windows: долго, неожиданно и никому не нужно 💻",
    "Ты как понедельник: никто не рад тебя видеть 😴",
    "Если бы лень была олимпийским видом, ты бы проспал награждение 🥇",
    "Ты как пароль 123456: все знают, что ты слабый 🔓",
    "Ты как реклама перед видео: никто не просил, но ты тут 📺",
    "У тебя режим энергосбережения включён не только в телефоне 🧠",
    "Ты как тормозящий лифт: вроде едешь, но все уже давно опоздали 🛗",
    "Ты как вайфай-пароль на стикере: все видят, но никому не интересно 📎",
    "Твой скилл как у бота на лёгком уровне: ходишь кругами и делаешь вид 🎮",
    "Ты как уведомление «обновите приложение»: вечно мешаешь и вечно откладывают 📲",
    "Ты такой душный, что кондиционер в шоке 🥵",
    "Не обижайся, я просто тролль, а ты идеальная мишень 😈",
]


HAHA_STICKERS: dict[str, list[str]] = {}


async def _haha_stickers(bot: Bot) -> list[str]:
    """Ищет смеющиеся стикеры в публичных наборах (результат кэшируется)."""
    if "list" in HAHA_STICKERS:
        return HAHA_STICKERS["list"]
    found: list[str] = []
    for set_name in ("HotCherry", "Fun_Emoji", "UtyaDuck"):
        try:
            sticker_set = await bot.get_sticker_set(set_name)
            found = [st.file_id for st in sticker_set.stickers if (st.emoji or "") in ("😂", "🤣", "😆", "😹")]
        except Exception:
            continue
        if found:
            break
    HAHA_STICKERS["list"] = found
    return found


async def run_haha_effect(
    bot: Bot, bc_id: str, chat_id: int, owner_id: int = 0, reply_to: int | None = None
) -> bool:
    """Реакция, 20 «ХА» четырьмя волнами в одном сообщении и стикер."""
    target = reply_to or db.last_peer_message_id(owner_id, chat_id)
    if target:
        with suppress(Exception):
            await bot.set_message_reaction(
                chat_id=chat_id, message_id=target, reaction=[ReactionTypeEmoji(emoji="🤣")]
            )

    lines = []
    frames = []
    for emoji in ("😄", "😂", "🤣", "💀"):
        lines.append("ХА" * 5 + " " + emoji)
        frames.append("\n".join(lines))
    if not await _play_frames(bot, bc_id, chat_id, frames, 1.2):
        return False
    stickers = await _haha_stickers(bot)
    if stickers:
        with suppress(Exception):
            await bot.send_sticker(
                chat_id=chat_id, sticker=random.choice(stickers), business_connection_id=bc_id
            )
    return True


async def run_troll_effect(bot: Bot, bc_id: str, chat_id: int) -> bool:
    return await _play_frames(bot, bc_id, chat_id, random.sample(TROLL_LINES, 5), 1.9)


async def run_spam_effect(bot: Bot, bc_id: str, chat_id: int, arg: str) -> bool:
    """Одна реплика с тремя редактированиями. Не отправляет копии."""
    text = html.escape(" ".join(arg.split())[:160] or "Привет!")
    frames = [
        f"·   <b>{text}</b>   ·",
        f"✦  <b>{text}</b>  ✦",
        f"💥 <b>{text}</b> 💥",
        text,
    ]
    return await _play_frames(bot, bc_id, chat_id, frames, 1.2)


# ---------- обработчик команд ----------

async def handle_free_effect(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int,
    name: str, arg: str, peer_label: str,
) -> None:
    """Эффекты доступны без Plus; платные утилиты сюда не попадают."""
    if not _pk_cooldown((name, owner_id, chat_id), 20.0):
        if _pk_cooldown(("fx_hint", owner_id), 20.0):
            await _pk_dm(bot, owner_id, "Подожди немного. Каждый эффект можно повторять раз в 20 секунд.")
        return
    if name == "haha":
        effect = run_haha_effect(bot, bc_id, chat_id, owner_id,
                                 message.reply_to_message.message_id if message.reply_to_message else None)
    elif name == "troll":
        effect = run_troll_effect(bot, bc_id, chat_id)
    elif name == "dox":
        effect = run_dox_prank(bot, bc_id, chat_id, arg or peer_label)
    elif name == "snos":
        effect = run_snos_prank(bot, bc_id, chat_id, peer_label, arg)
    elif name == "fake":
        effect = run_fake_action(bot, bc_id, chat_id, arg.split()[0] if arg else "typing")
    elif name == "spam":
        effect = run_spam_effect(bot, bc_id, chat_id, arg)
    else:
        return
    _register_fx_task(owner_id, chat_id, effect)


# A busy user gets an immediate private hint, never an unbounded task queue.
_LANGUAGE_BUSY: set[int] = set()
_MAX_LANGUAGE_JOBS = 3


async def _speech_to_text(bot: Bot, reply: Message | None, arg: str) -> str:
    """Validate language, Telegram metadata and decoder before downloading."""
    selected = voice_tools.speech_language(arg)
    media = (reply.voice or reply.audio or reply.video_note) if reply else None
    if not media:
        raise voice_tools.InputError("Ответь командой .stt на голосовое, аудио или кружок.")
    if ((media.duration or 0) > voice_tools.MAX_SECONDS
            or (media.file_size or 0) > voice_tools.MAX_FILE_BYTES):
        raise voice_tools.InputError("Выбери запись до 75 секунд и до 20 МБ.")
    ffmpeg = _pk_ffmpeg()
    if _pk_have("speech_recognition") or not ffmpeg:
        raise voice_tools.InputError("Распознавание пока недоступно. Попробуй позже или открой /help.")
    with voice_tools.RecordingBuffer() as recording:
        try:
            await bot.download(media.file_id, destination=recording, timeout=30)
        except voice_tools.InputError:
            raise
        except Exception as exc:
            raise voice_tools.InputError("Telegram не передал запись. Попробуй отправить её заново.") from exc
        data = recording.getvalue()
    if not data:
        raise voice_tools.InputError("Запись пустая. Выбери другое голосовое.")
    return await asyncio.to_thread(voice_tools.recognize, data, ffmpeg, selected)


async def _handle_language_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str | None, chat_id: int,
    name: str, arg: str,
) -> None:
    """Send only an explicitly selected message to the provider. Errors stay private."""
    from aiogram.types import ReplyParameters

    if owner_id in _LANGUAGE_BUSY or len(_LANGUAGE_BUSY) >= _MAX_LANGUAGE_JOBS:
        await _pk_dm(bot, owner_id, "Перевод и голосовые сейчас заняты. Попробуй через несколько секунд.")
        return
    _LANGUAGE_BUSY.add(owner_id)
    try:
        reply = message.reply_to_message
        if reply and (reply.has_protected_content or reply.chat.id != chat_id):
            raise voice_tools.InputError("Не могу обработать защищённое сообщение. Выбери другое.")
        kwargs: dict[str, Any] = {"chat_id": chat_id}
        if bc_id:
            kwargs["business_connection_id"] = bc_id
        if reply:
            # If a message disappears, do not republish its contents as a new message.
            kwargs["reply_parameters"] = ReplyParameters(message_id=reply.message_id, allow_sending_without_reply=False)

        audio = None
        if name == "stt":
            result = await _speech_to_text(bot, reply, arg)
            title = "🎙 Расшифровка"
        else:
            source = (reply.text or reply.caption or "") if reply else ""
            lang, text = voice_tools.text_input(name, arg, source)
            if name == "tts":
                if _pk_have("gtts"):
                    raise voice_tools.InputError("Озвучка пока недоступна. Попробуй позже или открой /help.")
                mp3 = await asyncio.wait_for(voice_tools.synthesize(text, lang), 30)
                audio, filename = await asyncio.to_thread(voice_tools.as_voice, mp3, _pk_ffmpeg())
            else:
                if _pk_have("deep_translator"):
                    raise voice_tools.InputError("Перевод пока недоступен. Попробуй позже или открой /help.")
                result = await asyncio.wait_for(voice_tools.translate(text, lang), 15)
                title = f"🌐 Перевод · {lang.upper()}"

        if is_maintenance_blocked(owner_id) or not db.has_plus(owner_id):
            return
        if bc_id:
            owner = db.get_user_by_connection(bc_id)
            if not owner or owner["user_id"] != owner_id or not owner["is_connected"]:
                return
        if audio is not None:
            await bot.send_voice(voice=BufferedInputFile(audio, filename), **kwargs)
        else:
            if not result or len(result.encode("utf-16-le")) > 7800:
                raise voice_tools.InputError("Попробуй более короткий фрагмент.")
            await bot.send_message(
                text=f"<b>{title}</b>\n{html.escape(result)}", disable_web_page_preview=True, **kwargs,
            )
        _tool_used(owner_id)
    except voice_tools.InputError as exc:
        await _pk_dm(bot, owner_id, html.escape(str(exc)))
    except TelegramRetryAfter:
        return
    except Exception as exc:
        # Provider exceptions can embed text, URLs or credential material.
        logger.warning("Ошибка команды .%s (%s)", name, type(exc).__name__)
        await _pk_dm(bot, owner_id, "Не удалось обработать сообщение. Попробуй позже или открой /help.")
    finally:
        _LANGUAGE_BUSY.discard(owner_id)


async def handle_pack_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str | None, chat_id: int,
    name: str, arg: str, peer_label: str,
) -> None:
    if name in ("tr", "tts", "stt"):
        await _handle_language_command(bot, message, owner_id, bc_id, chat_id, name, arg)
        return
    now = int(time.time())

    # ===== .photo / .geo — одноразовые ссылки с явным согласием получателя (только Plus) =====
    if name in ("photo", "geo"):
        kind = name
        command_label = ".photo" if kind == "photo" else ".geo"
        if not MINIAPP_URL.startswith("https://"):
            await _pk_dm(bot, owner_id, f"Ссылки {command_label} пока недоступны. Попробуй позже или открой /help.")
            return

        recent = db.conn.execute(
            "SELECT COUNT(*) AS c FROM pk_share_links WHERE owner_id = ? AND created_at >= ?",
            (owner_id, now - 600),
        ).fetchone()
        if recent and int(recent["c"] or 0) >= 20:
            await _pk_dm(bot, owner_id, "Слишком много ссылок. Подожди немного и попробуй снова.")
            return

        token = secrets.token_urlsafe(24)
        db.conn.execute(
            "INSERT INTO pk_share_links (token, owner_id, chat_id, kind, created_at, used_at) VALUES (?, ?, ?, ?, ?, 0)",
            (token, owner_id, chat_id, kind, now),
        )
        db.conn.execute("DELETE FROM pk_share_links WHERE created_at < ?", (now - 30 * 86400,))
        db.conn.commit()
        share_url = MINIAPP_URL.rstrip("/") + f"/{kind}/{token}"

        if kind == "photo":
            lead = "📸 Покажешь, что у тебя за кадром? Если хочешь, отправь мне фото по ссылке."
        else:
            lead = "📍 Сверим место встречи? По ссылке можно поделиться со мной точной геопозицией."
        if not bc_id:
            lead = ("📸 Перешли ссылку, чтобы попросить фото." if kind == "photo" else
                    "📍 Перешли ссылку, чтобы попросить точную геопозицию.")
        text = f"{lead}\nПеред отправкой будет подтверждение. Ссылка одноразовая, действует 24 часа.\n{html.escape(share_url)}"
        try:
            await bot.send_message(
                chat_id=chat_id,
                business_connection_id=bc_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=False,  # показываем карточку-превью со своим брендом "daruv"
            )
        except Exception as exc:
            logger.warning("Не удалось отправить ссылку %s (%s)", command_label, type(exc).__name__)
            await _pk_dm(bot, owner_id, f"Не удалось отправить ссылку {command_label}. Проверь подключение Telegram.")
        else:
            _tool_used(owner_id)
        return

    # ===== .export =====
    if name == "export":
        cached = db.conn.execute(
            "SELECT created_at, sender_name, content_type, text_content FROM cached_messages "
            "WHERE owner_id=? AND chat_id=? ORDER BY created_at", (owner_id, chat_id)
        ).fetchall()
        deleted = db.conn.execute(
            "SELECT deleted_at, peer_name, content_type, text_content FROM deleted_messages "
            "WHERE owner_id=? AND chat_id=? ORDER BY deleted_at", (owner_id, chat_id)
        ).fetchall()
        if not cached and not deleted:
            await _pk_dm(bot, owner_id, "Для этого чата пока нечего выгружать.")
            return
        def fmt(ts):
            return datetime.fromtimestamp(ts, timezone(timedelta(hours=PACK_TZ_DEFAULT))).strftime("%d.%m.%Y %H:%M")

        out = [f"Daruv · экспорт чата с {peer_label}", f"Сформировано: {fmt(now)} (UTC+3)", "", "=== Сообщения собеседника (последние 14 дней) ==="]
        out += [f"[{fmt(r['created_at'])}] {r['sender_name']}: {r['text_content'] or '[' + r['content_type'] + ']'}" for r in cached]
        out += ["", "=== Удалённые сообщения ==="]
        out += [f"[{fmt(r['deleted_at'])}] {r['peer_name']}: {r['text_content'] or '[' + r['content_type'] + ']'}" for r in deleted]
        from aiogram.types import BufferedInputFile
        await bot.send_document(
            owner_id, BufferedInputFile("\n".join(out).encode("utf-8"), f"daruv_export_{chat_id}.txt"),
            caption="◈ Экспорт чата",
        )
        _tool_used(owner_id)
        _pk_note(bot, bc_id, chat_id, "✓ Файл отправлен в ЛС бота.", 2.5)
        return

def media_save_allowed(message: Message, owner_id: int) -> bool:
    """Согласие относится только к вложению с этой подписью."""
    if message.has_protected_content or getattr(message, "forward_origin", None):
        return False
    sender = message.from_user
    if not sender or sender.is_bot:
        return False
    return sender.id == owner_id or (message.caption or "").strip().casefold() == "разрешаю сохранить в daruv"


# ============================================================================
# СКАЧИВАНИЕ: TikTok · Instagram · YouTube · Pinterest
# ============================================================================

DL_ALIASES: dict[str, str] = {
    ".dl": "any", ".скачать": "any",
}
DL_DOMAINS: dict[str, tuple[str, ...]] = {
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "youtube": ("youtube.com", "youtu.be"),
    "pinterest": ("pinterest.com", "pin.it", "pinterest.ru"),
}
DL_FREE_PER_DAY: int = 5                 # лимит без Plus (с Plus — безлимит)
DL_MAX_BYTES: int = 49 * 1024 * 1024     # безопасный предел обычной отправки в Telegram
DL_YOUTUBE_MAX_BYTES: int = 500 * 1024 * 1024
DL_YOUTUBE_SLOTS = asyncio.Semaphore(1)
DL_SLOTS = asyncio.Semaphore(3)          # не больше 3 загрузок одновременно
DL_BUSY: set[int] = set()
DL_MAX_PENDING = 12
_DL_SERVICE_LABELS = {"tiktok": "TikTok", "youtube": "YouTube", "pinterest": "Pinterest", "instagram": "Instagram"}
_DL_LINK = re.compile(
    r"(?<![\w@./:-])(?:https?://|(?:[a-z0-9-]+\.)*(?:tiktok\.com|instagram\.com|youtube\.com|youtu\.be|"
    r"pinterest\.(?:com|ru)|pin\.it)/)[^\s<>\u200b]+", re.IGNORECASE,
)
# Необязательно: файл cookies.txt (Instagram и YouTube иногда требуют вход)
DL_COOKIES: str = os.getenv("YTDLP_COOKIES", "").strip()
_DL_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"


def dl_detect(url: str) -> str | None:
    """Возвращает сервис по ссылке. Разрешены только 4 известных сайта."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if (not _dl_url_allowed(parsed, url) or len(url) > 2048
                or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)):
            return None
    except ValueError:
        return None
    for service, domains in DL_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return service
    if re.fullmatch(r"(?:[a-z]{2}\.)?(?:www\.)?pinterest\.(?:co\.uk|de|fr|es|it|ca|co|at|ch)", host):
        return "pinterest"
    return None


def _dl_url_allowed(parsed, url: str) -> bool:
    return (parsed.scheme in ("http", "https") and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None
            and parsed.port in (None, 80, 443) and "\\" not in url
            and not re.search(r"[\x00-\x20\x7f]", url))


def _dl_find_link(*texts: str) -> tuple[str, str] | None:
    """Pick the first supported link in copied share text, including a bare vm.tiktok.com URL."""
    for text in texts:
        for match in _DL_LINK.finditer(text or ""):
            link = match.group().rstrip(").,;!]}»”’\"'")
            if not link.lower().startswith(("https://", "http://")):
                link = "https://" + link
            service = dl_detect(link)
            if service:
                return link, service
    return None


def _dl_check_public(url: str) -> None:
    """Allow web links only. Reject private addresses on every redirect."""
    parsed = urlparse(url)
    if not _dl_url_allowed(parsed, url):
        raise ValueError("bad url")
    addresses = socket.getaddrinfo(parsed.hostname, None)
    if not addresses:
        raise ValueError("unknown host")
    for info in addresses:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global or address.is_multicast:
            raise ValueError("private address")


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _dl_check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _dl_fetch(url: str, limit: int) -> tuple[bytes, str]:
    _dl_check_public(url)
    opener = build_opener(_SafeRedirect())
    with opener.open(Request(url, headers={"User-Agent": _DL_UA}), timeout=25) as resp:
        data = resp.read(limit + 1)
        if len(data) > limit:
            raise ValueError("too big")
        return data, (resp.headers.get_content_type() or "")


def _dl_og(page: str, prop: str) -> str:
    for tag in re.findall(r"<meta\b[^>]*>", page, re.IGNORECASE):
        if re.search(rf"""(?:property|name)=["']{re.escape(prop)}["']""", tag, re.IGNORECASE):
            m = re.search(r"""content=["']([^"']+)["']""", tag, re.IGNORECASE)
            if m:
                return html.unescape(m.group(1))
    return ""


def _dl_save_images(urls: list[str], folder: str) -> list[tuple[str, str]]:
    files: list[tuple[str, str]] = []
    seen = set()
    for link in urls[:20]:
        if len(files) >= 10:
            break
        if not isinstance(link, str) or not link or link in seen:
            continue
        seen.add(link)
        try:
            data, ctype = _dl_fetch(link, 10 * 1024 * 1024)
        except (OSError, ValueError):
            continue
        if not ctype.startswith("image/") or not data:
            continue
        data = daruv_downloads.prepare_photo(data)
        if not data:
            continue
        path = os.path.join(folder, f"photo{len(files)}.jpg")
        with open(path, "wb") as fh:
            fh.write(data)
        files.append(("photo", path))
    return files


def _dl_tiktok_photos(page: str) -> list[str]:
    """Read public carousel URLs from TikTok's own post metadata, in slide order."""
    match = re.search(
        r"""<script\b[^>]*\bid=["']__UNIVERSAL_DATA_FOR_REHYDRATION__["'][^>]*>(.*?)</script>""",
        page, re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return []
    try:
        detail = json.loads(match[1])["__DEFAULT_SCOPE__"]["webapp.video-detail"]
        if detail.get("statusCode") not in (0, "0", None):
            raise ValueError("post unavailable")
        item = detail["itemInfo"]["itemStruct"]
        if item.get("privateItem") or item.get("secret") or item.get("isPrivate"):
            raise ValueError("post unavailable")
        images = item["imagePost"]["images"]
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return []
    if not isinstance(images, list):
        return []
    result = []
    for image in images[:10]:
        if not isinstance(image, dict):
            continue
        data = image.get("imageURL") or {}
        links = data.get("urlList", []) if isinstance(data, dict) else []
        if isinstance(links, list):
            link = next((url for url in links if isinstance(url, str) and url.startswith("https://")), "")
            if link:
                result.append(link)
    return result


def _dl_photo_fallback(url: str, service: str, folder: str) -> list[tuple[str, str]]:
    """Для фото-постов, которые yt-dlp не умеет скачивать."""
    if service == "youtube":
        return []
    raw, _ = _dl_fetch(url, 5_000_000)
    page = raw.decode("utf-8", "ignore")
    if service == "tiktok":
        files = _dl_save_images(_dl_tiktok_photos(page), folder)
        if files:
            return files
        # Optional legacy fallback. Never forward a tracking query or access fragment.
        if os.getenv("DARUV_TIKWM", "0") == "1":
            clean_link = urlparse(url)._replace(query="", fragment="", params="").geturl()
            try:
                raw, _ = _dl_fetch("https://www.tikwm.com/api/?" + urlencode({"url": clean_link}), 2_000_000)
                images = (json.loads(raw).get("data") or {}).get("images") or []
                if isinstance(images, list) and (files := _dl_save_images(images, folder)):
                    return files
            except (ValueError, OSError, AttributeError):
                pass
    video = _dl_og(page, "og:video:secure_url") or _dl_og(page, "og:video")
    if video.split("?")[0].endswith(".mp4"):
        data, _ = _dl_fetch(video, DL_MAX_BYTES)
        path = os.path.join(folder, "video.mp4")
        with open(path, "wb") as fh:
            fh.write(data)
        return [("video", path)]
    if service == "tiktok":
        # A video thumbnail or sign-in page is not a successful carousel download.
        return []
    image = _dl_og(page, "og:image")
    if not image or "login" in image:
        return []
    candidates = [image]
    if service == "pinterest":
        original = re.sub(r"/\d{3}x/", "/originals/", image)
        if original != image:
            files = _dl_save_images([original], folder)
            if files:
                return files
    return _dl_save_images(candidates, folder)


def _dl_run(url: str, service: str, folder: str) -> list[tuple[str, str]]:
    """Блокирующее скачивание (запускается в отдельном потоке)."""
    _dl_check_public(url)
    too_big = False
    rejected = False
    max_bytes = DL_YOUTUBE_MAX_BYTES if service == "youtube" and MINIAPP_URL.startswith("https://") else DL_MAX_BYTES
    deadline = time.monotonic() + (900 if service == "youtube" else 180)
    if max_bytes > DL_MAX_BYTES and shutil.disk_usage(folder).free < max_bytes * 2 + 64 * 1024 * 1024:
        raise OSError("Insufficient temporary disk space")

    def limit_download(progress):
        nonlocal too_big
        if time.monotonic() > deadline:
            raise TimeoutError("download deadline")
        if (progress.get("downloaded_bytes") or 0) > max_bytes:
            too_big = True
            raise ValueError("too big")

    def filter_post(info, *, incomplete=False):
        nonlocal rejected, too_big
        if (info.get("is_live") or info.get("availability") in
                {"private", "premium_only", "subscriber_only", "needs_auth"}
                or (service != "youtube" and (info.get("duration") or 0) > 900)):
            rejected = True
            return "unavailable"
        if (info.get("filesize") or 0) > max_bytes:
            too_big = True
            return "too big"
        return None

    class RedactedLog:
        # Downloaders often include the full source URL in diagnostics.
        def debug(self, *args):
            pass

        warning = error = info = debug

    try:
        import yt_dlp

        ffmpeg_path = _pk_ffmpeg()
        single = "b[ext=mp4][height<=720]/b[ext=mp4]/b"
        opts: dict[str, Any] = {
            "outtmpl": os.path.join(folder, "%(id).40s.%(ext)s"),
            "format": ("bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/" + single) if ffmpeg_path else single,
            "merge_output_format": "mp4",
            "noplaylist": True, "playlist_items": "1-5",
            "max_filesize": max_bytes,
            "progress_hooks": [limit_download],
            "postprocessor_hooks": [limit_download],
            "quiet": True, "no_warnings": True, "noprogress": True,
            "socket_timeout": 20, "retries": 2,
            "match_filter": filter_post, "logger": RedactedLog(),
        }
        if ffmpeg_path:
            opts["ffmpeg_location"] = ffmpeg_path
        if DL_COOKIES and os.path.isfile(DL_COOKIES):
            opts["cookiefile"] = DL_COOKIES
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        logger.info("yt-dlp (%s) · %s", service, type(exc).__name__)

    files: list[tuple[str, str]] = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        ext = name.rsplit(".", 1)[-1].lower()
        if ext not in ("mp4", "mov", "webm", "jpg", "jpeg", "png"):
            continue
        if re.search(r"\.f\d+\.", name):  # несклеенные дорожки
            continue
        if not os.path.isfile(path) or os.path.islink(path) or not os.path.getsize(path):
            continue
        if os.path.getsize(path) > max_bytes:
            too_big = True
            continue
        files.append(("photo" if ext in ("jpg", "jpeg", "png") else "video", path))
    if files:
        return files[:5]
    if too_big:
        raise ValueError("too big")
    if rejected:
        return []
    return _dl_photo_fallback(url, service, folder)

def dl_used_today(user_id: int) -> int:
    row = db.conn.execute(
        "SELECT cnt FROM dl_usage WHERE user_id=? AND day=?", (user_id, f"{_pk_local_now():%Y-%m-%d}")
    ).fetchone()
    return int(row["cnt"]) if row else 0


def dl_count(user_id: int) -> None:
    db.conn.execute(
        "INSERT INTO dl_usage (user_id, day, cnt) VALUES (?,?,1) "
        "ON CONFLICT(user_id, day) DO UPDATE SET cnt = cnt + 1",
        (user_id, f"{_pk_local_now():%Y-%m-%d}"),
    )
    db.conn.commit()


async def handle_download(
    bot: Bot, owner_id: int, chat_id: int, bc_id: str | None, cmd: str, arg: str, reply_text: str = ""
) -> None:
    """Одна логика для подключённых чатов (bc_id) и лички бота (bc_id=None)."""
    extra: dict[str, Any] = {"business_connection_id": bc_id} if bc_id else {}

    def active() -> bool:
        if is_maintenance_blocked(owner_id):
            return False
        if not bc_id:
            return chat_id == owner_id
        owner = db.get_user_by_connection(bc_id)
        return bool(owner and owner["user_id"] == owner_id)

    if not active():
        return

    async def notice(text: str, delay: float = 6.0) -> None:
        if not active():
            return
        if bc_id:
            asyncio.create_task(send_temp_business_notice(bot, bc_id, chat_id, text, delay=delay))
        else:
            await bot.send_message(chat_id, text)

    selected = _dl_find_link(arg, reply_text)
    if not selected:
        await notice(
            f"Добавь ссылку после <code>{html.escape(cmd)}</code> или ответь этой командой на пост.\n"
            "Поддерживаются открытые публикации TikTok, Instagram, YouTube и Pinterest."
        )
        return
    url, service = selected
    plus = db.has_plus(owner_id)
    if not plus and dl_used_today(owner_id) >= DL_FREE_PER_DAY:
        await notice(f"✦ Бесплатные загрузки на сегодня закончились ({DL_FREE_PER_DAY}).\nС <b>Plus</b> — без лимита.")
        await send_upsell(bot, owner_id, "limit", "Скачивание без дневного лимита")
        return
    if owner_id in DL_BUSY:
        await notice("○ Подожди, предыдущая загрузка ещё идёт.")
        return

    if len(DL_BUSY) >= DL_MAX_PENDING:
        await notice("Сейчас очередь заполнена. Попробуй через минуту.")
        return
    DL_BUSY.add(owner_id)
    status: Message | None = None
    try:
        with suppress(Exception):
            status = await bot.send_message(
                chat_id=chat_id, text=f"⏳ <i>{_DL_SERVICE_LABELS[service]} · загружаю…</i>", **extra
            )
        # Waiting YouTube jobs must not occupy every slot for short posts.
        from contextlib import nullcontext
        youtube_slot = DL_YOUTUBE_SLOTS if service == "youtube" else nullcontext()
        async with youtube_slot, DL_SLOTS:
            with tempfile.TemporaryDirectory(prefix="daruv_dl_") as folder:
                if not active():
                    return
                files = await asyncio.to_thread(_dl_run, url, service, folder)
                if not active():
                    return
                if not files:
                    raise LookupError("nothing")
                caption = f"◈ via @{BOT_USERNAME}"
                if 2 <= len(files) <= 10 and all(kind == "photo" for kind, _ in files):
                    album = [
                        InputMediaPhoto(media=FSInputFile(path), caption=caption if index == 0 else None)
                        for index, (_, path) in enumerate(files)
                    ]
                    await bot.send_media_group(chat_id=chat_id, media=album, request_timeout=180, **extra)
                    files = []
                for index, (kind, path) in enumerate(files):
                    if not active():
                        return
                    kwargs: dict[str, Any] = {"chat_id": chat_id, "caption": caption if index == 0 else None, **extra}
                    if kind == "video" and os.path.getsize(path) > DL_MAX_BYTES:
                        if service != "youtube" or not MINIAPP_URL.startswith("https://"):
                            raise ValueError("too big")
                        token = await asyncio.to_thread(daruv_downloads.publish, path)
                        if not active():
                            return
                        link = MINIAPP_URL.rstrip("/") + "/dl-file/" + token
                        await bot.send_message(chat_id=chat_id, text=f"✓ Видео готово.\n<a href=\"{html.escape(link, quote=True)}\">Скачать видео</a>\nСсылка действует 30 минут. Не пересылай её, если не хочешь делиться файлом.", disable_web_page_preview=True, **extra)
                    elif kind == "video":
                        await bot.send_video(video=FSInputFile(path), supports_streaming=True, request_timeout=180, **kwargs)
                    else:
                        await bot.send_photo(photo=FSInputFile(path), request_timeout=60, **kwargs)
        if not plus:
            dl_count(owner_id)
        _tool_used(owner_id)
    except ValueError as exc:
        limit_mb = 500 if service == "youtube" and MINIAPP_URL.startswith("https://") else 50
        reason = f"✕ Файл превышает лимит {limit_mb} МБ." if "too big" in str(exc) else "✕ Не удалось открыть ссылку."
        await notice(reason)
    except Exception as exc:
        logger.info("Скачивание не удалось (%s) · %s", service, type(exc).__name__)
        await notice("✕ Не удалось скачать. Пост может быть закрытым, удалённым или слишком длинным.")
    finally:
        DL_BUSY.discard(owner_id)
        if status:
            if bc_id:
                mark_self_deleted(bc_id, status.message_id)
                with suppress(Exception):
                    await bot.delete_business_messages(business_connection_id=bc_id, message_ids=[status.message_id])
            else:
                await safe_delete_message(bot, chat_id, status.message_id)


@router.message(StateFilter(None), F.chat.type == "private",
                F.text.regexp(r"(?i)^\.(tts|голос|stt|расшифровка|tr|перевод|photo|фото|geo|гео)(\s|$)"))
async def private_plus_command(message: Message, bot: Bot) -> None:
    uid = message.from_user.id
    if is_maintenance_blocked(uid):
        return
    sub_ok, missing = await check_user_subscriptions(bot, uid)
    if not sub_ok:
        text, keyboard, photo = build_sub_gate_screen(missing)
        await render_screen(bot, uid, text, keyboard, photo_id=photo)
        return
    if not db.has_plus(uid):
        await message.answer("Эта команда доступна с Daruv Plus.", reply_markup=_buy_keyboard(uid))
        return
    command, *args = message.text.split(maxsplit=1)
    await handle_pack_command(bot, message, uid, None, uid, PACK_ALIASES[command.lower()], args[0] if args else "", "")


@router.message(
    StateFilter(None), F.chat.type == "private",
    F.text.regexp(r"(?i)^\.(dl|скачать)(\s|$)"),
)
async def on_private_download(message: Message, bot: Bot) -> None:
    """Те же команды скачивания работают прямо в личке бота."""
    u = message.from_user
    if is_maintenance_blocked(u.id):
        return
    db.upsert_user(u.id, u.username, u.full_name)
    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id)
        return
    parts = message.text.split(maxsplit=1)
    rep = message.reply_to_message
    await handle_download(
        bot, u.id, message.chat.id, None, parts[0].lower(),
        parts[1] if len(parts) > 1 else "", (rep.text or rep.caption or "") if rep and not rep.has_protected_content and rep.chat.id == message.chat.id else "",
    )


@router.message(StateFilter(None), F.chat.type == "private")
async def private_hint(message: Message, bot: Bot) -> None:
    """Keep new users oriented even if they type a greeting or misspell a dot command."""
    from difflib import get_close_matches
    user = message.from_user
    if not user or user.is_bot or is_maintenance_blocked(user.id):
        return
    raw = (message.text or "").strip()
    cmd, _ = split_owner_command(normalize_dot_command(raw))
    # Throttle repeated hints separately. Never keep users' text or search terms in the limiter.
    if cmd in _KNOWN_CMD_SET:
        kind = "connect"
    elif raw.startswith("."):
        kind = "typo"
    elif (3 <= len(raw) <= 128 and not raw.startswith("/")
          and re.search(r"\w{3}", raw)
          and not re.fullmatch(r"(?i)(привет|приветик|здравствуй(?:те)?|дарув|hello|хай|спасибо)[\W_]*", raw)):
        kind = "search"
    else:
        kind = "hello"
    if not _pk_cooldown(("hint", user.id, kind), 2):
        return
    rows = []
    if kind == "connect":
        text = (f"<code>{html.escape(cmd)}</code> работает в выбранной переписке. "
                "Подключи Daruv к нужному чату и напиши команду там.")
        rows.append([styled_btn("Как подключить", callback_data="guide:connect")])
    elif kind == "search" and (matches := daruv_catalog.find(raw)):
        text, keyboard = build_commands_hub(raw, matches=matches, home=_home_action(user.id))
        await message.answer(text, reply_markup=keyboard)
        return
    elif raw.startswith("."):
        matches = get_close_matches(cmd[:50], sorted(_KNOWN_CMD_SET | set(DL_ALIASES)), 1, cutoff=0.68)
        if matches:
            found = matches[0]
            text = f"Возможно, ты имел в виду <code>{found}</code>? Скопируй и добавь аргументы."
            rows.append([styled_btn("Скопировать " + found, copy_text=CopyTextButton(text=found))])
        else:
            text = "Не узнал команду. Попробуй <code>.quiz</code> или выбери пример в каталоге."
    else:
        text = ("Привет! Я Дарув. Давай попробуем без подключения чатов.\n\n"
                "Отправь /split, чтобы разделить счёт, или <code>.quiz</code> для загадки. "
                "Ещё можно написать «скинуться на ужин» или «хочу обнять».")
    rows.append([styled_btn("С примерами", callback_data="demo:split"), styled_btn("Все команды", callback_data="cmds")])
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


# ============================================================================
# ПРОДАЖИ: пробный период, предложения и напоминания о продлении
# ============================================================================

def is_plus_command(cmd: str) -> bool:
    return cmd in PACK_ALIASES or cmd in _CORE_PLUS_CMDS


_CORE_PLUS_CMDS = frozenset((

    ".react", ".реакция", ".save", ".сейв", ".antimute", ".антимут", ".clear", ".очистить",
))


def _buy_keyboard(user_id: int, *, requested: bool = True) -> InlineKeyboardMarkup:
    user = db.get_user(user_id)
    deal = return_offer(user_id) if requested else None
    price = deal["price"] if deal else db.get_plan_price(retention.PLAN)
    rows = [[styled_btn(f"✦ Plus на 30 дней · {price} ★", style="success", callback_data="plan:30d")],
            [styled_btn("◇ Все тарифы", style="primary", callback_data="shop")]]
    if requested and user and not (user["trial_used"] or user["stars_spent"] or db.has_plus(user_id)):
        rows.insert(0,[styled_btn(f"{TRIAL_DAYS} дней бесплатно при подключении", callback_data="guide:connect")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_upsell(bot: Bot, user_id: int, kind: str, what: str) -> None:
    """Предложение Plus в личку бота, когда человек сам упёрся в ограничение. Не чаще раза в сутки."""
    now = int(time.time())
    row = db.conn.execute("SELECT ts FROM billing_notices WHERE user_id=? AND kind='upsell'", (user_id,)).fetchone()
    if row and now - row["ts"] < 86400:
        return
    db.conn.execute("INSERT OR REPLACE INTO billing_notices (user_id, kind, ts) VALUES (?,'upsell',?)", (user_id, now))
    db.conn.commit()
    with suppress(Exception):
        await bot.send_message(
            user_id,
            f"✦ <b>{html.escape(what)}</b> — это Daruv Plus.\n"
            f"───────────────\n"
            "С Plus доступны история чатов, перевод, расшифровка голосовых "
            f"и загрузки без дневного лимита.",
            reply_markup=_buy_keyboard(user_id),
        )


async def maybe_activate_trial(bot: Bot, user_id: int) -> None:
    """Пробная неделя Plus начинается после подключения (один раз на человека)."""
    if user_id == ADMIN_ID:
        return
    user = db.get_user(user_id)
    if not user or not user["is_connected"] or user["trial_used"] or user["stars_spent"] or user["plus_until"] == -1:
        return
    if db.try_use_trial(user_id):
        prefs.record(db.conn, user_id, "trial")


async def offer_reminders(bot: Bot) -> None:
    """At most one private, requested reminder. No bulk import of legacy accounts."""
    now = int(time.time())
    if db.get_bool_setting("maintenance_mode",False):
        return
    blocked_until=db.get_setting("return:retry_after") or ""
    if blocked_until.isdigit() and int(blocked_until)>now:
        return
    for uid in retention.due(db.conn, now=now):
        if uid==ADMIN_ID or is_maintenance_blocked(uid):
            continue
        deal=retention.claim_notice(db.conn,uid,db.get_plan_price("30d"))
        if not deal:
            continue
        text=("Ты просил напомнить о Daruv. Примерь новый стиль на своей фразе или включи автоответ для нужных чатов.\n\n"
              +offer_text(deal)+"\n\nБазовые команды остаются бесплатными. Больше таких напоминаний не пришлю.")
        rows=[[_action("Попробовать на своей фразе","write",True)],
              [styled_btn(f"Посмотреть 30 дней за {deal['price']} ★",callback_data="plan:30d")],
              [_action("Управление напоминанием","reminder")]]
        try:
            await bot.send_message(uid,text,reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                                   disable_notification=True)
        except TelegramRetryAfter as exc:
            retention.notice_rejected(db.conn, uid, deal["issued"])
            db.set_setting("return:retry_after", str(int(time.time())+max(1,int(exc.retry_after))))
            break
        except (TelegramForbiddenError, TelegramBadRequest) as exc:
            retention.notice_rejected(db.conn, uid, deal["issued"])
            logger.info("Напоминание о возврате отклонено (%s)",type(exc).__name__)
        except (TelegramNetworkError, TelegramServerError) as exc:
            logger.info("Не доставлено напоминание о возврате (%s)",type(exc).__name__)


async def billing_reminders(bot: Bot) -> None:
    """Notify once per expiry. Filter sent notices before taking a bounded batch."""
    now = int(time.time())
    cooldown = db.get_setting("billing:retry_after") or ""
    if cooldown.isdigit() and int(cooldown) > now:
        return
    rows = db.conn.execute(
        """
        SELECT u.user_id,u.plus_until,u.trial_until,u.stars_spent FROM users u
        WHERE u.plus_until>:old AND u.plus_until<=:soon AND u.user_id<>:admin
          AND (u.plus_until<=:now OR (u.stars_spent>0 AND u.plus_until<>u.trial_until))
          AND NOT EXISTS (
            SELECT 1 FROM billing_notices b WHERE b.user_id=u.user_id
              AND b.kind=(CASE WHEN u.plus_until<=:now THEN 'ended:' ELSE 'soon:' END)||u.plus_until
          )
        ORDER BY u.plus_until,u.user_id LIMIT 24
        """, {"old": now - 6 * 3600, "soon": now + 86400, "now": now, "admin": ADMIN_ID},
    ).fetchall()
    for row in rows:
        uid, until = row["user_id"], row["plus_until"]
        trial = until == row["trial_until"]
        kind = ("ended:" if until <= now else "soon:") + str(until)
        # A concurrent renewal while we send the rest of the batch cancels this notice.
        with db.conn:
            claimed = db.conn.execute(
                "INSERT OR IGNORE INTO billing_notices(user_id,kind,ts) "
                "SELECT user_id,?,? FROM users WHERE user_id=? AND plus_until=?",
                (kind, now, uid, until),
            ).rowcount
        if not claimed:
            continue
        if until <= now:
            title = "Пробный Plus закончился" if trial else "Daruv Plus закончился"
            body = ("Ничего не списано. Расчёты, игры, напоминания и инструменты для текста "
                    "остаются бесплатными. История, перевод и расшифровка доступны с Plus.")
        else:
            date = time.strftime("%d.%m в %H:%M МСК", time.gmtime(until + 10800))
            title = ("Пробный Plus" if trial else "Daruv Plus") + " до " + date
            body = ("Автосписаний нет. Бесплатные команды останутся. "
                    "Если продлишь сейчас, оставшееся время сохранится.")
        try:
            # A trial or gift gets a single quiet service notice, never a sales sequence.
            complimentary = trial or not row["stars_spent"]
            buttons = InlineKeyboardMarkup(inline_keyboard=[[
                styled_btn("Бесплатные команды", callback_data="cmds:base")
            ]]) if complimentary else _buy_keyboard(uid, requested=False)
            await bot.send_message(uid, f"<b>{title}</b>\n{body}", reply_markup=buttons,
                                   disable_notification=complimentary)
        except TelegramRetryAfter as exc:
            # The server explicitly rejected this delivery. Allow a later retry.
            with db.conn:
                db.conn.execute("DELETE FROM billing_notices WHERE user_id=? AND kind=?", (uid, kind))
            db.set_setting("billing:retry_after", str(int(time.time()) + max(1, int(exc.retry_after)) + 1))
            return
        except Exception as exc:
            # A timeout may have happened after sending. Never duplicate a payment prompt.
            logger.info("Уведомление Plus не подтверждено (%s)", type(exc).__name__)


def _extra_init_tables() -> None:
    db.conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS dl_usage (
            user_id INTEGER NOT NULL, day TEXT NOT NULL, cnt INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day)
        );
        CREATE TABLE IF NOT EXISTS gift_notes (
            chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY (chat_id, message_id)
        );
        CREATE TABLE IF NOT EXISTS billing_notices (
            user_id INTEGER NOT NULL, kind TEXT NOT NULL, ts INTEGER NOT NULL,
            PRIMARY KEY (user_id, kind)
        );
        CREATE INDEX IF NOT EXISTS idx_owner_connection ON users(business_connection_id)
            WHERE is_connected=1;
        CREATE INDEX IF NOT EXISTS idx_plus_expiry ON users(plus_until,user_id);
        CREATE INDEX IF NOT EXISTS idx_billing_notices ON billing_notices(ts);
        CREATE INDEX IF NOT EXISTS idx_pk_share_expiry ON pk_share_links(created_at);
        """
    )
    db.conn.commit()


_extra_init_tables()
history.init(db.conn)


# ---------------------------------------------------------------------------
# Подпись «сделано с помощью @daruv_bot» под результатами команд (только без Plus)
# ---------------------------------------------------------------------------
WATERMARK_ENABLED: bool = True
WATERMARK_SKIP_ADMIN: bool = True  # у админа подписи нет
_WM_SKIP: contextvars.ContextVar = contextvars.ContextVar("wm_skip", default=False)
_WM_FIELD = {
    SendMessage: ("text", 4096),
    EditMessageText: ("text", 4096),
    SendPhoto: ("caption", 1024),
    SendVideo: ("caption", 1024),
    SendAnimation: ("caption", 1024),
    SendAudio: ("caption", 1024),
    SendDocument: ("caption", 1024),
    SendVoice: ("caption", 1024),
    EditMessageCaption: ("caption", 1024),
}


class DaruvWatermarkMiddleware(BaseRequestMiddleware):
    """Дописывает подпись ко всем сообщениям, которые бот отправляет в бизнес-чат
    от имени пользователя без Daruv Plus. Временные служебные уведомления не трогает."""

    async def __call__(self, make_request, bot, method):
        try:
            self._stamp(method)
        except Exception as e:  # подпись никогда не должна ломать отправку
            logger.debug("Watermark skipped: %s", e)
        return await make_request(bot, method)

    @staticmethod
    def _stamp(method) -> None:
        if not WATERMARK_ENABLED or _WM_SKIP.get():
            return
        spec = _WM_FIELD.get(type(method))
        bc_id = getattr(method, "business_connection_id", None)
        if not spec or not bc_id:
            return
        owner = db.get_user_by_connection(bc_id)
        if not owner:
            return
        owner_id = owner["user_id"]
        if (WATERMARK_SKIP_ADMIN and owner_id == ADMIN_ID) or db.has_plus(owner_id):
            return
        if getattr(method, "entities", None) or getattr(method, "caption_entities", None):
            return
        field, limit = spec
        current = getattr(method, field, None) or ""
        watermark = f"сделано с помощью @{BOT_USERNAME}"
        if f"@{BOT_USERNAME}" in current:
            return
        pm = getattr(method, "parse_mode", None)
        if isinstance(pm, Default) or (isinstance(pm, str) and pm.upper() == "HTML"):
            mark = f"<i>{watermark}</i>"
        elif pm is None:
            mark = watermark
        else:
            return
        if len(current) + len(watermark) + 2 > limit:
            return
        setattr(method, field, f"{current}\n\n{mark}" if current else mark)


# ---------------------------------------------------------------------------
# Карточка мута с картинкой
# ---------------------------------------------------------------------------
MUTE_CARD_JPG_B64 = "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"
_MUTE_CARD_FILE_ID: str | None = None


async def send_mute_card(
    bot: Bot, bc_id: str, chat_id: int, caption: str, kb: InlineKeyboardMarkup
) -> Message:
    """Карточка «Вы замучены» с картинкой; если картинку отправить не вышло — обычный текст."""
    global _MUTE_CARD_FILE_ID
    photo: Any = None
    with suppress(Exception):
        photo = db.get_screen_photo("mute")  # своё фото из админки
    if not photo:
        photo = _MUTE_CARD_FILE_ID
    attempts: list[Any] = [photo] if photo else []
    attempts.append(BufferedInputFile(base64.b64decode(MUTE_CARD_JPG_B64), "mute.jpg"))
    for pic in attempts:
        try:
            sent = await bot.send_photo(
                chat_id=chat_id,
                photo=pic,
                caption=caption,
                reply_markup=kb,
                business_connection_id=bc_id,
            )
            if sent.photo and not isinstance(pic, str):
                _MUTE_CARD_FILE_ID = sent.photo[-1].file_id
            return sent
        except TelegramBadRequest as exc:
            low = str(exc).lower()
            if not any(reason in low for reason in (
                "wrong file identifier", "file_reference_expired", "file_id_invalid", "photo_invalid", "image_process_failed"
            )):
                raise
            # Only a definitive invalid-image rejection may use the fallback image.
            # A timeout may already have delivered the card: do not send a duplicate.
            logger.debug("Mute card image was rejected; using the next image")
    return await bot.send_message(
        chat_id=chat_id, text=caption, reply_markup=kb, business_connection_id=bc_id
    )


def _mute_is_hard(row: Any) -> bool:
    """Сохраняет прежний флаг базы; все удаления подчиняются одинаковым лимитам Bot API."""
    return True


def cancel_mute_operations(owner_id: int | None = None, chat_id: int | None = None) -> None:
    """Invalidate pending manual commands and stop queued deletes when a mute is removed."""
    def matches(owner: int, chat: int) -> bool:
        return (owner_id is None or owner == owner_id) and (chat_id is None or chat == chat_id)

    for key in list(MUTE_COMMANDS):
        if matches(*key):
            MUTE_COMMANDS.pop(key, None)
    for key, task in list(MUTE_DELETE_TASKS.items()):
        if matches(key[0], key[1]):
            if not task.done():
                task.cancel()
            MUTE_DELETE_TASKS.pop(key, None)
    for key in list(MUTE_DELETE_RECENT):
        if matches(key[0], key[1]):
            MUTE_DELETE_RECENT.pop(key, None)


def _mute_revision_is_current(owner_id: int, chat_id: int, bc_id: str, revision: str) -> bool:
    owner = db.get_user_by_connection(bc_id)
    if not owner or owner["user_id"] != owner_id:
        return False
    mute = db.get_mute(owner_id, chat_id)
    return bool(mute and mute["revision"] == revision)


async def _delete_for_active_mute(
    bot: Bot, bc_id: str, message_id: int, owner_id: int, chat_id: int, revision: str
) -> bool:
    """Retry only idempotent deletion after a transient error, while this mute is current."""
    uncertain = False
    for attempt in range(MUTE_DELETE_ATTEMPTS):
        if not _mute_revision_is_current(owner_id, chat_id, bc_id, revision):
            return False
        mark_self_deleted(bc_id, message_id)
        delay = 0.0
        try:
            deleted = await bot.delete_business_messages(
                business_connection_id=bc_id, message_ids=[message_id]
            )
            if deleted is True:
                return True
            if not uncertain:
                SELF_DELETED_IDS.pop((bc_id, message_id), None)
            return False
        except TelegramRetryAfter as exc:
            # Telegram rejected this attempt. Never retry before its full wait.
            delay = max(0.0, float(exc.retry_after)) + 0.2
            if delay > MUTE_RETRY_WAIT_LIMIT or attempt + 1 >= MUTE_DELETE_ATTEMPTS:
                if not uncertain:
                    SELF_DELETED_IDS.pop((bc_id, message_id), None)
                return False
        except TelegramForbiddenError:
            if not uncertain:
                SELF_DELETED_IDS.pop((bc_id, message_id), None)
            logger.info("Mute deletion stopped: permission denied (owner=%s chat=%s)", owner_id, chat_id)
            return False
        except (TelegramBadRequest, TelegramEntityTooLarge) as exc:
            low = str(exc).lower()
            if "message to delete not found" in low or "message not found" in low:
                return True  # Telegram explicitly confirms that the message is absent.
            if not uncertain:
                SELF_DELETED_IDS.pop((bc_id, message_id), None)
            logger.info("Mute deletion stopped: permanent Telegram rejection (owner=%s chat=%s)", owner_id, chat_id)
            return False
        except (TimeoutError, TelegramNetworkError, TelegramServerError, OSError):
            uncertain = True  # The server may already have applied this idempotent deletion.
            delay = 0.4 * (attempt + 1)
        except Exception:
            logger.exception("Unexpected mute deletion failure (owner=%s chat=%s)", owner_id, chat_id)
            if not uncertain:
                SELF_DELETED_IDS.pop((bc_id, message_id), None)
            return False
        if attempt + 1 >= MUTE_DELETE_ATTEMPTS:
            return False
        await asyncio.sleep(delay)
    return False


async def hard_delete_business_message(
    bot: Bot, bc_id: str, message_id: int, hard: bool = False, *, owner_id: int, chat_id: int
) -> bool:
    """One bounded deletion job per message and mute revision; no background sweeper."""
    mute = db.get_mute(owner_id, chat_id)
    if not mute or not _mute_revision_is_current(owner_id, chat_id, bc_id, mute["revision"]):
        return False
    key = (owner_id, chat_id, bc_id, message_id, mute["revision"])
    now = time.monotonic()
    for old_key, (timestamp, _) in list(MUTE_DELETE_RECENT.items()):
        if now - timestamp > MUTE_DELETE_RECENT_TTL:
            MUTE_DELETE_RECENT.pop(old_key, None)
    if key in MUTE_DELETE_RECENT:
        return MUTE_DELETE_RECENT[key][1]
    task = MUTE_DELETE_TASKS.get(key)
    if task is None:
        task = asyncio.create_task(_delete_for_active_mute(bot, bc_id, message_id, owner_id, chat_id, mute["revision"]))
        MUTE_DELETE_TASKS[key] = task
    try:
        result = await asyncio.shield(task)
        MUTE_DELETE_RECENT[key] = (time.monotonic(), result)
        while len(MUTE_DELETE_RECENT) > 4096:
            MUTE_DELETE_RECENT.pop(next(iter(MUTE_DELETE_RECENT)))
        return result
    except asyncio.CancelledError:
        if task.cancelled():
            return False  # Explicit unmute cancelled the shared deletion job.
        raise
    finally:
        if task.done() and MUTE_DELETE_TASKS.get(key) is task:
            MUTE_DELETE_TASKS.pop(key, None)


def partner_muted_owner(owner_id: int, chat_id: int) -> bool:
    """Не восстанавливаем сообщения при известном встречном муте Daruv."""
    try:
        # у собеседника мут записан как (owner=собеседник, chat=владелец)
        return db.get_mute(chat_id, owner_id) is not None
    except Exception:
        # Не отправляем сообщение, если проверить состояние мута невозможно.
        return True


def _prune_antimute_cache() -> None:
    now_ts = time.time()
    for key, item in list(ANTIMUTE_CACHE.items()):
        if now_ts - item["ts"] > ANTIMUTE_WINDOW_SEC:
            ANTIMUTE_CACHE.pop(key, None)
            ANTIMUTE_HANDLED_IDS[key] = now_ts
    for key, ts in list(ANTIMUTE_HANDLED_IDS.items()):
        if now_ts - ts > ANTIMUTE_HANDLED_TTL:
            ANTIMUTE_HANDLED_IDS.pop(key, None)


def _reset_antimute_session(owner_id: int, chat_id: int) -> None:
    """Смена режима инвалидирует и кэш, и уже запланированные задачи."""
    key = (owner_id, chat_id)
    ANTIMUTE_SESSIONS[key] = ANTIMUTE_SESSIONS.get(key, 0) + 1
    for message_key, item in list(ANTIMUTE_CACHE.items()):
        if item["owner_id"] == owner_id and item["chat_id"] == chat_id:
            ANTIMUTE_CACHE.pop(message_key, None)


def _antimute_is_current(bc_id: str, item: dict[str, Any]) -> bool:
    """Повторно проверяем разрешение перед отправкой, в том числе после ожидания."""
    try:
        owner_id, chat_id = item["owner_id"], item["chat_id"]
        owner = db.get_user_by_connection(bc_id)
        return bool(
            owner
            and owner["user_id"] == owner_id
            and item["session"] == ANTIMUTE_SESSIONS.get((owner_id, chat_id), 0)
            and 0 <= time.time() - item["ts"] <= ANTIMUTE_WINDOW_SEC
            and db.has_plus(owner_id)
            and prefs.history_enabled(db.conn, owner_id)
            and db.is_antimute_enabled(owner_id, chat_id)
            and not partner_muted_owner(owner_id, chat_id)
        )
    except Exception:
        return False


def _cache_antimute_message(message: Message, owner_id: int, bc_id: str, chat_id: int) -> None:
    """Кэшируем только исходное сообщение владельца, без эха от бизнес-ботов."""
    if getattr(message, "sender_business_bot", None):
        return
    if not message.from_user or message.from_user.id != owner_id:
        return
    _prune_antimute_cache()
    key = (bc_id, chat_id, message.message_id)
    if key in ANTIMUTE_CACHE or key in ANTIMUTE_HANDLED_IDS:
        return
    ctype, content, file_id = extract_message_payload(message)
    if ctype == "other":
        return
    original_date = getattr(message, "date", None)
    original_ts = original_date.timestamp() if original_date is not None else time.time()
    item = {
        "owner_id": owner_id,
        "chat_id": chat_id,
        "original_message_id": message.message_id,
        "content_type": ctype,
        "text": content,
        "file_id": file_id,
        "entities": list((message.entities if ctype == "text" else message.caption_entities) or []),
        "ts": original_ts,
        "session": ANTIMUTE_SESSIONS.get((owner_id, chat_id), 0),
    }
    if _antimute_is_current(bc_id, item):
        ANTIMUTE_CACHE[key] = item


def _update_antimute_message(message: Message, owner_id: int, bc_id: str, chat_id: int) -> None:
    """Правка обновляет содержимое, но не продлевает окно и не создаёт новый оригинал."""
    item = ANTIMUTE_CACHE.get((bc_id, chat_id, message.message_id))
    if not item or item["owner_id"] != owner_id or getattr(message, "sender_business_bot", None):
        return
    ctype, content, file_id = extract_message_payload(message)
    if ctype == "other" or not _antimute_is_current(bc_id, item):
        ANTIMUTE_CACHE.pop((bc_id, chat_id, message.message_id), None)
        return
    item.update(
        content_type=ctype, text=content, file_id=file_id,
        entities=list((message.entities if ctype == "text" else message.caption_entities) or []),
    )


def _take_antimute_message(bc_id: str, chat_id: int, message_id: int, owner_id: int) -> dict[str, Any] | None:
    """Атомарно забираем оригинал: повтор события удаления не создаст новую задачу."""
    key = (bc_id, chat_id, message_id)
    item = ANTIMUTE_CACHE.pop(key, None)
    if not item or key in ANTIMUTE_HANDLED_IDS:
        return None
    ANTIMUTE_HANDLED_IDS[key] = time.time()
    if item["owner_id"] != owner_id or not _antimute_is_current(bc_id, item):
        return None
    return item

async def check_delete_rights(bot: Bot, bc_id: str, owner_id: int | None = None) -> bool | None:
    """Есть ли у бота право удалять сообщения собеседников. None — не удалось выяснить."""
    try:
        conn = await bot.get_business_connection(business_connection_id=bc_id)
    except Exception:
        return None
    if not getattr(conn, "is_enabled", False):
        return False
    if owner_id is not None and getattr(getattr(conn, "user", None), "id", None) != owner_id:
        return False
    if getattr(conn, "id", bc_id) != bc_id:
        return False
    rights = getattr(conn, "rights", None)
    if rights is not None:
        val = getattr(rights, "can_delete_all_messages", None)
        if val is not None:
            return bool(val)
    return None


async def _mute_owner_notice(bot: Bot, owner_id: int, text: str) -> None:
    """Manual-command feedback stays in the owner's private bot conversation."""
    with suppress(Exception):
        await bot.send_message(chat_id=owner_id, text=text)


async def _discard_mute_notice(bot: Bot, bc_id: str, message_id: int | None) -> None:
    if not message_id:
        return
    mark_self_deleted(bc_id, message_id)
    try:
        await bot.delete_business_messages(business_connection_id=bc_id, message_ids=[message_id])
    except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter):
        SELF_DELETED_IDS.pop((bc_id, message_id), None)
    except Exception:
        pass  # An ambiguous result must not trigger another send or deletion loop.


async def apply_outgoing_message_style(bot: Bot, message: Message, owner_id: int) -> Message:
    """Edit only new, plain messages authored by the opting-in account."""
    sender = message.from_user
    text = message.text
    connection = message.business_connection_id
    if (not text or not connection or not sender or sender.id != owner_id or sender.is_bot
            or message.chat.type != "private" or message.chat.id == owner_id
            or message.sender_business_bot or message.entities or message.forward_origin
            or message.via_bot or message.reply_markup or message.has_protected_content
            or text.lstrip().startswith((".", "/", "!"))):
        return message
    # Delayed/replayed updates should not change old conversations.
    if time.time() - message.date.timestamp() > 20:
        return message
    key = prefs.outgoing_style(db.conn, owner_id)
    if key == "natural":
        return message
    styled = prefs.stylize(text, key)
    if not styled or styled == text or len(styled.encode("utf-16-le")) // 2 > 4096:
        return message
    try:
        edited = await bot.edit_message_text(
            business_connection_id=connection, chat_id=message.chat.id,
            message_id=message.message_id, text=styled, parse_mode=None,
        )
    except (TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError):
        return message  # Keep the original; don't send a duplicate or retry.
    _note_owner_activity(owner_id)
    acquisition.mark(db.conn, owner_id, "styled")
    return edited if isinstance(edited, Message) else message.model_copy(update={"text": styled})


# Медиа, которые уже начали сохраняться / сохранены.
# Общий ключ нужен, чтобы ранний захват и сохранение из reply не дублировали файл.
VAULTY_MEDIA_SAVED: dict[tuple, float] = {}


def _get_business_media(message: Message | None) -> tuple[str, str | None]:
    """Возвращает тип и file_id медиа из сообщения Business API."""
    if message is None:
        return "other", None
    ctype, _content, file_id = extract_message_payload(message)
    return ctype, file_id


async def _capture_business_media_early(
    bot: Bot,
    source: Message,
    owner_id: int,
    peer_label: str,
    *,
    from_reply: bool = False,
    business_connection_id: str | None = None,
) -> str:
    """Send permitted media to the owner by file ID, without a second copy on disk."""
    if not prefs.history_enabled(db.conn, owner_id):
        return "paused"
    connection = business_connection_id or source.business_connection_id
    owner = db.get_user_by_connection(connection)
    if not owner or owner["user_id"] != owner_id or not db.has_plus(owner_id):
        return "paused"
    # Согласие собеседника: без подписи «разрешаю сохранить в daruv» не сохраняем.
    if not media_save_allowed(source, owner_id):
        return "blocked"
    ctype, file_id = _get_business_media(source)
    supported = {
        "photo", "video", "video_note", "voice", "audio",
        "document", "sticker", "animation",
    }
    if ctype not in supported or not file_id:
        return "unavailable"

    key = (
        business_connection_id or source.business_connection_id,
        source.chat.id,
        source.message_id,
    )
    now = time.time()
    for old_key in [k for k, ts in VAULTY_MEDIA_SAVED.items() if now - ts > 3600]:
        VAULTY_MEDIA_SAVED.pop(old_key, None)
    if key in VAULTY_MEDIA_SAVED:
        return "duplicate"
    # Ставим блокировку до первого await, чтобы параллельный reply не создал дубль.
    VAULTY_MEDIA_SAVED[key] = now

    labels = {
        "photo": "фото", "video": "видео", "video_note": "кружок",
        "voice": "голосовое", "audio": "аудио", "document": "документ",
        "sticker": "стикер", "animation": "GIF",
    }
    stamp = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    title = "Медиа сохранено по ответу" if from_reply else "Входящее медиа сохранено сразу"
    caption = (
        f"◈ <b>{title}</b>\n"
        f"───────────────\n"
        f"○ Чат: <b>{html.escape(peer_label)}</b>\n"
        f"○ Тип: <b>{labels.get(ctype, ctype)}</b> · <code>{stamp}</code>"
    )
    if source.caption:
        caption += f"\n\n{html.escape(source.caption[:650])}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
    )

    async def send_media(payload: Any) -> None:
        if ctype == "photo":
            await bot.send_photo(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "video":
            await bot.send_video(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "voice":
            await bot.send_voice(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "audio":
            await bot.send_audio(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "animation":
            await bot.send_animation(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "document":
            await bot.send_document(owner_id, payload, caption=caption, reply_markup=kb)
        elif ctype == "video_note":
            await bot.send_message(owner_id, caption, reply_markup=kb)
            await bot.send_video_note(owner_id, payload)
        elif ctype == "sticker":
            await bot.send_message(owner_id, caption, reply_markup=kb)
            await bot.send_sticker(owner_id, payload)

    try:
        await send_media(file_id)
    except Exception as exc:
        VAULTY_MEDIA_SAVED.pop(key, None)
        logger.warning("Не удалось сохранить разрешённое медиа (%s)", type(exc).__name__)
        return "failed"
    return "saved"


REPLY_MEDIA_NOTICES: dict[tuple, float] = {}
MEDIA_PERMISSION_REQUESTS: dict[str, tuple[int, str, int, float]] = {}
MEDIA_PERMISSION_COOLDOWN: dict[tuple[int, int], float] = {}
MEDIA_PERMISSION_TTL = 600
MEDIA_PERMISSION_INTERVAL = 1800


def _prune_media_permission_requests(now: float) -> None:
    for token, request in list(MEDIA_PERMISSION_REQUESTS.items()):
        if request[3] <= now:
            MEDIA_PERMISSION_REQUESTS.pop(token, None)
    for key, until in list(MEDIA_PERMISSION_COOLDOWN.items()):
        if until <= now:
            MEDIA_PERMISSION_COOLDOWN.pop(key, None)


@router.callback_query(F.data.startswith("media:permission:"))
async def cb_media_permission(callback: CallbackQuery, bot: Bot) -> None:
    """Ask the sender for a new, ordinary photo with explicit permission."""
    now = time.monotonic()
    _prune_media_permission_requests(now)
    token = callback.data.rsplit(":", 1)[-1]
    request = MEDIA_PERMISSION_REQUESTS.get(token)
    if not request:
        await callback.answer("Запрос устарел. Ответьте на фотографию заново.", show_alert=True)
        return
    owner_id, bc_id, chat_id, _expires = request
    if (callback.from_user.id != owner_id or not callback.message
            or callback.message.chat.type != "private" or callback.message.chat.id != owner_id):
        await callback.answer("Запрос недоступен.", show_alert=True)
        return
    owner = db.get_user_by_connection(bc_id)
    if (not owner or owner["user_id"] != owner_id
            or not has_onboarding_access(owner_id) or not db.has_plus(owner_id)
            or is_maintenance_blocked(owner_id)):
        await callback.answer("Проверьте подключение, доступ и Daruv Plus.", show_alert=True)
        return
    if db.get_mute(owner_id, chat_id):
        await callback.answer("Сначала снимите мут с собеседника.", show_alert=True)
        return
    key = (owner_id, chat_id)
    if key in MEDIA_PERMISSION_COOLDOWN:
        await callback.answer("Запрос уже отправлялся недавно.", show_alert=True)
        return
    # Reserve the one-time token before network I/O; no automatic retries.
    MEDIA_PERMISSION_REQUESTS.pop(token, None)
    MEDIA_PERMISSION_COOLDOWN[key] = now + MEDIA_PERMISSION_INTERVAL
    await callback.answer("Отправляю запрос")
    try:
        await bot.send_message(
            chat_id=chat_id, business_connection_id=bc_id,
            text=(
                "◈ Daruv · Запрос разрешения\n\n"
                "Собеседник просит разрешить сохранение фотографии в его личном чате с ботом Daruv.\n\n"
                "Если вы согласны, отправьте новую обычную фотографию без таймера с подписью:\n"
                "Разрешаю сохранить в Daruv\n\n"
                "Если не согласны, ничего не отправляйте. Исходная защищённая фотография "
                "не будет сохранена."
            ),
        )
    except Exception:
        logger.warning("Не удалось отправить запрос разрешения пользователю %s", owner_id)
        await _pk_dm(bot, owner_id, "Доставка запроса не подтверждена. Проверьте подключение Daruv.")
        return
    await _pk_dm(bot, owner_id, "✓ Запрос разрешения отправлен. Новая обычная фотография будет сохранена только с согласия отправителя.")


async def _reply_media_notice(
    bot: Bot, owner_id: int, source: Message, reason: str,
    *, business_connection_id: str | None = None,
) -> None:
    """Private, rate-limited feedback; never sends the original media or its contents."""
    messages = {
        "plus": "Сохранение медиа по ответу доступно с Daruv Plus.",
        "protected": "Telegram ограничивает сохранение этого вложения. Попросите отправителя прислать обычное фото без таймера с разрешением на сохранение.",
        "blocked": "Нет разрешения на сохранение этого вложения. Попросите отправителя прислать обычное фото с подписью «Разрешаю сохранить в Daruv».",
        "unavailable": "Telegram не передал доступное медиа в этом ответе. Сохранить отсутствующий файл невозможно.",
        "duplicate": "Это медиа уже сохранено или сейчас обрабатывается. Проверьте личный чат с Daruv.",
        "failed": "Telegram не позволил сохранить разрешённое вложение либо произошла ошибка доставки. Сохранение не подтверждено.",
    }
    text = messages.get(reason)
    if not text:
        return
    now = time.monotonic()
    key = (owner_id, source.chat.id, source.message_id, reason)
    for old in [k for k, ts in REPLY_MEDIA_NOTICES.items() if now - ts >= 300]:
        REPLY_MEDIA_NOTICES.pop(old, None)
    if key in REPLY_MEDIA_NOTICES:
        return
    REPLY_MEDIA_NOTICES[key] = now
    kb = None
    token = None
    sender = source.from_user
    ctype, _file_id = _get_business_media(source)
    if (reason in ("protected", "blocked") and business_connection_id
            and (ctype == "photo" or (reason == "protected" and ctype == "other"))
            and source.chat.type == "private" and source.chat.id != owner_id
            and sender and not sender.is_bot and sender.id == source.chat.id
            and not getattr(source, "forward_origin", None)
            and db.has_plus(owner_id) and has_onboarding_access(owner_id)):
        _prune_media_permission_requests(now)
        token = secrets.token_urlsafe(18)
        MEDIA_PERMISSION_REQUESTS[token] = (
            owner_id, business_connection_id, source.chat.id, now + MEDIA_PERMISSION_TTL,
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [styled_btn("Запросить разрешение", style="primary", callback_data=f"media:permission:{token}")]
        ])
    try:
        await bot.send_message(owner_id, "◈ Daruv · Сохранение медиа\n\n" + text, reply_markup=kb)
    except Exception:
        REPLY_MEDIA_NOTICES.pop(key, None)
        if token:
            MEDIA_PERMISSION_REQUESTS.pop(token, None)
        logger.warning("Не удалось отправить статус сохранения пользователю %s", owner_id)


async def auto_save_replied_media(
    bot: Bot, message: Message, owner_id: int, peer_label: str
) -> None:
    """Сохраняет только разрешённые вложения и объясняет причину отказа."""
    rep = message.reply_to_message
    if not prefs.history_enabled(db.conn, owner_id):
        return
    if rep is None or message.text and message.text.strip().casefold() in (".save", ".сейв"):
        return
    ctype, file_id = _get_business_media(rep)
    if ctype == "text":
        return
    if rep.has_protected_content:
        await _reply_media_notice(bot, owner_id, rep, "protected", business_connection_id=message.business_connection_id)
        return
    if not file_id:
        await _reply_media_notice(bot, owner_id, rep, "unavailable")
        return
    if not media_save_allowed(rep, owner_id):
        await _reply_media_notice(bot, owner_id, rep, "blocked", business_connection_id=message.business_connection_id)
        return
    if not db.has_plus(owner_id):
        await _reply_media_notice(bot, owner_id, rep, "plus")
        return
    status = await _capture_business_media_early(
        bot,
        rep,
        owner_id,
        peer_label,
        from_reply=True,
        business_connection_id=message.business_connection_id,
    )
    if status not in ("saved", "paused", "duplicate"):
        await _reply_media_notice(bot, owner_id, rep, status)



@router.business_message()
async def on_business_message(message: Message, bot: Bot) -> None:
    bc_id = message.business_connection_id
    if not bc_id or not message.from_user or getattr(message, "sender_business_bot", None):
        return

    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return
    owner_id = owner["user_id"]
    if not await ensure_business_access(bot, owner_id) or not connection_active(bc_id, owner_id):
        return
    chat_id = message.chat.id
    sender = message.from_user
    record = not message.has_protected_content and prefs.history_enabled(db.conn, owner_id)

    # ------------------------------------------------------------------
    # А) СООБЩЕНИЕ ОТ СОБЕСЕДНИКА (НЕ ВЛАДЕЛЬЦА)
    # ------------------------------------------------------------------
    if sender.id != owner_id:
        # 1. Проверяем активный мут. Каждое новое сообщение замученного удаляется,
        # включая повторно отправленные сообщения. Сам мут хранится в SQLite.
        mute = db.get_mute(owner_id, chat_id)
        if mute:
            await hard_delete_business_message(
                bot, bc_id, message.message_id, hard=_mute_is_hard(mute),
                owner_id=owner_id, chat_id=chat_id,
            )
            return

        # History and reply automation are independent. A paused account uses no text cache.
        ctype, content, file_id = extract_message_payload(message)
        if record:
            if file_id and not media_save_allowed(message, owner_id):
                file_id = None
            saved = history.store(db.conn, owner_id, message, (ctype, content, file_id))
            if saved and file_id and ctype != "text" and db.has_plus(owner_id):
                label = format_peer_label(sender.username or "", sender.full_name or "", chat_id)
                asyncio.create_task(_capture_business_media_early(bot, message, owner_id, label))

        with suppress(Exception):
            await pack_on_peer_message(bot, message, owner_id, bc_id, chat_id, ctype, content)

        # 3. Автореакция (.react, Plus)
        if db.has_plus(owner_id) and connection_active(bc_id, owner_id):
            react_emoji = db.get_auto_react(owner_id, chat_id)
            if react_emoji:
                with suppress(Exception):
                    await bot.set_message_reaction(
                        chat_id=chat_id,
                        message_id=message.message_id,
                        reaction=[ReactionTypeEmoji(emoji=react_emoji)],
                    )

        return

    # ------------------------------------------------------------------
    # Б) СООБЩЕНИЕ ОТ ВЛАДЕЛЬЦА АККАУНТА
    # ------------------------------------------------------------------
    if not getattr(message, "sender_business_bot", None):
        with suppress(Exception):
            daruv_auto.auto_owner_activity(db.conn, owner_id, chat_id)
    raw_text = normalize_dot_command((message.text or "").strip())

    # Резервный захват медиа из ответа владельца. Если ранний захват уже
    # сработал, общий ключ не даст отправить копию второй раз.
    if record and message.reply_to_message and message.reply_to_message.chat.id == chat_id:
        _uname = getattr(message.chat, "username", None) or ""
        _fname = (
            getattr(message.chat, "full_name", None)
            or getattr(message.chat, "first_name", None)
            or ""
        )
        asyncio.create_task(
            auto_save_replied_media(
                bot, message, owner_id, format_peer_label(_uname, _fname, chat_id)
            )
        )

    if not raw_text.startswith("."):
        with suppress(Exception):
            message = await apply_outgoing_message_style(bot, message, owner_id)
        if record and not message.has_protected_content and connection_active(bc_id, owner_id):
            saved = history.store(db.conn, owner_id, message, extract_message_payload(message))
            if saved and db.has_plus(owner_id):
                _cache_antimute_message(message, owner_id, bc_id, chat_id)
        return

    # Разбираем команду через точку
    cmd, arg = split_owner_command(raw_text)

    if (cmd in _KNOWN_CMD_SET or cmd in DL_ALIASES) and owner_id != ADMIN_ID:
        retention.visit(db.conn,owner_id,db.get_plan_price("30d"), present=False)

    # Удаляем исходную команду владельца, чтобы чат оставался чистым
    async def clean_cmd_msg() -> bool:
        mark_self_deleted(bc_id, message.message_id)
        with suppress(Exception):
            await bot.delete_business_messages(
                business_connection_id=bc_id,
                message_ids=[message.message_id],
            )
        return connection_active(bc_id, owner_id)

    def peer_display_name() -> str:
        uname = getattr(message.chat, "username", None) or ""
        fname = getattr(message.chat, "full_name", None) or getattr(message.chat, "first_name", None) or ""
        return format_peer_label(uname, fname, chat_id)

    if cmd in reminders.ALIASES:
        if not await clean_cmd_msg():
            return
        await send_reminder_screen(bot, owner_id, reminders.ALIASES[cmd], arg)
        return

    # Бесплатные эффекты проверяются до платного каталога и upsell.
    effect_name = FREE_EFFECT_ALIASES.get(cmd)
    if effect_name:
        if not await clean_cmd_msg():
            return
        await handle_free_effect(bot, message, owner_id, bc_id, chat_id, effect_name, arg, peer_display_name())
        return

    # Нет Plus, а команда платная -> один раз в сутки предлагаем в личке бота
    if is_plus_command(cmd) and not db.has_plus(owner_id):
        asyncio.create_task(send_upsell(bot, owner_id, "cmd", f"Команда {cmd}"))

    # ---------- Скачивание ----------
    if cmd in DL_ALIASES:
        if not await clean_cmd_msg():
            return
        rep = message.reply_to_message
        asyncio.create_task(
            handle_download(bot, owner_id, chat_id, bc_id, cmd, arg, (rep.text or rep.caption or "") if rep and not rep.has_protected_content and rep.chat.id == chat_id else "")
        )
        return

    # Бесплатные инструменты и статические игровые ответы.
    free_name = FREE_ALIASES.get(cmd)
    if free_name:
        if not await clean_cmd_msg():
            return
        try:
            if await handle_free_command(
                bot, message, owner_id, bc_id, chat_id, free_name, arg, peer_display_name()
            ):
                _tool_used(owner_id)
        except Exception as exc:
            logger.warning("Ошибка команды %s: %s", cmd, type(exc).__name__)
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, f"✕ <b>Ошибка команды</b> <code>{html.escape(cmd)}</code>.", delay=4.0
                )
            )
        return

    pack_name = PACK_ALIASES.get(cmd)
    if pack_name:
        if not await clean_cmd_msg():
            return
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id,
                    f"✦ Команда <code>{html.escape(cmd)}</code> доступна только с <b>Daruv Plus</b>.",
                    delay=4.0,
                )
            )
            return
        try:
            await handle_pack_command(
                bot, message, owner_id, bc_id, chat_id, pack_name, arg, peer_display_name()
            )
        except Exception as exc:
            logger.warning("Ошибка команды %s: %s", cmd, type(exc).__name__)
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, f"✕ <b>Ошибка команды</b> <code>{html.escape(cmd)}</code>. Попробуй ещё раз.", delay=4.0
                )
            )
        return

    # ---------- .mute / .мут ----------
    if cmd in (".mute", ".мут"):
        cancel_mute_operations(owner_id, chat_id)
        command_token = object()
        command_key = (owner_id, chat_id)
        MUTE_COMMANDS[command_key] = command_token
        try:
            if not await clean_cmd_msg():
                return
            if MUTE_COMMANDS.get(command_key) is not command_token:
                return
            if arg and not re.fullmatch(r"\d{1,16}\s*[smhdсмчд]?", arg.strip().lower()):
                await _mute_owner_notice(bot, owner_id, "Формат: <code>.mute 10m</code>; без времени — бессрочно.")
                return
            seconds, label = parse_duration(arg)
            until_ts = (int(time.time()) + seconds) if seconds > 0 else 0
            if (arg and seconds <= 0) or until_ts >= 2 ** 63:
                await _mute_owner_notice(bot, owner_id, "Укажи положительное время, например <code>.mute 10m</code>.")
                return

            delete_rights = await check_delete_rights(bot, bc_id, owner_id)
            if MUTE_COMMANDS.get(command_key) is not command_token:
                return
            connection_owner = db.get_user_by_connection(bc_id)
            if not connection_owner or connection_owner["user_id"] != owner_id:
                await _mute_owner_notice(bot, owner_id, "Подключение Daruv выключено. Новый мут не включён.")
                return
            if delete_rights is not True:
                text = (
                    "Для мута включи у Daruv право <b>«Удалять полученные сообщения»</b> в настройках Telegram Business."
                    if delete_rights is False else
                    "Права Telegram не подтверждены. Настройки мута не изменены."
                )
                await _mute_owner_notice(bot, owner_id, text)
                return

            # Start before the card request, then only attach its ID with a revision check.
            until_ts = (int(time.time()) + seconds) if seconds > 0 else 0
            revision = db.set_mute(owner_id, chat_id, until_ts, None, hard=1)
            _tool_used(owner_id)
            unmute_kb = InlineKeyboardMarkup(inline_keyboard=[[
                styled_btn("○ Размутить", style="success",
                           callback_data=f"unmute:{owner_id}:{chat_id}:{revision}")
            ]])
            notice_text = (
                f"✕ <b>Вы замучены</b> ({label})\n"
                f"───────────────\n"
                f"Включено автоматическое удаление входящих сообщений."
            )
            try:
                sent = await send_mute_card(bot, bc_id, chat_id, notice_text, unmute_kb)
            except Exception:
                logger.info("Mute card delivery was not confirmed (owner=%s chat=%s)", owner_id, chat_id)
                if _mute_revision_is_current(owner_id, chat_id, bc_id, revision):
                    await _mute_owner_notice(bot, owner_id, f"Мут включён ({label}). Подтверждение карточки не получено.")
                return
            if (MUTE_COMMANDS.get(command_key) is not command_token
                    or not _mute_revision_is_current(owner_id, chat_id, bc_id, revision)
                    or not db.update_mute_notice(owner_id, chat_id, revision, sent.message_id)):
                await _discard_mute_notice(bot, bc_id, sent.message_id)
        finally:
            if MUTE_COMMANDS.get(command_key) is command_token:
                MUTE_COMMANDS.pop(command_key, None)
        return

    # ---------- .unmute / .размут ----------
    if cmd in (".unmute", ".размут"):
        cancel_mute_operations(owner_id, chat_id)
        previous_mute = db.get_mute(owner_id, chat_id)
        db.remove_mute(owner_id, chat_id)
        if not await clean_cmd_msg():
            return
        if previous_mute:
            _tool_used(owner_id)
            await _discard_mute_notice(bot, bc_id, previous_mute["notice_msg_id"])
        await _mute_owner_notice(bot, owner_id, "Мут снят." if previous_mute else "В этом чате нет активного мута.")
        return

    # ---------- .stop / .стоп ----------
    if cmd in (".stop", ".стоп"):
        if not await clean_cmd_msg():
            return
        task = ACTIVE_FX_TASKS.pop((owner_id, chat_id), None)
        if task and not task.done():
            task.cancel()
            _tool_used(owner_id)
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Эффект остановлен.</b>", delay=2.5)
        )
        return

    # ---------- Автореакция ----------
    if cmd in (".react", ".реакция"):
        if not await clean_cmd_msg():
            return
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.react</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        if not arg or arg.lower() in ("off", "выкл"):
            db.set_auto_react(owner_id, chat_id, None)
            _tool_used(owner_id)
            asyncio.create_task(
                send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Автореакция выключена.</b>", delay=3.0)
            )
            return
        emoji = arg.split()[0]
        db.set_auto_react(owner_id, chat_id, emoji)
        _tool_used(owner_id)
        asyncio.create_task(
            send_temp_business_notice(
                bot, bc_id, chat_id, f"✦ <b>Автореакция включена:</b> {html.escape(emoji)}", delay=3.0
            )
        )
        return

    # ---------- .save / .сейв (PLUS) ----------
    if cmd in (".save", ".сейв"):
        if not await clean_cmd_msg():
            return
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.save</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        if not message.reply_to_message:
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "○ Ответь командой <code>.save</code> на нужное сообщение.", delay=3.5
                )
            )
            return
        target = message.reply_to_message
        if not target.text and not media_save_allowed(target, owner_id):
            await _pk_dm(bot, owner_id, "Для сохранения попроси отправителя прислать файл с подписью «Разрешаю сохранить в Daruv».")
            return
        if target.has_protected_content:
            return
        ok = await send_saved_copy_to_owner(bot, owner_id, message.reply_to_message, peer_display_name())
        if ok:
            _tool_used(owner_id)
        asyncio.create_task(
            send_temp_business_notice(
                bot,
                bc_id,
                chat_id,
                "✓ <b>Сохранено в ЛС бота.</b>" if ok else "✕ <b>Не удалось сохранить сообщение.</b>",
                delay=2.5,
            )
        )
        return

    # ---------- .antimute (PLUS) ----------
    if cmd in (".antimute", ".антимут"):
        if not db.has_plus(owner_id):
            if not await clean_cmd_msg():
                return
            asyncio.create_task(
                send_temp_business_notice(
                    bot,
                    bc_id,
                    chat_id,
                    "✦ Команда <code>.antimute</code> доступна только с <b>Daruv Plus</b>.",
                    delay=4.0,
                )
            )
            return

        enabled = db.toggle_antimute(owner_id, chat_id)
        _tool_used(owner_id)
        _reset_antimute_session(owner_id, chat_id)
        # Выключение отменяет ожидающую отправку до первого сетевого ожидания.
        if not await clean_cmd_msg():
            return
        status_txt = (
            "✦ <b>Anti-Mute включён.</b>\nОдна попытка восстановления, без повторной цепочки."
            if enabled
            else "○ <b>Anti-Mute выключен.</b>"
        )
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, status_txt, delay=3.5)
        )
        return

    # ---------- .clear <N> (PLUS) ----------
    if cmd in (".clear", ".очистить"):
        if not await clean_cmd_msg():
            return
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot,
                    bc_id,
                    chat_id,
                    "✦ Команда <code>.clear</code> доступна только с <b>Daruv Plus</b>.",
                    delay=4.0,
                )
            )
            return

        if arg and (not arg.isascii() or not arg.isdigit() or len(arg)>2 or not 1<=int(arg)<=50):
            await _mute_owner_notice(bot, owner_id, "Формат: .clear 1–50")
            return
        limit = int(arg or 5)
        rows = db.conn.execute(
            "SELECT message_id FROM chat_log WHERE owner_id=? AND chat_id=? AND deleted=0 "
            "AND message_id<? AND ts>? ORDER BY message_id DESC LIMIT ?",
            (owner_id,chat_id,message.message_id,int(time.time())-48*3600,limit),
        ).fetchall()
        ids = [row[0] for row in rows]
        if not ids:
            await _mute_owner_notice(bot, owner_id, "Нет доступных сообщений за последние 48 часов.")
            return
        await _ask_cleanup(bot, owner_id, message, ids)
        return



# ----------------------------------------------------------------------------
# 9. ПЕРЕХВАТ УДАЛЁННЫХ И ОТРЕДАКТИРОВАННЫХ СООБЩЕНИЙ («УДАЛЁНКИ», .editlog, .antimute)
# ----------------------------------------------------------------------------

@router.edited_business_message()
async def on_edited_business_message(message: Message, bot: Bot) -> None:
    """Обновляет текст сообщения в истории при редактировании."""
    bc_id = message.business_connection_id
    if not bc_id or not message.from_user or getattr(message, "sender_business_bot", None):
        return

    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return
    owner_id = owner["user_id"]
    if not await ensure_business_access(bot, owner_id) or not connection_active(bc_id, owner_id):
        return
    chat_id = message.chat.id
    sender = message.from_user
    # Muting still works when the owner has turned history off.
    if sender.id != owner_id and (mute := db.get_mute(owner_id, chat_id)):
        await hard_delete_business_message(
            bot, bc_id, message.message_id, hard=_mute_is_hard(mute),
            owner_id=owner_id, chat_id=chat_id,
        )
        return
    if not prefs.history_enabled(db.conn, owner_id):
        return
    kind, content, file_id = extract_message_payload(message)
    if file_id and not media_save_allowed(message, owner_id):
        file_id = None
    changed = history.edit(db.conn, owner_id, message, (kind, content, file_id))
    if sender.id == owner_id:
        if changed:
            _update_antimute_message(message, owner_id, bc_id, chat_id)
        else:
            ANTIMUTE_CACHE.pop((bc_id, chat_id, message.message_id), None)


@router.deleted_business_messages()
async def on_deleted_business_messages(event: BusinessMessagesDeleted, bot: Bot) -> None:
    bc_id = event.business_connection_id
    chat_id = event.chat.id
    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return
    owner_id = owner["user_id"]
    if not await ensure_business_access(bot, owner_id) or not connection_active(bc_id, owner_id):
        return
    has_plus = db.has_plus(owner_id)
    if not prefs.history_enabled(db.conn, owner_id):
        return
    mids = [i for i in event.message_ids if not is_self_deleted(bc_id, i)]
    if not mids:
        return
    cached_items = history.mark_deleted(db.conn, owner_id, bc_id, chat_id, mids)
    if has_plus:
        for mid in mids:
            item = _take_antimute_message(bc_id, chat_id, mid, owner_id)
            if item:
                asyncio.create_task(_antimute_redeliver(bot, bc_id, item))
    deleted_items = [
        {
            "peer_label": format_peer_label(cached["sender_username"], cached["sender_name"], chat_id),
            "content_type": cached["content_type"],
            "text": cached["text_content"],
            "file_id": cached["file_id"],
        }
        for cached in cached_items
    ]

    # Уведомляем владельца в ЛС бота: сразу ник собеседника и текст удалённого сообщения
    if not deleted_items:
        return

    hide_kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
    )

    if has_plus:
        for item in deleted_items:
            if not prefs.history_enabled(db.conn, owner_id) or not db.get_user_by_connection(bc_id):
                break
            await _send_deleted_notice(bot, owner_id, item, hide_kb)
    else:
        peer_label = deleted_items[-1]["peer_label"]
        safe_peer = html.escape(peer_label)
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn("✦ Купить Plus · Посмотреть", style="success", callback_data="shop")],
                [styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")],
            ]
        )
        with suppress(TelegramBadRequest, TelegramForbiddenError):
            await bot.send_message(
                chat_id=owner_id,
                text=(
                    f"<b>Удалённое сообщение</b> · {safe_peer}\n"
                    "Список доступен с Plus. Остановить запись можно через /privacy."
                ),
                reply_markup=kb,
            )


async def _send_deleted_notice(
    bot: Bot,
    owner_id: int,
    item: dict[str, Any],
    reply_markup: InlineKeyboardMarkup,
) -> None:
    """Шлёт владельцу: «Катя удалил сообщение» + сам текст/медиа сразу в уведомлении."""
    safe_peer = html.escape(item["peer_label"])
    ctype = item["content_type"]
    text = item["text"] or ""
    file_id = item["file_id"]
    head = f"<b>Удалённое сообщение</b> · {safe_peer}"

    try:
        if ctype == "text" or not file_id:
            body = html.escape(text[:3500]) if text else "<i>[без текста]</i>"
            await bot.send_message(
                chat_id=owner_id,
                text=f"{head}\n<blockquote>{body}</blockquote>",
                reply_markup=reply_markup,
            )
            return

        cap = f"{head} · <i>[{html.escape(ctype)}]</i>"
        if text:
            cap += f"\n<blockquote>{html.escape(text[:700])}</blockquote>"

        if ctype == "photo":
            await bot.send_photo(owner_id, file_id, caption=cap, reply_markup=reply_markup)
        elif ctype == "video":
            await bot.send_video(owner_id, file_id, caption=cap, reply_markup=reply_markup)
        elif ctype == "voice":
            await bot.send_voice(owner_id, file_id, caption=cap, reply_markup=reply_markup)
        elif ctype == "audio":
            await bot.send_audio(owner_id, file_id, caption=cap, reply_markup=reply_markup)
        elif ctype == "animation":
            await bot.send_animation(owner_id, file_id, caption=cap, reply_markup=reply_markup)
        elif ctype == "video_note":
            await bot.send_message(owner_id, head + " · <i>[кружок]</i>")
            await bot.send_video_note(owner_id, file_id, reply_markup=reply_markup)
        elif ctype == "sticker":
            await bot.send_message(owner_id, head + " · <i>[стикер]</i>")
            await bot.send_sticker(owner_id, file_id, reply_markup=reply_markup)
        else:
            await bot.send_document(owner_id, file_id, caption=cap, reply_markup=reply_markup)
    except (TelegramBadRequest, TelegramForbiddenError) as e:
        logger.debug("Не удалось отправить уведомление об удалении: %s", e)


async def _antimute_redeliver(bot: Bot, bc_id: str, item: dict[str, Any]) -> None:
    """Одна отправка исходного сообщения, без обфускации, ретраев и цепочки копий."""
    # Ставим флаг до первого await: одну задачу нельзя запустить дважды.
    if item.get("claimed"):
        return
    item["claimed"] = True
    if not _antimute_is_current(bc_id, item):
        return
    await asyncio.sleep(0.2)
    if not _antimute_is_current(bc_id, item):
        return
    ctype = item["content_type"]
    body = item["text"] or ""
    file_id = item["file_id"]
    entities = item.get("entities") or None
    # Telegram entities используют смещения в исходном тексте. HTML и невидимые
    # символы не добавляем; отключаем parse_mode даже для обычного текста с '<'.
    text_kw = {"parse_mode": None, "entities": entities}
    cap_kw = {"parse_mode": None, "caption_entities": entities}
    common = {"chat_id": item["chat_id"], "business_connection_id": bc_id}

    try:
        if ctype == "text" and body:
            sent = await bot.send_message(text=body, **text_kw, **common)
        elif ctype == "photo" and file_id:
            sent = await bot.send_photo(photo=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "voice" and file_id:
            sent = await bot.send_voice(voice=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "video" and file_id:
            sent = await bot.send_video(video=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "video_note" and file_id:
            sent = await bot.send_video_note(video_note=file_id, **common)
        elif ctype == "audio" and file_id:
            sent = await bot.send_audio(audio=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "document" and file_id:
            sent = await bot.send_document(document=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "animation" and file_id:
            sent = await bot.send_animation(animation=file_id, caption=body or None, **cap_kw, **common)
        elif ctype == "sticker" and file_id:
            sent = await bot.send_sticker(sticker=file_id, **common)
        else:
            return
        # Удаление восстановленной копии не начинает новую цепочку. Событие эха,
        # пришедшее до ответа API, отсеивается по sender_business_bot в кэше.
        key = (bc_id, item["chat_id"], sent.message_id)
        ANTIMUTE_HANDLED_IDS[key] = time.time()
        ANTIMUTE_CACHE.pop(key, None)
    except Exception as exc:
        # При тайм-ауте результат отправки неизвестен. Повтор мог бы создать
        # дубликат; при Forbidden/RetryAfter тоже останавливаемся молча.
        logger.debug("Anti-mute restore stopped: %s", type(exc).__name__)


# ============================================================================
# ТОЧКА ВХОДА
# ============================================================================

async def main() -> None:
    global BOT_USERNAME

    if not BOT_TOKEN:
        raise RuntimeError(
            "Не задан BOT_TOKEN. Укажи новый токен бота в переменной окружения BOT_TOKEN."
        )

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    bot.session.middleware(DaruvWatermarkMiddleware())

    # Автоматически определяем актуальный @username бота
    try:
        me = await bot.get_me()
        if me.username and re.fullmatch(r"[a-zA-Z0-9_]{1,32}", me.username):
            BOT_USERNAME = me.username
        daruv_config.require_owner(me.username or "")
        os.environ["BOT_USERNAME"] = BOT_USERNAME
        await setup_telegram(bot, me)
        os.environ["DARUV_INLINE_ACTIVE"] = "1" if INLINE_ACTIVE else "0"
    except BaseException:
        await bot.session.close()
        raise
    logger.info("Запущен бот @%s · Daruv v%s", BOT_USERNAME, miniappdaruv.VERSION)

    # Запускаем отдельный Mini App сервер (порт 3000) в фоновом потоке, если файл лежит рядом
    miniapp_server = None
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        miniapp_server = miniappdaruv.start_background_server()
    except ImportError:
        logger.warning(
            "Встроенный Mini App недоступен — Mini App сервер не запущен."
        )
    except Exception as exc:
        logger.error("Не удалось запустить фоновый Mini App сервер: %s", type(exc).__name__)

    try:
        await bot.set_my_commands(
            [BotCommand(command=name, description=title) for name, title in PRIVATE_COMMANDS.items()],
            scope=BotCommandScopeAllPrivateChats(),
        )
    except Exception as exc:
        logger.warning("Не удалось обновить список команд: %s", type(exc).__name__)

    if launch_url := miniapp_launch_url():
        try:
            from aiogram.types import MenuButtonWebApp
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Daruv App", web_app=WebAppInfo(url=launch_url))
            )
        except Exception as exc:
            logger.warning("Не удалось установить кнопку приложения: %s", type(exc).__name__)
    else:
        logger.warning("MINIAPP_URL не задан (нужен https://) — кнопки Mini App в боте скрыты.")

    scheduler_task = asyncio.create_task(pack_scheduler_loop(bot))
    maintenance_task = asyncio.create_task(maintenance_loop(bot))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    # Явно подписываемся на все нужные типы апдейтов, включая Business / Chat Automation
    allowed = dp.resolve_used_update_types()
    # Keep queued updates, including successful Stars payments, across redeploys.
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=allowed, close_bot_session=False)
    finally:
        pending = [scheduler_task, maintenance_task, *ACTIVE_FX_TASKS.values()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await bot.session.close()
        if miniapp_server is not None:
            miniapp_server.shutdown()
            miniapp_server.server_close()
            logger.info("Mini App сервер остановлен.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")
