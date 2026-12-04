"""
Daruv Bot (@daruv_bot) — минималистичный бот автоматизации личных чатов Telegram.
Поддерживает современные возможности Telegram Bot API (2026):
- Автоматическая установка и обновление необходимых библиотек при запуске
- Цветные inline-кнопки: style = "primary" (синяя), "success" (зелёная), "danger" (красная)
- Копирование текста в один клик (CopyTextButton)
- Обязательная подписка на официальный канал и чат Daruv + реферальная система (30% на баланс)
- Внутренний баланс с пополнением через Stars и оплатой Plus с баланса или звёздами
- Профиль, двусторонняя тех. поддержка (фото, скриншоты, видео, голосовые, файлы)
- Расширенная админ-панель: фото для всех экранов, редактор цен, «Написать», TikTok-режим
- Экстренные админ-команды (/admin, /stopall, /maintenance, /backup, /giveplus, /addbal и др.)
- Автоматизация чатов / Business API (business_connection, business_message, deleted_business_messages)

Запуск (библиотеки установятся автоматически):
    python daruv_bot.py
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
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import suppress
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


# ============================================================================
# АВТОУСТАНОВКА НЕОБХОДИМЫХ БИБЛИОТЕК
# ============================================================================

def _pip_install(packages: list[str]) -> None:
    """Устанавливает или обновляет пакеты через pip (с фолбэком для Linux PEP 668)."""
    base_cmd = [sys.executable, "-m", "pip", "install", "--upgrade", *packages]
    try:
        subprocess.check_call(base_cmd)
    except subprocess.CalledProcessError:
        # На новых версиях Ubuntu/Debian/Termux может требоваться --break-system-packages
        subprocess.check_call([*base_cmd, "--break-system-packages"])


def _ensure_optional() -> None:
    """Необязательные библиотеки для Plus-команд (.tts, .tr, .qr, .quote, .stt). Сбой установки не критичен."""
    wanted = [
        ("gtts", "gTTS"),
        ("deep_translator", "deep-translator"),
        ("qrcode", "qrcode[pil]"),
        ("PIL", "Pillow"),
        ("speech_recognition", "SpeechRecognition"),
        ("yt_dlp", "yt-dlp"),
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
    """
    Проверяет наличие всех нужных библиотек перед стартом бота.
    Если aiogram не установлен или устарел (нет Business API / CopyTextButton),
    автоматически скачивает и устанавливает самую свежую версию.
    """
    to_install: list[str] = []

    if importlib.util.find_spec("aiogram") is None:
        to_install.append("aiogram")
    else:
        try:
            import aiogram.types as _tg_types

            if not (
                hasattr(_tg_types, "BusinessConnection")
                and hasattr(_tg_types, "CopyTextButton")
            ):
                to_install.append("aiogram")
        except Exception:
            to_install.append("aiogram")

    if not to_install:
        _ensure_optional()
        return

    print(f"[Daruv Bot] Автоустановка библиотек: {', '.join(to_install)} ...")
    try:
        _pip_install(to_install)
        importlib.invalidate_caches()
        _ensure_optional()
        print("[Daruv Bot] Библиотеки успешно установлены! Запускаю бота...")
    except Exception as exc:
        print(
            f"[Daruv Bot] Ошибка автоустановки библиотек: {exc}\n"
            f"Попробуй выполнить вручную: {sys.executable} -m pip install -U aiogram"
        )
        sys.exit(1)


ensure_dependencies()

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import Default, DefaultBotProperties
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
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
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BusinessConnection,
    BusinessMessagesDeleted,
    CallbackQuery,
    CopyTextButton,
    BufferedInputFile,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReactionTypeEmoji,
    WebAppInfo,
)

# ============================================================================
# КОНФИГУРАЦИЯ
# ============================================================================

# Вставляй новый токен через переменную окружения BOT_TOKEN.
# Старый токен из исходного файла сюда намеренно не переносится.
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID: int = 8716189150
DEFAULT_BOT_USERNAME: str = "daruv_bot"
_DATA_DIR = os.getenv("DATA_DIR", "").strip()
_DB_CONFIGURED = os.getenv("DB_PATH", "").strip()
DB_PATH: str = os.path.abspath(
    _DB_CONFIGURED or (os.path.join(_DATA_DIR, "daruv.db") if _DATA_DIR else "daruv.db")
)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)


def migrate_legacy_database() -> None:
    """Однократно переносит старую daruv_bot.db в daruv.db через SQLite backup API."""
    legacy_path = os.path.join(os.path.dirname(DB_PATH), "daruv_bot.db")
    if os.path.abspath(legacy_path) == DB_PATH or os.path.exists(DB_PATH) or not os.path.isfile(legacy_path):
        return
    source = target = None
    try:
        source = sqlite3.connect(legacy_path, timeout=30)
        target = sqlite3.connect(DB_PATH, timeout=30)
        source.backup(target)
        print(f"[Daruv] Старая база перенесена: {legacy_path} -> {DB_PATH}")
    except Exception:
        with suppress(Exception):
            if os.path.exists(DB_PATH):
                os.remove(DB_PATH)
        raise
    finally:
        if target is not None:
            target.close()
        if source is not None:
            source.close()


migrate_legacy_database()

BACKUP_DIR: str = os.path.join(os.path.dirname(DB_PATH), "daruv_backups")
_BACKUP_LOCK = threading.Lock()
BACKUP_INTERVAL_SECONDS = 24 * 60 * 60
BACKUP_RETENTION = 30

# Нативная глубокая ссылка на раздел настроек Telegram (работает на iOS, iPadOS, Android и ПК)
SETTINGS_URL: str = "tg://settings/edit"

# Ссылка на Mini App (HTTPS-домен хостинга, где запущен daruv_miniapp_server.py).
# Задаётся переменной окружения MINIAPP_URL, например: https://your-domain.com
MINIAPP_URL: str = os.getenv("MINIAPP_URL", os.getenv("PUBLIC_BASE_URL", "")).strip()

# Эффект конфетти Telegram при успешной покупке Plus
CELEBRATION_EFFECT_ID: str = "5046509860389126442"
FIRE_EFFECT_ID: str = "5104841245755180586"

# Процент реферального вознаграждения (30% на баланс)
REFERRAL_PERCENT: int = 30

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

# Лимиты и кэш в памяти
MAX_SPAM_COUNT: int = 100
USERS_PER_PAGE: int = 6
PEERS_PER_PAGE: int = 6
DELETED_PER_PAGE: int = 5

# Глобальное состояние в памяти (активные спам-задачи и ID удалённых самим ботом сообщений)
ACTIVE_SPAM_TASKS: dict[tuple[int, int], asyncio.Task] = {}
ACTIVE_FX_TASKS: dict[tuple[int, int], asyncio.Task] = {}
AFK_REPLY_COOLDOWN: dict[tuple[int, int], float] = {}  # (owner_id, chat_id) -> last reply ts
SELF_DELETED_IDS: dict[tuple[str, int], float] = {}  # (bc_id, msg_id) -> timestamp
ANTIMUTE_CACHE: dict[tuple[str, int], dict[str, Any]] = {}  # (bc_id, msg_id) -> info
MUTE_FAILURE_NOTICE_COOLDOWN: dict[tuple[str, int], float] = {}  # предупреждения о потере прав на удаление

# --- Жёсткий мут / жёсткий антимут -------------------------------------------
# Мут (.mute) всегда жёсткий: антимут собеседника (в том числе админский) его не пробивает.
# Поставь True, если хочешь, чтобы антимут пробивал и мут, поставленный через daruv.
ANTIMUTE_BEATS_DARUV_MUTE: bool = False
MUTE_DELETE_ATTEMPTS: int = 6        # сколько раз пытаться удалить сообщение замученного
ANTIMUTE_MAX_RETRIES: int = 15       # сколько раз заново отправлять удалённое сообщение
ANTIMUTE_WINDOW_SEC: float = 15.0    # если удалили позже, чем через столько секунд после отправки — это не мут-бот
ANTIMUTE_INVISIBLE = ("\u2060", "\u200b", "\u200c", "\u200d", "\u2063", "\u200e")
TIKTOK_DEMO_MSG_IDS: list[int] = []  # ID сообщений тест-сцен для очистки в 1 клик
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
    waiting_tiktok_custom = State()


class SupportStates(StatesGroup):
    waiting_user_message = State()
    waiting_admin_reply = State()


class TopUpStates(StatesGroup):
    waiting_custom_amount = State()


# ============================================================================
# БАЗА ДАННЫХ (SQLite с автоматической миграцией новых столбцов)
# ============================================================================

class Database:
    """Надёжное локальное хранилище пользователей, балансов, рефералов, мутов и удалёнок."""

    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_tables()
        self._migrate_tables()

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

            CREATE TABLE IF NOT EXISTS mutes (
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                until_ts INTEGER NOT NULL,      -- 0 = бессрочно, >0 = unix timestamp
                notice_msg_id INTEGER DEFAULT NULL,
                hard INTEGER DEFAULT 0,         -- все муты жёсткие (поле для совместимости)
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
        mute_cols = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(mutes)").fetchall()
        }
        if mute_cols and "hard" not in mute_cols:
            self.conn.execute("ALTER TABLE mutes ADD COLUMN hard INTEGER DEFAULT 0")
        self.conn.commit()

    # ---------- Настройки (фото, цены, подписки, режимы) ----------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if row and row["value"] is not None and row["value"] != "":
            return row["value"]
        return default

    def set_setting(self, key: str, value: Optional[str]) -> None:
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

    def get_screen_photo(self, slot: str) -> Optional[str]:
        """Возвращает file_id фото для экрана с поддержкой старых ключей."""
        photo = self.get_setting(f"photo_{slot}")
        if photo:
            return photo
        if slot == "connect":
            return self.get_setting("connect_photo_id")
        if slot == "menu":
            return self.get_setting("menu_photo_id")
        return None

    def set_screen_photo(self, slot: str, file_id: Optional[str]) -> None:
        self.set_setting(f"photo_{slot}", file_id)
        if slot == "connect":
            self.set_setting("connect_photo_id", file_id)
        elif slot == "menu":
            self.set_setting("menu_photo_id", file_id)

    def get_plan_price(self, plan_key: str) -> int:
        default_price = SHOP_PLANS[plan_key]["stars"]
        raw = self.get_setting(f"price_{plan_key}")
        if raw and raw.isdigit() and int(raw) > 0:
            return int(raw)
        return default_price

    def set_plan_price(self, plan_key: str, stars: int) -> None:
        self.set_setting(f"price_{plan_key}", str(max(1, stars)))

    # ---------- Пользователи, баланс и рефералы ----------

    def upsert_user(
        self,
        user_id: int,
        username: Optional[str] = None,
        full_name: Optional[str] = None,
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

    def get_user(self, user_id: int) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()

    def find_user_by_query(self, query: str) -> Optional[sqlite3.Row]:
        q = query.strip()
        if q.lstrip("-").isdigit():
            return self.get_user(int(q))
        uname = q.lstrip("@").lower()
        return self.conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = ?", (uname,)
        ).fetchone()

    def get_user_by_connection(self, bc_id: str) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM users WHERE business_connection_id = ? AND is_connected = 1",
            (bc_id,),
        ).fetchone()

    def set_connection(self, user_id: int, bc_id: Optional[str], enabled: bool) -> None:
        self.conn.execute(
            "UPDATE users SET business_connection_id = ?, is_connected = ? WHERE user_id = ?",
            (bc_id if enabled else None, 1 if enabled else 0, user_id),
        )
        self.conn.commit()

    def set_last_menu_msg(self, user_id: int, msg_id: Optional[int]) -> None:
        self.conn.execute(
            "UPDATE users SET last_menu_msg_id = ? WHERE user_id = ?",
            (msg_id, user_id),
        )
        self.conn.commit()

    def set_referrer_if_new(self, user_id: int, referrer_id: int) -> bool:
        """Привязывает реферера, если у пользователя его ещё нет и это не он сам."""
        if user_id == referrer_id:
            return False
        user = self.get_user(user_id)
        ref = self.get_user(referrer_id)
        if not user or not ref or user["referrer_id"] is not None:
            return False
        self.conn.execute(
            "UPDATE users SET referrer_id = ?, ref_verified = 0 WHERE user_id = ?",
            (referrer_id, user_id),
        )
        self.conn.commit()
        return True

    def verify_referral_if_pending(self, user_id: int) -> Optional[int]:
        """
        Засчитывает реферала ТОЛЬКО после того, как он подписался на канал и чат.
        Возвращает referrer_id, если реферал был впервые подтверждён сейчас.
        """
        user = self.get_user(user_id)
        if not user or not user["referrer_id"] or user["ref_verified"] == 1:
            return None
        self.conn.execute(
            "UPDATE users SET ref_verified = 1 WHERE user_id = ?",
            (user_id,),
        )
        self.conn.commit()
        return int(user["referrer_id"])

    def count_verified_referrals(self, referrer_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE referrer_id = ? AND ref_verified = 1",
            (referrer_id,),
        ).fetchone()
        return int(row["c"]) if row else 0

    def add_balance(self, user_id: int, amount: int, as_referral: bool = False) -> None:
        if not self.get_user(user_id):
            self.upsert_user(user_id)
        if as_referral:
            self.conn.execute(
                "UPDATE users SET balance = MAX(0, balance + ?), ref_earned = ref_earned + ? WHERE user_id = ?",
                (amount, max(0, amount), user_id),
            )
        else:
            self.conn.execute(
                "UPDATE users SET balance = MAX(0, balance + ?) WHERE user_id = ?",
                (amount, user_id),
            )
        self.conn.commit()

    def spend_balance(self, user_id: int, amount: int) -> bool:
        user = self.get_user(user_id)
        if not user or user["balance"] < amount:
            return False
        self.conn.execute(
            "UPDATE users SET balance = balance - ?, stars_spent = stars_spent + ? WHERE user_id = ?",
            (amount, amount, user_id),
        )
        self.conn.commit()
        return True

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
        user = self.get_user(user_id)
        if not user:
            self.upsert_user(user_id)
            user = self.get_user(user_id)

        now = int(time.time())
        if days == -1:
            new_until = -1
        elif days == 0:
            new_until = 0
        else:
            current = user["plus_until"]
            if current == -1:
                new_until = -1
            else:
                base = max(current, now)
                new_until = base + days * 86400

        self.conn.execute(
            "UPDATE users SET plus_until = ?, stars_spent = stars_spent + ? WHERE user_id = ?",
            (new_until, stars_paid, user_id),
        )
        self.conn.commit()

    def grant_plus_seconds(self, user_id: int, seconds: int) -> None:
        """Продлевает Plus на указанное число секунд (безлимит не трогаем)."""
        user = self.get_user(user_id)
        if not user:
            self.upsert_user(user_id)
            user = self.get_user(user_id)
        current = user["plus_until"]
        if current == -1:
            return
        base = max(current, int(time.time()))
        self.conn.execute(
            "UPDATE users SET plus_until = ? WHERE user_id = ?",
            (base + seconds, user_id),
        )
        self.conn.commit()

    def try_use_trial(self, user_id: int) -> bool:
        """Пробный час можно взять только один раз на пользователя."""
        user = self.get_user(user_id)
        if not user or user["trial_used"]:
            return False
        self.conn.execute("UPDATE users SET trial_used = 1 WHERE user_id = ?", (user_id,))
        self.conn.commit()
        self.grant_plus_seconds(user_id, 3600)
        self.conn.execute("UPDATE users SET trial_until = plus_until WHERE user_id = ?", (user_id,))
        self.conn.commit()
        return True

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
        notice_msg_id: Optional[int] = None,
        hard: int = 0,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO mutes (owner_id, chat_id, until_ts, notice_msg_id, hard)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(owner_id, chat_id) DO UPDATE SET
                until_ts = excluded.until_ts,
                notice_msg_id = excluded.notice_msg_id,
                hard = excluded.hard
            """,
            (owner_id, chat_id, until_ts, notice_msg_id, 1 if hard else 0),
        )
        self.conn.commit()

    def get_mute(self, owner_id: int, chat_id: int) -> Optional[sqlite3.Row]:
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

    def get_auto_react(self, owner_id: int, chat_id: int) -> Optional[str]:
        row = self.conn.execute(
            "SELECT emoji FROM auto_reacts WHERE owner_id = ? AND chat_id = ?",
            (owner_id, chat_id),
        ).fetchone()
        return str(row["emoji"]) if row else None

    def set_auto_react(self, owner_id: int, chat_id: int, emoji: Optional[str]) -> None:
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

    def get_afk(self, owner_id: int) -> Optional[sqlite3.Row]:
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

    def log_chat_message(
        self, owner_id: int, chat_id: int, message_id: int, is_out: int,
        content_type: str, text_content: str, file_id: Optional[str],
    ) -> None:
        now = int(time.time())
        self.conn.execute(
            """
            INSERT OR REPLACE INTO chat_log (
                owner_id, chat_id, message_id, is_out, content_type, text_content, file_id, ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (owner_id, chat_id, message_id, is_out, content_type, text_content, file_id, now),
        )
        if random.random() < 0.02:  # изредка чистим записи старше 60 дней
            self.conn.execute("DELETE FROM chat_log WHERE ts < ?", (now - 60 * 86400,))
        self.conn.commit()

    def upsert_peer(self, owner_id: int, chat_id: int, username: str, name: str) -> None:
        self.conn.execute(
            """
            INSERT INTO chat_peers (owner_id, chat_id, username, name, last_ts)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(owner_id, chat_id) DO UPDATE SET
                username = CASE WHEN excluded.username != '' THEN excluded.username ELSE chat_peers.username END,
                name = CASE WHEN excluded.name != '' THEN excluded.name ELSE chat_peers.name END,
                last_ts = excluded.last_ts
            """,
            (owner_id, chat_id, username or "", name or "", int(time.time())),
        )
        self.conn.commit()

    def mark_chat_deleted(self, owner_id: int, chat_id: int, message_id: int) -> None:
        self.conn.execute(
            "UPDATE chat_log SET deleted = 1 WHERE owner_id = ? AND chat_id = ? AND message_id = ?",
            (owner_id, chat_id, message_id),
        )
        self.conn.commit()

    def mark_chat_edited(self, owner_id: int, chat_id: int, message_id: int, new_text: str) -> None:
        self.conn.execute(
            "UPDATE chat_log SET text_content = ?, edited = 1 WHERE owner_id = ? AND chat_id = ? AND message_id = ?",
            (new_text, owner_id, chat_id, message_id),
        )
        self.conn.commit()

    def last_peer_message_id(self, owner_id: int, chat_id: int) -> Optional[int]:
        row = self.conn.execute(
            "SELECT message_id FROM chat_log WHERE owner_id = ? AND chat_id = ? AND is_out = 0 AND deleted = 0 "
            "ORDER BY ts DESC, message_id DESC LIMIT 1",
            (owner_id, chat_id),
        ).fetchone()
        return int(row["message_id"]) if row else None

    # ---------- Кэш сообщений и Удалёнки ----------
    def cache_message(
        self,
        bc_id: str,
        chat_id: int,
        message_id: int,
        owner_id: int,
        sender_id: int,
        sender_username: str,
        sender_name: str,
        content_type: str,
        text_content: str,
        file_id: Optional[str],
    ) -> None:
        now = int(time.time())
        self.conn.execute(
            """
            INSERT OR REPLACE INTO cached_messages (
                business_connection_id, chat_id, message_id, owner_id,
                sender_id, sender_username, sender_name,
                content_type, text_content, file_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bc_id,
                chat_id,
                message_id,
                owner_id,
                sender_id,
                sender_username,
                sender_name,
                content_type,
                text_content,
                file_id,
                now,
            ),
        )
        # Авто-очистка старого кэша (старше 14 дней), чтобы БД не разрасталась
        cutoff = now - 14 * 86400
        self.conn.execute("DELETE FROM cached_messages WHERE created_at < ?", (cutoff,))
        self.conn.commit()

    def get_cached_message(
        self, bc_id: str, chat_id: int, message_id: int
    ) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT * FROM cached_messages
            WHERE business_connection_id = ? AND chat_id = ? AND message_id = ?
            """,
            (bc_id, chat_id, message_id),
        ).fetchone()

    def update_cached_message_text(
        self, bc_id: str, chat_id: int, message_id: int, new_text: str
    ) -> None:
        self.conn.execute(
            """
            UPDATE cached_messages
            SET text_content = ?
            WHERE business_connection_id = ? AND chat_id = ? AND message_id = ?
            """,
            (new_text, bc_id, chat_id, message_id),
        )
        self.conn.commit()

    def pop_cached_message(
        self, bc_id: str, chat_id: int, message_id: int
    ) -> Optional[sqlite3.Row]:
        row = self.conn.execute(
            """
            SELECT * FROM cached_messages
            WHERE business_connection_id = ? AND chat_id = ? AND message_id = ?
            """,
            (bc_id, chat_id, message_id),
        ).fetchone()
        if row:
            self.conn.execute(
                """
                DELETE FROM cached_messages
                WHERE business_connection_id = ? AND chat_id = ? AND message_id = ?
                """,
                (bc_id, chat_id, message_id),
            )
            self.conn.commit()
        return row

    def save_deleted_message(
        self,
        owner_id: int,
        chat_id: int,
        peer_username: str,
        peer_name: str,
        content_type: str,
        text_content: str,
        file_id: Optional[str],
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO deleted_messages (
                owner_id, chat_id, peer_username, peer_name,
                content_type, text_content, file_id, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                owner_id,
                chat_id,
                peer_username,
                peer_name,
                content_type,
                text_content,
                file_id,
                int(time.time()),
            ),
        )
        self.conn.commit()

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


db = Database(DB_PATH)


def list_database_backups() -> list[str]:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    paths = [
        os.path.join(BACKUP_DIR, name)
        for name in os.listdir(BACKUP_DIR)
        if name.startswith("daruv_") and name.endswith(".db")
        and os.path.isfile(os.path.join(BACKUP_DIR, name))
    ]
    return sorted(paths, key=os.path.getmtime, reverse=True)


def create_database_backup() -> str:
    """Создаёт согласованный снимок работающей SQLite-базы и чистит старые копии."""
    with _BACKUP_LOCK:
        if not os.path.isfile(DB_PATH):
            raise FileNotFoundError(f"База не найдена: {DB_PATH}")
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        destination_path = os.path.join(BACKUP_DIR, f"daruv_{stamp}.db")
        source = sqlite3.connect(DB_PATH, timeout=30)
        destination = None
        try:
            destination = sqlite3.connect(destination_path, timeout=30)
            source.backup(destination, pages=256, sleep=0.1)
            result = destination.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise sqlite3.DatabaseError("Проверка резервной копии не пройдена")
        except Exception:
            with suppress(OSError):
                os.remove(destination_path)
            raise
        finally:
            if destination is not None:
                with suppress(Exception):
                    destination.close()
            source.close()

        for stale_path in list_database_backups()[BACKUP_RETENTION:]:
            with suppress(OSError):
                os.remove(stale_path)
        return destination_path


def format_backup_name(path: str) -> str:
    try:
        dt = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d.%m.%Y %H:%M")
        size = os.path.getsize(path)
        if size >= 1024 * 1024:
            size_text = f"{size / (1024 * 1024):.1f} МБ"
        else:
            size_text = f"{max(1, size // 1024)} КБ"
        return f"{dt} · {size_text}"
    except OSError:
        return os.path.basename(path)


async def auto_backup_loop(bot: Bot) -> None:
    """Делает резервную копию каждые 24 часа и отправляет админу без звукового уведомления."""
    while True:
        try:
            previous = list_database_backups()
            if previous:
                elapsed = max(0, time.time() - os.path.getmtime(previous[0]))
                wait_seconds = max(0, BACKUP_INTERVAL_SECONDS - int(elapsed))
                if wait_seconds:
                    await asyncio.sleep(wait_seconds)
            path = await asyncio.to_thread(create_database_backup)
            await bot.send_document(
                chat_id=ADMIN_ID,
                document=FSInputFile(path),
                caption=f"◈ Автоматическая копия Daruv · {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                disable_notification=True,
            )
            logger.info("Автоматический бэкап создан и тихо отправлен админу: %s", path)
            await asyncio.sleep(BACKUP_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Ошибка автоматического бэкапа: %s", exc)
            await asyncio.sleep(15 * 60)



# ============================================================================
# ХЕЛПЕРЫ ДЛЯ НОВЕЙШЕГО BOT API, ПОДПИСОК, TIKTOK-РЕЖИМА И РЕФЕРАЛОВ
# ============================================================================

def styled_btn(
    text: str,
    *,
    style: Optional[str] = None,
    icon_custom_emoji_id: Optional[str] = None,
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


def ny_on() -> bool:
    """Новогодний стиль: ручной переключатель в админке Mini App, иначе авто с 1 декабря по 20 января."""
    forced = db.get_setting("theme_ny")
    if forced in ("0", "1"):
        return forced == "1"
    now = _pk_local_now()
    return now.month == 12 or (now.month == 1 and now.day <= 20)


def ny_icon(plain: str, festive: str) -> str:
    return festive if ny_on() else plain


def ny_left_line() -> str:
    if not ny_on():
        return ""
    now = _pk_local_now()
    if now.month == 1:
        return "🥂 С Новым годом!"
    days = -(-int((datetime(now.year + 1, 1, 1) - now).total_seconds()) // 86400)  # округление вверх, как в приложении
    return f"❄️ До Нового года: <b>{days} дн.</b>"


def miniapp_card() -> str:
    """Одна строка про приложение в главном меню."""
    if not MINIAPP_URL:
        return ""
    return "\n\n<i>Команды, удалёнки и профиль — в <b>Daruv App</b> ↓</i>"


def trial_card(user_id: int) -> str:
    """Плашка пробного часа: видна на стартовом экране, пока он идёт."""
    user = db.get_user(user_id)
    if not user or not user["trial_until"] or user["plus_until"] != user["trial_until"]:
        return ""
    if user["trial_until"] <= time.time():
        return ""
    end = datetime.utcfromtimestamp(user["trial_until"] + PACK_TZ_DEFAULT * 3600)
    return f"\n\n<blockquote>🎁 <b>Plus на 1 час — твой</b>\nВсё открыто до <b>{end:%H:%M}</b> МСК</blockquote>"


def miniapp_row() -> list[list[InlineKeyboardButton]]:
    if not MINIAPP_URL:
        return []
    return [[styled_btn(ny_icon("✦ ", "❄️ ") + "Открыть Daruv App", style="danger", web_app=WebAppInfo(url=MINIAPP_URL))]]


def format_plus_status(user: sqlite3.Row) -> str:
    """Форматирует статус Plus пользователя в минималистичном стиле."""
    if user["user_id"] == ADMIN_ID:
        return "✦ Безлимит (Admin)"
    plus_until = user["plus_until"]
    if plus_until == -1:
        return "✦ Безлимит"
    now = int(time.time())
    if plus_until > now:
        dt = datetime.fromtimestamp(plus_until).strftime("%d.%m.%Y %H:%M")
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


def extract_message_payload(message: Message) -> tuple[str, str, Optional[str]]:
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
    return SELF_DELETED_IDS.pop((bc_id, msg_id), None) is not None


async def safe_delete_message(bot: Bot, chat_id: int, msg_id: Optional[int]) -> None:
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


def get_tiktok_delay() -> int:
    raw = db.get_setting("tiktok_delay", "3") or "3"
    return int(raw) if raw.isdigit() else 3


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


async def check_user_subscriptions(bot: Bot, user_id: int) -> tuple[bool, list[dict[str, str]]]:
    """
    Проверяет подписку пользователя на официальный канал И официальный чат Daruv.
    Возвращает (прошёл_ли_проверку, список_неподписанных_ресурсов).
    """
    if user_id == ADMIN_ID:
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
                logger.warning("Ошибка проверки подписки в %s: %s", raw_target, e)
                await _notify_admin_sub_error(bot, res, str(e))
                # Всё равно показываем ресурс, если есть ссылка, чтобы канал не пропадал молча
                if res.get("url"):
                    missing.append(res)
        except Exception as e:
            logger.warning("Не удалось проверить подписку в %s: %s", raw_target, e)
            await _notify_admin_sub_error(bot, res, str(e))
            if res.get("url"):
                missing.append(res)

    return len(missing) == 0, missing


async def process_verified_referral(bot: Bot, user_id: int) -> None:
    """Подтверждает реферала после подписки на оба ресурса и уведомляет пригласителя."""
    referrer_id = db.verify_referral_if_pending(user_id)
    if not referrer_id:
        return
    u = db.get_user(user_id)
    tag = f"@{u['username']}" if (u and u["username"]) else (u["full_name"] if u else "Пользователь")
    with suppress(TelegramBadRequest, TelegramForbiddenError):
        await bot.send_message(
            chat_id=referrer_id,
            text=(
                f"✦ <b>Новый реферал засчитан!</b>\n"
                f"───────────────\n"
                f"○ Пользователь <b>{html.escape(tag)}</b> подписался на канал и чат.\n"
                f"◇ Ты будешь получать <b>{REFERRAL_PERCENT}%</b> от всех его оплат на баланс!"
            ),
        )


async def reward_referrer_on_payment(bot: Bot, payer_id: int, stars_amount: int) -> None:
    """
    Начисляет пригласителю 30% от суммы оплаты/пополнения реферала на баланс,
    только если реферал ранее подтвердил подписку на оба ресурса.
    """
    payer = db.get_user(payer_id)
    if not payer or not payer["referrer_id"] or payer["ref_verified"] != 1:
        return

    bonus = (stars_amount * REFERRAL_PERCENT) // 100
    if bonus <= 0:
        return

    referrer_id = int(payer["referrer_id"])
    db.add_balance(referrer_id, bonus, as_referral=True)
    ref_user = db.get_user(referrer_id)
    tag = f"@{payer['username']}" if payer["username"] else (payer["full_name"] or "Реферал")

    with suppress(TelegramBadRequest, TelegramForbiddenError):
        await bot.send_message(
            chat_id=referrer_id,
            text=(
                f"✦ <b>Реферальное начисление (+{bonus} ★)</b>\n"
                f"───────────────\n"
                f"○ Реферал: <b>{html.escape(tag)}</b>\n"
                f"○ Твои {REFERRAL_PERCENT}%: <b>+{bonus} ★</b>\n"
                f"⋆ Новый баланс: <b>{ref_user['balance'] if ref_user else bonus} ★</b>"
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
    with suppress(TelegramBadRequest, TelegramForbiddenError):
        await bot.send_message(chat_id=ADMIN_ID, text=text, reply_markup=kb)


def is_maintenance_blocked(user_id: int) -> bool:
    return user_id != ADMIN_ID and db.get_bool_setting("maintenance_mode", False)


async def render_screen(
    bot: Bot,
    user_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    photo_id: Optional[str] = None,
    callback: Optional[CallbackQuery] = None,
    effect_id: Optional[str] = None,
) -> None:
    """
    Универсальный рендер экранов бота (с фиксом пропадания чата при первом входе!):
    1. Сначала редактирует на месте (если формат фото/текст совпадает).
    2. Если формат меняется или отправляется новое сообщение — СНАЧАЛА успешно
       отправляет новое сообщение, и ТОЛЬКО ПОСЛЕ ЭТОГО удаляет старое.
       Благодаря этому чат пользователя никогда не остаётся пустым.
    """
    # У Telegram лимит подписи к фото — 1024 символа
    effective_photo = photo_id if (photo_id and len(text) <= 1000) else None
    old_msg_id_to_delete: Optional[int] = None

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
                return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    return

        # Текст -> Текст
        if not has_photo_now and not effective_photo:
            try:
                await msg.edit_text(
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                db.set_last_menu_msg(user_id, msg.message_id)
                return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    return

        # Формат изменился — удалим старое ТОЛЬКО ПОСЛЕ отправки нового!
        old_msg_id_to_delete = msg.message_id
    else:
        user = db.get_user(user_id)
        if user and user["last_menu_msg_id"]:
            old_msg_id_to_delete = user["last_menu_msg_id"]

    extra_kwargs: dict[str, Any] = {}
    if effect_id:
        extra_kwargs["message_effect_id"] = effect_id

    sent: Optional[Message] = None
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

def build_sub_gate_screen(missing: list[dict[str, str]]) -> tuple[str, InlineKeyboardMarkup, Optional[str]]:
    all_res = get_required_resources()
    missing_kinds = {r["kind"] for r in missing}

    status_lines: list[str] = []
    for res in all_res:
        mark = "○" if res["kind"] in missing_kinds else "✓"
        state_word = "нужно подписаться" if res["kind"] in missing_kinds else "подписка есть"
        status_lines.append(f"{mark} <b>{res['title']}</b> — <i>{state_word}</i>")

    if not status_lines:
        status_lines = ["○ Официальный канал Daruv", "○ Официальный чат Daruv"]

    text = (
        f"◈ <b>Доступ к @{BOT_USERNAME}</b>\n"
        f"───────────────\n\n"
        f"Чтобы пользоваться ботом, подпишись на наши официальные ресурсы Daruv:\n"
        + "\n".join(status_lines)
        + "\n\n<i>После подписки нажми «Проверить подписку» ниже.</i>"
    )
    rows: list[list[InlineKeyboardButton]] = []
    for res in missing:
        if res.get("url"):
            btn_prefix = "◇ Подписаться · " if res["kind"] == "channel" else "◇ Вступить · "
            rows.append(
                [styled_btn(f"{btn_prefix}{res['title']}", style="primary", url=res["url"])]
            )
    rows.append(
        [styled_btn("✓ Я подписался · Проверить", style="success", callback_data="sub:check")]
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows), db.get_screen_photo("sub")


def build_onboarding_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup, Optional[str]]:
    tag = f"@{BOT_USERNAME}"
    text = (
        f"◈ <b>Подключи {tag}</b>\n"
        f"───────────────\n\n"
        f"<b>Инструкция</b>\n"
        f"○ <b>1.</b> Скопируй тег бота: <code>{tag}</code>\n"
        f"○ <b>2.</b> Нажми на кнопку <b>«Настройки»</b> ниже\n"
        f"○ <b>3.</b> Открой <i>Автоматизация чатов</i> (или <i>Telegram Business → Чат-боты</i>)\n"
        f"○ <b>4.</b> Вставь <code>{tag}</code> и выдай доступ к сообщениям\n\n"
        f"<i>После подключения главное меню откроется автоматически.</i>"
    ) + trial_card(user_id)
    rows: list[list[InlineKeyboardButton]] = [
        [
            styled_btn(
                f"◇ Скопировать {tag}",
                style="primary",
                copy_text=CopyTextButton(text=tag),
            )
        ],
        [
            styled_btn(
                "▷ Настройки · Автоматизация чатов",
                style="success",
                url=SETTINGS_URL,
            )
        ],
        [
            styled_btn(
                "↻ Я подключил · Проверить",
                callback_data="check_connection",
            )
        ],
    ]
    if user_id == ADMIN_ID:
        rows.append(
            [styled_btn("◈ Перейти в меню (Admin)", style="danger", callback_data="menu")]
        )

    photo_id = db.get_screen_photo("connect")
    return text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id


def build_main_menu(user_id: int) -> tuple[str, InlineKeyboardMarkup, Optional[str]]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    preset = get_tiktok_preset()
    plus_str = format_plus_status(user) if user else "○ Не активен"
    conn_str = "✓ Подключён" if (demo or (user and user["is_connected"])) else "○ Не подключён"
    del_count = preset["deleted"] if demo else db.count_deleted_for_owner(user_id)
    balance = preset["balance"] if demo else (user["balance"] if user else 0)

    text = (
        f"{ny_icon('◈', '🎄')} <b>DARUV · Главное меню</b>\n"
        f"───────────────\n"
        + (ny_left_line() + "\n" if ny_on() else "")
        + f"○ Статус: <b>{conn_str}</b>\n"
        f"◇ Plus: <b>{plus_str}</b>\n"
        f"⋆ Баланс: <b>{balance} ★</b>\n"
        f"△ Удалёнки: <b>{del_count}</b>"
    ) + trial_card(user_id) + (miniapp_card() or "\n\n<i>Выбери нужный раздел ниже.</i>")

    rows: list[list[InlineKeyboardButton]] = [
        [styled_btn(ny_icon("✦ ", "🎁 ") + "Daruv Shop", style="danger", callback_data="shop")],
        [
            styled_btn(ny_icon("◇ ", "🎄 ") + "Команды", callback_data="cmds"),
            styled_btn("○ Профиль", callback_data="profile"),
        ],
        [styled_btn(f"△ Удалёнки ({del_count})" if del_count else "△ Удалёнки", callback_data="deleted:0")],
    ]

    hide_admin = is_tiktok_mode() and db.get_bool_setting("tiktok_hide_admin", False)
    if user_id == ADMIN_ID and not hide_admin:
        rows.append([styled_btn("◈ Админ меню", callback_data="admin")])
    rows.extend(miniapp_row())  # всегда в самом низу

    photo_id = db.get_screen_photo("menu")
    return text, InlineKeyboardMarkup(inline_keyboard=rows), photo_id


def build_profile_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup, Optional[str]]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    preset = get_tiktok_preset()

    plus_str = format_plus_status(user) if user else "○ Не активен"
    balance = preset["balance"] if demo else (user["balance"] if user else 0)
    stars_spent = preset["spent"] if demo else (user["stars_spent"] if user else 0)
    ref_count = preset["refs"] if demo else db.count_verified_referrals(user_id)
    ref_earned = preset["ref_earned"] if demo else (user["ref_earned"] if user else 0)
    shown_id = mask_id_for_tiktok(user_id)
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{user_id}"

    text = (
        f"○ <b>Профиль · DARUV</b>\n"
        f"───────────────\n"
        f"○ ID: <code>{shown_id}</code>\n"
        f"◇ Plus: <b>{plus_str}</b>\n"
        f"⋆ Баланс: <b>{balance} ★</b>\n"
        f"⋆ Потрачено звёзд: <b>{stars_spent} ★</b>\n\n"
        f"<blockquote>"
        f"✦ <b>Реферальная программа · {REFERRAL_PERCENT}%</b>\n"
        f"Приглашай друзей по ссылке и получай <b>{REFERRAL_PERCENT}%</b> "
        f"от их оплат прямо на свой баланс ★\n"
        f"<i>Реферал засчитывается после подписки на официальный канал и чат Daruv.</i>\n\n"
        f"○ Рефералов: <b>{ref_count}</b>  ·  Заработано: <b>{ref_earned} ★</b>"
        f"</blockquote>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("✦ Пополнить", style="danger", callback_data="topup"),
                styled_btn("◇ Реф. ссылка", copy_text=CopyTextButton(text=ref_link)),
            ],
            [
                styled_btn("◁ Меню", callback_data="menu"),
                styled_btn("○ Поддержка", callback_data="support:start"),
            ],
        ]
    )
    return text, kb, db.get_screen_photo("profile")


def build_commands_hub() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{ny_icon('◇', '🎄')} <b>Команды @{BOT_USERNAME}</b>\n"
        f"───────────────\n"
        f"Пиши команды прямо в подключённом чате.\n"
        f"Сообщение с командой удаляется само."
    )
    rows = [[
        styled_btn("○ Обычные", style="success", callback_data="cmds:base"),
        styled_btn("✦ Plus команды", style="primary", callback_data="cmds:plus"),
    ]]
    rows.append([styled_btn("◁ Главное меню", callback_data="menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def build_commands_base() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "○ <b>Обычные команды</b>\n"
        "───────────────\n"
        f"<b>⬇️ Скачать видео и фото</b> (без Plus — {DL_FREE_PER_DAY} в день)\n"
        "<blockquote><code>.tt ссылка</code> — TikTok\n"
        "<code>.ig ссылка</code> — Instagram\n"
        "<code>.yt ссылка</code> — YouTube\n"
        "<code>.pin ссылка</code> — Pinterest\n"
        "<code>.dl ссылка</code> — любой из них</blockquote>\n"
        "<b>🎄 Новый год</b>\n"
        "<blockquote><code>.snow</code> — снегопад · <code>.tree</code> — ёлка с гирляндой\n"
        "<code>.gift</code> — случайный подарок · <code>.ny</code> — сколько до Нового года</blockquote>\n"
        "<b>🔥 Жёсткие анимации</b>\n"        "<blockquote><code>.ufo</code> — НЛО крадёт корову · <code>.shark</code> — акула\n"
        "<code>.tornado</code> — торнадо · <code>.disco</code> — дискотека</blockquote>\n"
        "<b>💗 Для двоих</b>\n"
        "<blockquote expandable><code>.confess [имя]</code> — признание\n"
        "<code>.why [имя]</code> — почему ты мне нравишься\n"
        "<code>.compliment</code> — комплимент\n"
        "<code>.hug</code> · <code>.kiss</code> · <code>.miss</code>\n"
        "<code>.morning</code> · <code>.sleep</code> · <code>.sorry</code>\n"
        "<code>.meet [место]</code> — свидание\n"
        "<code>.love [имя]</code> — сердце\n"
        "<code>.match имя | имя</code> — совместимость</blockquote>\n"
        "<b>😂 Приколы и игры</b>\n"
        "<blockquote expandable><code>.who [вопрос]</code> — кто из нас\n"
        "<code>.iq [имя]</code> · <code>.lie</code> · <code>.cat</code>\n"
        "<code>.dice</code> · <code>.coin</code> · <code>.count 5</code>\n"
        "<code>.8ball вопрос</code> · <code>.tod</code> · <code>.wish</code>\n"
        "<code>.roll 2d6</code> · <code>.rand 1 100</code>\n"
        "<code>.pick а | б</code> · <code>.rate что</code></blockquote>\n"
        "<b>🛠 Чат и полезное</b>\n"
        "<blockquote expandable><code>.mute 10m</code> · <code>.unmute</code>\n"
        "<code>.spam 10 текст</code> · <code>.stop</code> · <code>.ping</code>\n"
        "<code>.type текст</code> · <code>.boom 5 текст</code>\n"
        "<code>.time город</code> · <code>.year</code> · <code>.age дд.мм.гггг</code>\n"
        "<code>.pct 15 2000</code> · <code>.split 3500 4</code>\n"
        "<code>.pass</code> · <code>.rom 2026</code> · <code>.bin</code> · <code>.morse</code>\n"
        "<code>.kao shrug</code> · <code>.clap</code> · <code>.mock</code> · <code>.spoiler</code></blockquote>"
    )
    rows = [[styled_btn("✦ Plus команды", style="primary", callback_data="cmds:plus")]]
    rows.append([styled_btn("◁ Назад", callback_data="cmds")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def build_commands_plus(has_plus: bool) -> tuple[str, InlineKeyboardMarkup]:
    status_line = "✓ <b>Plus активен</b>" if has_plus else "✕ <b>Нужна подписка Plus</b>"
    text = (
        "✦ <b>Plus команды</b>\n"
        "───────────────\n"
        f"{status_line} · загрузки без лимита\n\n"
        "<b>💍 Хиты</b>\n"
        "<blockquote><code>.ask [вопрос]</code> — «Будешь со мной?» с кнопками, «Нет» убегает\n"
        "<code>.letter текст</code> — письмо в конверте\n"
        "<code>.bouquet</code> — букет растёт на глазах\n"
        "<code>.meter</code> — лавметр ломается</blockquote>\n"
        "<b>📸 Фото и геопозиция</b>\n"
        "<blockquote><code>.photo</code> — отправить ссылку на селфи-пранк (получатель сам разрешает камеру)\n"
        "<code>.geo</code> — запросить геопозицию с согласия собеседника</blockquote>\n"
        "<b>🎅 Новогодний Plus</b>\n"
        "<blockquote><code>.present текст</code> — подарок с кнопкой «Открыть»\n"
        "<code>.xmas имя</code> — большое поздравление: ёлка и салют\n"
        "<code>.santa текст</code> — Дед Мороз передаёт письмо\n"
        "<code>.blizzard</code> — метель · <code>.nyspam 10</code> — до 20 поздравлений</blockquote>\n"
        "<b>🎆 Анимации</b>\n"
        "<blockquote expandable><code>.fireworks</code> · <code>.hearts</code> · <code>.wave 🌊</code> · <code>.explode</code>\n"
        "<code>.slot</code> · <code>.rocket</code> · <code>.rain ❄️</code>\n"
        "<code>.glitch текст</code> · <code>.hack</code> · <code>.anim heart</code>\n"
        "<code>.dox</code> · <code>.snos</code> (шуточные) · <code>.haha</code> · <code>.troll</code></blockquote>\n"
        "<b>💬 Спам-серии</b> (до 20, стоп — <code>.stop</code>)\n"
        "<blockquote expandable><code>.lovespam 10</code> · <code>.wake имя 10</code>\n"
        "<code>.espam 🔥 10</code> · <code>.ladder ПРИВЕТ</code></blockquote>\n"
        "<b>🔒 Чат и приватность</b>\n"
        "<blockquote expandable>△ Удалёнки — все удалённые сообщения\n"
        "<code>.antimute</code> · <code>.editlog</code> · <code>.save</code> · <code>.watch</code>\n"
        "<code>.secret 10</code> · <code>.afk причина</code> · <code>.react 🔥</code>\n"
        "<code>.clear 10</code> · <code>.nick</code> · <code>.export</code> · <code>.stats</code>\n"
        "<code>.fake typing</code></blockquote>\n"
        "<b>⚙️ Автоответы и инструменты</b>\n"
        "<blockquote expandable><code>.later 10m текст</code> · <code>.remind 30m текст</code>\n"
        "<code>.auto слово | ответ</code> · <code>.greet текст</code>\n"
        "<code>.night 23-8 текст</code> · <code>.tpl</code> · <code>.bday 25.12</code>\n"
        "<code>.tr en</code> · <code>.tts текст</code> · <code>.stt</code>\n"
        "<code>.calc 2+2</code> · <code>.qr текст</code> · <code>.timer 10m</code>\n"
        "<code>.font</code> · <code>.quote</code></blockquote>"
    )
    rows: list[list[InlineKeyboardButton]] = []
    if not has_plus:
        rows.append([styled_btn("✦ Купить Plus", style="success", callback_data="shop")])
    rows.append([styled_btn("○ Обычные", callback_data="cmds:base")])
    rows.append([styled_btn("◁ Назад", callback_data="cmds")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def shop_value_lines(p_unlim: int, p_30: int, p_7: int) -> str:
    """Подсказки о выгоде, посчитанные из текущих цен."""
    lines = []
    save = round((1 - (p_30 / 30) / (p_7 / 7)) * 100)
    if save > 0:
        lines.append(f"◇ 30 дней выгоднее 7 дней на <b>{save}%</b> за день")
    months = p_unlim / p_30
    if months > 1:
        lines.append(f"✦ Безлимит стоит как <b>{months:.1f}</b> мес. подписки")
    return ("\n".join(lines) + "\n\n") if lines else ""


def build_shop_screen(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    user = db.get_user(user_id)
    demo = user_id == ADMIN_ID and is_tiktok_demo_stats()
    preset = get_tiktok_preset()
    plus_str = format_plus_status(user) if user else "○ Не активен"
    balance = preset["balance"] if demo else (user["balance"] if user else 0)

    p_unlim = db.get_plan_price("unlimited")
    p_30 = db.get_plan_price("30d")
    p_7 = db.get_plan_price("7d")

    text = (
        f"{ny_icon('✦', '🎁')} <b>DARUV SHOP · PLUS</b>\n"
        f"───────────────\n"
        f"◇ Статус: <b>{plus_str}</b>\n"
        f"⋆ Твой баланс: <b>{balance} ★</b>\n\n"
        f"<blockquote>"
        f"✦ <b>БЕЗЛИМИТ НАВСЕГДА · {p_unlim} ★</b>\n"
        f"Один платёж — полный доступ без ограничений по времени.\n"
        f"✓ <code>.antimute</code> · обход чужих мутов\n"
        f"✓ <b>Удалёнки</b> · чтение удалённых сообщений\n"
        f"✓ <code>.clear</code> · мгновенная уборка чата\n"
        f"✓ <code>.ask</code> · кнопки «Да / Нет» и анимации\n"
        f"✓ Скачивание без дневного лимита\n"
        f"✓ Без подписи @daruv_bot под командами"
        f"</blockquote>\n\n"
        + shop_value_lines(p_unlim, p_30, p_7)
        + f"<i>Выбери тариф — оплата через Telegram Stars ★ или с баланса:</i>"
    )

    rows: list[list[InlineKeyboardButton]] = [
        [
            styled_btn(
                f"✦ БЕЗЛИМИТ · {p_unlim} ★ ✦",
                style="success",
                callback_data="plan:unlimited",
            )
        ],
        [
            styled_btn(f"◇ 30 дней · {p_30} ★", style="primary", callback_data="plan:30d"),
            styled_btn(f"○ 7 дней · {p_7} ★", callback_data="plan:7d"),
        ],
    ]
    rows.append([styled_btn("◁ Назад", callback_data="menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def build_plan_checkout_screen(user_id: int, plan_key: str) -> tuple[str, InlineKeyboardMarkup]:
    plan = SHOP_PLANS[plan_key]
    price = db.get_plan_price(plan_key)
    user = db.get_user(user_id)
    balance = user["balance"] if user else 0
    is_unlim = plan_key == "unlimited"

    if is_unlim:
        header = (
            f"✦ <b>DARUV PLUS · БЕЗЛИМИТ</b>\n"
            f"───────────────\n"
            f"<blockquote>"
            f"◈ <b>Вечный доступ ко всем функциям</b>\n"
            f"○ Срок действия: <b>Навсегда</b>\n"
            f"○ Стоимость: <b>{price} ★</b>\n"
            f"○ Доступно: <code>.antimute</code>, <b>Удалёнки</b>, <code>.clear</code>"
            f"</blockquote>"
        )
    else:
        header = (
            f"◇ <b>Оформление · {plan['title']}</b>\n"
            f"───────────────\n"
            f"○ Стоимость: <b>{price} ★</b>\n"
            f"○ Функции: <code>.antimute</code>, <b>Удалёнки</b>, <code>.clear</code>"
        )

    text = (
        f"{header}\n\n"
        f"⋆ Твой баланс: <b>{balance} ★</b>\n"
        f"<i>Выбери удобный способ оплаты:</i>"
    )

    bal_style = "success" if balance >= price else None
    rows: list[list[InlineKeyboardButton]] = [
        [
            styled_btn(
                f"✦ Оплатить звёздами · {price} ★",
                style="primary",
                callback_data=f"pay:stars:{plan_key}",
            )
        ],
        [
            styled_btn(
                f"✓ Оплатить с баланса ({balance} ★)",
                style=bal_style,
                callback_data=f"pay:bal:{plan_key}",
            )
        ],
        [styled_btn("◁ Назад в Shop", callback_data="shop")],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


# ============================================================================
# РОУТЕРЫ
# ============================================================================

router = Router()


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
    for key, task in list(ACTIVE_SPAM_TASKS.items()):
        if not task.done():
            task.cancel()
            cancelled += 1
        ACTIVE_SPAM_TASKS.pop(key, None)
    await message.answer(
        f"✓ <b>Экстренный сброс выполнен.</b>\n"
        f"○ Состояния FSM очищены\n"
        f"○ Остановлено спам-задач: <b>{cancelled}</b>"
    )


@router.message(Command("stopall"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_stopall(message: Message) -> None:
    cancelled = 0
    for key, task in list(ACTIVE_SPAM_TASKS.items()):
        if not task.done():
            task.cancel()
            cancelled += 1
        ACTIVE_SPAM_TASKS.pop(key, None)
    await message.answer(f"✓ <b>Остановлено всех спам-задач:</b> {cancelled}")


@router.message(Command("maintenance"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_maintenance(message: Message) -> None:
    enabled = db.toggle_bool_setting("maintenance_mode")
    state_str = "✓ ВКЛЮЧЁН (пользователи видят заглушку)" if enabled else "○ ВЫКЛЮЧЕН (бот открыт)"
    await message.answer(f"△ <b>Режим тех. работ:</b> {state_str}")


@router.message(Command("unmuteall"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_unmuteall(message: Message) -> None:
    count = db.clear_all_mutes()
    await message.answer(f"✓ <b>Снято всех активных мутов:</b> {count}")


@router.message(Command("giveplus"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_giveplus(message: Message, command: CommandObject, bot: Bot) -> None:
    args = (command.args or "").split()
    if len(args) != 2 or not args[0].isdigit() or not args[1].lstrip("-").isdigit():
        await message.answer("○ Формат: <code>/giveplus USER_ID ДНИ</code> (-1 = безлимит, 0 = снять)")
        return
    uid, days = int(args[0]), int(args[1])
    db.grant_plus(uid, days=days)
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
    if len(args) != 2 or not args[0].isdigit() or not args[1].lstrip("-").isdigit():
        await message.answer("○ Формат: <code>/addbal USER_ID СУММА</code> (можно отрицательную)")
        return
    uid, amount = int(args[0]), int(args[1])
    db.add_balance(uid, amount)
    u = db.get_user(uid)
    await message.answer(
        f"✓ Баланс <code>{uid}</code> изменён на <b>{amount:+} ★</b>. Текущий: <b>{u['balance']} ★</b>"
    )


@router.message(Command("backup"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_backup(message: Message) -> None:
    try:
        path = await asyncio.to_thread(create_database_backup)
        await message.answer_document(
            document=FSInputFile(path),
            caption=f"◈ Резервная копия Daruv · {datetime.now().strftime('%d.%m.%Y %H:%M')}",
            disable_notification=True,
        )
    except Exception as exc:
        logger.exception("Ручной бэкап не создан: %s", exc)
        await message.answer("✕ Не удалось создать резервную копию. Подробности записаны в журнал.")


@router.message(Command("help_admin"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def cmd_emergency_help(message: Message) -> None:
    await message.answer(
        "△ <b>Экстренные команды администратора</b>\n"
        "───────────────\n"
        "<code>/admin</code> — открыть админ-панель\n"
        "<code>/tt</code> — быстро открыть TikTok-студию\n"
        "<code>/reset</code> — сбросить FSM и остановить спам\n"
        "<code>/stopall</code> — остановить все задачи .spam\n"
        "<code>/maintenance</code> — вкл/выкл тех. работы\n"
        "<code>/unmuteall</code> — снять все муты в базе\n"
        "<code>/giveplus ID ДНИ</code> — выдать/снять Plus (-1 / 0 / N)\n"
        "<code>/addbal ID СУММА</code> — изменить баланс пользователя\n"
        "<code>/backup</code> — скачать файл базы данных"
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
    db.set_connection(user.id, event.id, event.is_enabled)

    if event.is_enabled:
        logger.info("Подключён аккаунт %s (@%s)", user.id, user.username)
        text, kb, photo_id = build_main_menu(user.id)
        await render_screen(
            bot=bot,
            user_id=user.id,
            text=f"✓ <b>Бот успешно подключён!</b>\n\n{text}",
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


# ----------------------------------------------------------------------------
# 2. КОМАНДА /start, ПРОВЕРКА ПОДПИСКИ, РЕФЕРАЛЫ И ГЛАВНОЕ МЕНЮ
# ----------------------------------------------------------------------------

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

    user_row = db.upsert_user(u.id, u.username, u.full_name)

    # Обработка реферального параметра (/start ref_123456)
    arg = (command.args or "").strip()
    if arg.startswith("ref_"):
        ref_str = arg[4:]
        if ref_str.isdigit():
            db.set_referrer_if_new(u.id, int(ref_str))
    elif arg.isdigit():
        db.set_referrer_if_new(u.id, int(arg))

    # Проверяем обязательную подписку на официальный канал и чат Daruv
    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id)
        return

    # Пользователь подписан на оба ресурса -> засчитываем реферала!
    await process_verified_referral(bot, u.id)
    await maybe_activate_trial(bot, u.id)

    # Кнопка «Продлить / Оплатить» в Mini App открывает магазин
    if arg == "shop":
        shop_text, shop_kb = build_shop_screen(u.id)
        await render_screen(
            bot=bot, user_id=u.id, text=shop_text, reply_markup=shop_kb,
            photo_id=db.get_screen_photo("shop"),
        )
        return

    if user_row["is_connected"] or u.id == ADMIN_ID:
        text, kb, photo_id = build_main_menu(u.id)
    else:
        text, kb, photo_id = build_onboarding_screen(u.id)

    await render_screen(
        bot=bot,
        user_id=u.id,
        text=text,
        reply_markup=kb,
        photo_id=photo_id,
    )


@router.callback_query(F.data == "sub:check")
async def cb_sub_check(callback: CallbackQuery, bot: Bot) -> None:
    u = callback.from_user
    if is_maintenance_blocked(u.id):
        await callback.answer("△ Идут тех. работы", show_alert=True)
        return

    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        await callback.answer(
            "✕ Ты ещё не подписался на официальный канал и чат Daruv!",
            show_alert=True,
        )
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
        return

    # Засчитываем реферала после подписки на оба ресурса
    await process_verified_referral(bot, u.id)
    await callback.answer("✓ Подписка подтверждена!")

    user_row = db.upsert_user(u.id, u.username, u.full_name)
    await maybe_activate_trial(bot, u.id)
    if user_row["is_connected"] or u.id == ADMIN_ID:
        text, kb, photo_id = build_main_menu(u.id)
    else:
        text, kb, photo_id = build_onboarding_screen(u.id)
    await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)


@router.callback_query(F.data == "check_connection")
async def cb_check_connection(callback: CallbackQuery, bot: Bot) -> None:
    u = callback.from_user
    sub_ok, missing = await check_user_subscriptions(bot, u.id)
    if not sub_ok:
        await callback.answer("✕ Сначала подпишись на канал и чат Daruv", show_alert=True)
        text, kb, photo_id = build_sub_gate_screen(missing)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
        return

    user_row = db.get_user(u.id)
    if user_row and (user_row["is_connected"] or u.id == ADMIN_ID):
        await callback.answer("✓ Подключение активно")
        text, kb, photo_id = build_main_menu(u.id)
        await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
    else:
        await callback.answer(
            "○ Бот ещё не подключён.\nОткрой Настройки → Автоматизация чатов и добавь тег бота.",
            show_alert=True,
        )


@router.callback_query(F.data == "menu")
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
    else:
        text, kb, photo_id = build_main_menu(u.id)

    await render_screen(bot, u.id, text, kb, photo_id=photo_id, callback=callback)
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
        f"◇ <b>Пополнение на свою сумму</b>\n"
        f"───────────────\n"
        f"Отправь число звёзд от <b>1</b> до <b>10000</b>:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="topup")]]
    )
    await render_screen(bot, callback.from_user.id, text, kb, photo_id=None, callback=callback)
    await callback.answer()


async def send_topup_invoice(
    bot: Bot, user_id: int, amount: int, old_msg_id: Optional[int] = None
) -> None:
    invoice_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Пополнить на {amount} ⭐", pay=True)],
            [styled_btn("◁ Отмена · Профиль", style="danger", callback_data="cancel_topup")],
        ]
    )
    sent = await bot.send_invoice(
        chat_id=user_id,
        title=f"Баланс Daruv · {amount} ★",
        description=f"Пополнение внутреннего баланса Daruv на {amount} звёзд.",
        payload=f"daruv_topup:{amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"Баланс {amount} ★", amount=amount)],
        reply_markup=invoice_kb,
    )
    db.set_last_menu_msg(user_id, sent.message_id)
    if old_msg_id and old_msg_id != sent.message_id:
        await safe_delete_message(bot, user_id, old_msg_id)


@router.callback_query(F.data.startswith("topup:buy:"))
async def cb_topup_buy(callback: CallbackQuery, bot: Bot) -> None:
    amount = int(callback.data.split(":")[2])
    old_id = callback.message.message_id if callback.message else None
    await send_topup_invoice(bot, callback.from_user.id, amount, old_msg_id=old_id)
    await callback.answer()


@router.message(TopUpStates.waiting_custom_amount, F.chat.type == "private")
async def on_topup_custom_amount(message: Message, bot: Bot, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 10000):
        await message.answer("○ Введи целое число от 1 до 10000.")
        return
    amount = int(raw)
    await state.clear()
    u = db.get_user(message.from_user.id)
    old_id = u["last_menu_msg_id"] if u else None
    await send_topup_invoice(bot, message.from_user.id, amount, old_msg_id=old_id)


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
        f"○ <b>Техническая поддержка · DARUV</b>\n"
        f"───────────────\n"
        f"Напиши свой вопрос или отправь <b>скриншот, фото, видео, голосовое или файл</b>.\n"
        f"Администратор получит его мгновенно и ответит прямо сюда."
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


@router.message(SupportStates.waiting_user_message, F.chat.type == "private")
async def on_support_user_message(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    u = message.from_user
    db.upsert_user(u.id, u.username, u.full_name)
    uname = f"@{u.username}" if u.username else "без юзернейма"

    admin_header = (
        f"◈ <b>Обращение в тех. поддержку</b>\n"
        f"───────────────\n"
        f"○ От: <b>{html.escape(u.full_name or 'Пользователь')}</b> ({uname})\n"
        f"○ ID: <code>{u.id}</code>"
    )
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("▷ Ответить", style="success", callback_data=f"sup:reply_user:{u.id}"),
                styled_btn("◇ Карточка", style="primary", callback_data=f"adm:u:{u.id}:0"),
            ]
        ]
    )

    try:
        await relay_media_message(bot, message, ADMIN_ID, admin_header, admin_kb)
    except Exception as e:
        logger.warning("Ошибка доставки в тех. поддержку: %s", e)

    user_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("▷ Написать ещё", style="primary", callback_data="support:start")],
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
    target_id = int(callback.data.split(":")[2])
    await state.set_state(SupportStates.waiting_admin_reply)
    await state.update_data(reply_target_id=target_id)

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


@router.message(SupportStates.waiting_admin_reply, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_support_reply_send(message: Message, bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    target_id = data.get("reply_target_id")
    await state.clear()
    if not target_id:
        await message.answer("✕ Получатель не найден.")
        return

    user_header = "◈ <b>Ответ тех. поддержки · DARUV</b>\n───────────────"
    user_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("▷ Ответить", style="primary", callback_data="support:start")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    try:
        await relay_media_message(bot, message, int(target_id), user_header, user_kb)
        await message.answer(
            f"✓ <b>Ответ доставлен</b> пользователю <code>{target_id}</code>.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [styled_btn("▷ Написать ещё", style="primary", callback_data=f"sup:reply_user:{target_id}")],
                    [styled_btn("◈ Админ меню", callback_data="admin")],
                ]
            ),
        )
    except Exception as e:
        await message.answer(f"✕ Не удалось доставить ответ: {html.escape(str(e))}")


# ----------------------------------------------------------------------------
# 3. РАЗДЕЛ «КОМАНДЫ» (ОБЫЧНЫЕ + PLUS)
# ----------------------------------------------------------------------------

@router.callback_query(F.data == "cmds")
async def cb_cmds_hub(callback: CallbackQuery, bot: Bot) -> None:
    text, kb = build_commands_hub()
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
    plan_key = callback.data.split(":")[2]
    plan = SHOP_PLANS.get(plan_key)
    if not plan:
        await callback.answer("✕ Тариф не найден", show_alert=True)
        return

    user_id = callback.from_user.id
    price = db.get_plan_price(plan_key)
    if not db.spend_balance(user_id, price):
        await callback.answer(
            f"✕ Недостаточно средств на балансе ({price} ★).\nПополни баланс в Профиле!",
            show_alert=True,
        )
        return

    db.grant_plus(user_id, days=plan["days"], stars_paid=0)
    user = db.get_user(user_id)
    plus_status = format_plus_status(user)

    await notify_admin_purchase(
        bot=bot,
        buyer_id=user_id,
        title=plan["title"],
        amount=price,
        method="с баланса",
        extra_line=f"○ Статус: <b>{plus_status}</b>",
    )

    text = (
        f"✦ <b>Daruv Plus активирован с баланса!</b>\n"
        f"───────────────\n"
        f"○ Тариф: <b>{plan['title']}</b>\n"
        f"◇ Статус: <b>{plus_status}</b>\n"
        f"⋆ Списано: <b>{price} ★</b> · Остаток: <b>{user['balance']} ★</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("△ Открыть Удалёнки", style="primary", callback_data="deleted:0")],
            [styled_btn("◈ Главное меню", style="success", callback_data="menu")],
        ]
    )
    await render_screen(
        bot=bot,
        user_id=user_id,
        text=text,
        reply_markup=kb,
        photo_id=db.get_screen_photo("menu"),
        effect_id=CELEBRATION_EFFECT_ID,
    )
    await callback.answer("✦ Plus активирован!")


@router.callback_query(F.data.startswith("pay:stars:"))
async def cb_buy_plan_stars(callback: CallbackQuery, bot: Bot) -> None:
    plan_key = callback.data.split(":")[2]
    plan = SHOP_PLANS.get(plan_key)
    if not plan:
        await callback.answer("✕ Тариф не найден", show_alert=True)
        return

    user_id = callback.from_user.id
    price = db.get_plan_price(plan_key)
    old_msg_id = callback.message.message_id if callback.message else None

    invoice_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Оплатить {price} ⭐", pay=True)],
            [styled_btn("◁ Отмена · Назад в Shop", style="danger", callback_data="cancel_invoice")],
        ]
    )

    # СНАЧАЛА отправляем счёт, и только ПОСЛЕ этого удаляем старое меню (фикс пустого чата)
    sent = await bot.send_invoice(
        chat_id=user_id,
        title=f"Daruv Plus · {plan['short']}",
        description=(
            f"Подписка Daruv Plus ({plan['title']}). "
            f"Открывает .antimute, Удалёнки и .clear."
        ),
        payload=f"daruv_plus:{plan_key}",
        provider_token="",  # Для Telegram Stars (XTR) всегда пустая строка
        currency="XTR",
        prices=[LabeledPrice(label=plan["title"], amount=price)],
        reply_markup=invoice_kb,
    )
    db.set_last_menu_msg(user_id, sent.message_id)
    if old_msg_id and old_msg_id != sent.message_id:
        await safe_delete_message(bot, user_id, old_msg_id)
    await callback.answer()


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
    if payload.startswith("daruv_plus:"):
        plan_key = payload.split(":", 1)[1]
        if plan_key in SHOP_PLANS:
            if query.currency == "XTR" and query.total_amount == db.get_plan_price(plan_key):
                await query.answer(ok=True)
            else:
                await query.answer(ok=False, error_message="Цена изменилась. Открой магазин заново.")
            return
    elif payload.startswith("daruv_topup:"):
        amt_str = payload.split(":", 1)[1]
        if amt_str.isdigit() and int(amt_str) > 0:
            await query.answer(ok=True)
            return
    await query.answer(ok=False, error_message="Платёж недоступен.")


@router.message(F.successful_payment)
async def on_successful_payment(message: Message, bot: Bot) -> None:
    payment = message.successful_payment
    user_id = message.from_user.id
    payload = payment.invoice_payload
    amount = payment.total_amount

    # 1. Пополнение баланса
    if payload.startswith("daruv_topup:"):
        db.add_balance(user_id, amount)
        await reward_referrer_on_payment(bot, user_id, amount)
        u = db.get_user(user_id)
        await notify_admin_purchase(
            bot=bot,
            buyer_id=user_id,
            title=f"Пополнение баланса (+{amount} ★)",
            amount=amount,
            method="Telegram Stars",
            extra_line=f"⋆ Новый баланс: <b>{u['balance']} ★</b>",
        )
        text = (
            f"✦ <b>Баланс пополнен!</b>\n"
            f"───────────────\n"
            f"○ Зачислено: <b>+{amount} ★</b>\n"
            f"⋆ Текущий баланс: <b>{u['balance']} ★</b>\n\n"
            f"<i>Теперь ты можешь оплатить Daruv Plus прямо с баланса.</i>"
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [styled_btn("✦ Перейти в Daruv Shop", style="success", callback_data="shop")],
                [styled_btn("○ Профиль", style="primary", callback_data="profile")],
            ]
        )
        await render_screen(
            bot=bot,
            user_id=user_id,
            text=text,
            reply_markup=kb,
            photo_id=db.get_screen_photo("profile"),
            effect_id=CELEBRATION_EFFECT_ID,
        )
        return

    # 2. Прямая покупка Daruv Plus через Stars
    if not payload.startswith("daruv_plus:"):
        return

    plan_key = payload.split(":", 1)[1]
    plan = SHOP_PLANS.get(plan_key)
    if not plan:
        return

    db.grant_plus(user_id, days=plan["days"], stars_paid=amount)
    await reward_referrer_on_payment(bot, user_id, amount)
    user = db.get_user(user_id)
    plus_status = format_plus_status(user)
    await notify_admin_purchase(
        bot=bot,
        buyer_id=user_id,
        title=plan["title"],
        amount=amount,
        method="Telegram Stars",
        extra_line=f"○ Статус: <b>{plus_status}</b>",
    )

    text = (
        f"✦ <b>Daruv Plus активирован!</b>\n"
        f"───────────────\n"
        f"○ Тариф: <b>{plan['title']}</b>\n"
        f"◇ Статус: <b>{plus_status}</b>\n"
        f"⋆ Оплачено: <b>{amount} ★</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [styled_btn("△ Открыть Удалёнки", style="primary", callback_data="deleted:0")],
            [styled_btn("◈ Главное меню", style="success", callback_data="menu")],
        ]
    )
    await render_screen(
        bot=bot,
        user_id=user_id,
        text=text,
        reply_markup=kb,
        photo_id=db.get_screen_photo("menu"),
        effect_id=CELEBRATION_EFFECT_ID,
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
            f"△ <b>Удалёнки</b>\n"
            f"───────────────\n"
            f"Пока никто не удалял сообщения в подключённых чатах.\n\n"
            f"<i>Как только собеседник удалит сообщение — оно появится здесь.</i>"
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
        f"───────────────",
    ]
    media_buttons: list[InlineKeyboardButton] = []

    for idx, m in enumerate(msgs, start=1):
        ts = datetime.fromtimestamp(m["deleted_at"]).strftime("%d.%m %H:%M")
        ctype = m["content_type"]
        content = html.escape(m["text_content"] or "")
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
    cap = row["text_content"] or None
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


@router.callback_query(F.data.startswith("del_clear:"))
async def cb_clear_peer_deleted(callback: CallbackQuery, bot: Bot) -> None:
    user_id = callback.from_user.id
    peer_chat_id = int(callback.data.split(":")[1])
    db.clear_deleted_by_peer(user_id, peer_chat_id)
    await callback.answer("✓ Удалёнки очищены")
    # Возвращаем к списку собеседников
    callback.data = "deleted:0"
    await cb_deleted_peers(callback, bot)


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
        f"◈ <b>Админ панель · DARUV</b>\n"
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
            [styled_btn("◈ Резервные копии", style="primary", callback_data="adm:backups")],
            [styled_btn("◁ Главное меню", callback_data="menu")],
        ]
    )
    return text, kb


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
        f"◇ Рефералов: <b>{refs_cnt}</b> (заработано {u['ref_earned']} ★)\n"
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
        f"▷ <b>Написать пользователю</b>\n"
        f"───────────────\n"
        f"Введи <b>ID</b> или <b>@username</b> человека, которому хочешь написать:"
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
        f"○ <b>Фото экранов · DARUV</b>\n"
        f"───────────────\n"
        f"Нажми на любой раздел ниже, чтобы поставить или удалить фото этого экрана:"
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
        f"⋆ <b>Редактор цен · Daruv Shop</b>\n"
        f"───────────────\n"
        f"Нажми на тариф, чтобы изменить его цену в звёздах ★:"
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
    if not raw.isdigit() or not (1 <= int(raw) <= 100000):
        await message.answer("○ Введи целое число от 1 до 100000.")
        return
    data = await state.get_data()
    plan_key = data.get("price_plan_key")
    await state.clear()
    if plan_key in SHOP_PLANS:
        db.set_plan_price(plan_key, int(raw))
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
        f"Доступ к боту и зачёт рефералов работают после подписки на <b>оба</b> ресурса.\n\n"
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
    delay = get_tiktok_delay()
    preset = get_tiktok_preset()
    demo_cnt = len(TIKTOK_DEMO_MSG_IDS)

    text = (
        f"✦ <b>TikTok Студия · PRO</b>\n"
        f"───────────────\n"
        f"Всё для съёмки вирусных роликов без лишней суеты и палева личных данных.\n\n"
        f"○ Маскировка ID и юзеров: <b>{'✓ ВКЛ' if tt else '○ ВЫКЛ'}</b>\n"
        f"◇ Демо-цифры (<code>{preset['label']}</code>): <b>{'✓ ВКЛ' if demo else '○ ВЫКЛ'}</b>\n"
        f"◇ Скрыть «Админ меню»: <b>{'✓ ВКЛ' if hide_adm else '○ ВЫКЛ'}</b>\n"
        f"◇ Таймер сцен: <b>{delay} сек.</b> <i>(успеешь перейти в главное меню!)</i>\n\n"
        f"<i>Быстрый возврат в студию в любой момент: <code>/tt</code></i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn(
                    "✕ Выкл TikTok режим" if tt else "✦ Включить TikTok режим",
                    style="danger" if tt else "success",
                    callback_data="adm:tt:toggle:tiktok_mode",
                )
            ],
            [
                styled_btn(
                    f"◇ Цифры: {'ВКЛ' if demo else 'ВЫКЛ'}",
                    style="primary",
                    callback_data="adm:tt:toggle:tiktok_demo_stats",
                ),
                styled_btn(
                    f"⋆ Пресет: {preset['label']}",
                    style="primary",
                    callback_data="adm:tt:preset",
                ),
            ],
            [
                styled_btn(
                    f"○ Скрыть админку: {'ВКЛ' if hide_adm else 'ВЫКЛ'}",
                    callback_data="adm:tt:toggle:tiktok_hide_admin",
                ),
                styled_btn(
                    f"↻ Таймер: {delay}с",
                    style="primary",
                    callback_data="adm:tt:delay",
                ),
            ],
            [
                styled_btn("△ Удалёнка (текст)", style="danger", callback_data="adm:tt:demo:deleted"),
                styled_btn("△ Удалёнка (ГС)", style="danger", callback_data="adm:tt:demo:voice"),
            ],
            [
                styled_btn("⋆ Дождь рефералов x3", style="success", callback_data="adm:tt:demo:rain"),
                styled_btn("✦ Конфетти Plus", style="success", callback_data="adm:tt:demo:plus"),
            ],
            [
                styled_btn("✕ Карточка Мута", style="primary", callback_data="adm:tt:demo:mute"),
                styled_btn("⚡ Обход Anti-Mute", style="primary", callback_data="adm:tt:demo:antimute"),
            ],
            [
                styled_btn("◇ Своя удалёнка (сюжет)", style="primary", callback_data="adm:tt:custom"),
                styled_btn("◇ Превью подключения", callback_data="adm:preview_connect"),
            ],
            [
                styled_btn(
                    f"✕ Убрать дубли ({demo_cnt})" if demo_cnt else "✕ Убрать дубли",
                    style="danger",
                    callback_data="adm:tt:clear",
                ),
                styled_btn("◁ Админ меню", callback_data="admin"),
            ],
        ]
    )
    return text, kb

async def _run_tiktok_scene(bot: Bot, kind: str, delay: int, custom_peer: str = "", custom_text: str = "") -> None:
    """Асинхронно запускает TikTok-сцену после таймера задержки и сохраняет ID для очистки."""
    if delay > 0:
        await asyncio.sleep(delay)

    async def _track(msg: Optional[Message]) -> None:
        if msg:
            TIKTOK_DEMO_MSG_IDS.append(msg.message_id)
            if len(TIKTOK_DEMO_MSG_IDS) > 50:
                TIKTOK_DEMO_MSG_IDS.pop(0)

    try:
        if kind == "deleted":
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "△ <b>Удалённое сообщение</b>\n"
                    "Собеседник <b>@danya_msk</b> удалил сообщение:\n\n"
                    "<blockquote>Ладно, честно — я вчера реально забыл сказать про встречу, не злись 😅</blockquote>"
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
                ),
            )
            await _track(sent)

        elif kind == "voice":
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "△ <b>Удалённое голосовое (0:14)</b>\n"
                    "Собеседник <b>@alina_k</b> удалила голосовое через 2 сек. после отправки.\n\n"
                    "<blockquote><i>[voice · 0:14]</i> — «Я хотела сказать, но передумала…»</blockquote>"
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [styled_btn("▷ Прослушать в Удалёнках", style="primary", callback_data="deleted:0")],
                        [styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")],
                    ]
                ),
            )
            await _track(sent)

        elif kind == "custom":
            peer = html.escape(custom_peer or "@sobesednik")
            body = html.escape(custom_text or "Секретное сообщение…")
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    f"△ <b>Удалённое сообщение</b>\n"
                    f"Собеседник <b>{peer}</b> удалил сообщение:\n\n"
                    f"<blockquote>{body}</blockquote>"
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
                ),
            )
            await _track(sent)

        elif kind == "plus":
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "✦ <b>Daruv Plus активирован!</b>\n"
                    "───────────────\n"
                    "○ Тариф: <b>Безлимит · Навсегда</b>\n"
                    "◇ Статус: <b>✦ Безлимит</b>\n"
                    f"⋆ Оплачено: <b>{db.get_plan_price('unlimited')} ★</b>\n\n"
                    "<i>Все премиум-команды и Удалёнки открыты навсегда.</i>"
                ),
                message_effect_id=CELEBRATION_EFFECT_ID,
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[styled_btn("◈ Главное меню", style="success", callback_data="menu")]]
                ),
            )
            await _track(sent)

        elif kind == "rain":
            drops = [
                ("✦ <b>Новый реферал засчитан!</b>\n───────────────\n○ Пользователь <b>@maxim_v</b> подписался на канал и чат.\n◇ Твои <b>30%</b> с его оплат идут на баланс!"),
                ("✦ <b>Реферальное начисление (+60 ★)</b>\n───────────────\n○ Реферал: <b>@maxim_v</b>\n◇ Твои 30%: <b>+60 ★</b> на баланс"),
                ("✦ <b>Реферальное начисление (+15 ★)</b>\n───────────────\n○ Реферал: <b>@kira_tg</b>\n◇ Твои 30%: <b>+15 ★</b> на баланс"),
                ("✦ <b>Реферальное начисление (+60 ★)</b>\n───────────────\n○ Реферал: <b>@artem_dev</b>\n◇ Твои 30%: <b>+60 ★</b> на баланс"),
            ]
            for idx, txt in enumerate(drops):
                kwargs: dict[str, Any] = {}
                if idx == len(drops) - 1:
                    kwargs["message_effect_id"] = FIRE_EFFECT_ID
                try:
                    sent = await bot.send_message(
                        chat_id=ADMIN_ID,
                        text=txt,
                        reply_markup=InlineKeyboardMarkup(
                            inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
                        ),
                        **kwargs,
                    )
                except TelegramBadRequest:
                    sent = await bot.send_message(
                        chat_id=ADMIN_ID,
                        text=txt,
                        reply_markup=InlineKeyboardMarkup(
                            inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
                        ),
                    )
                await _track(sent)
                if idx < len(drops) - 1:
                    await asyncio.sleep(1.3)

        elif kind == "mute":
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "✕ <b>Вы замучены</b> (30 мин.)\n"
                    "───────────────\n"
                    "Ваши сообщения удаляются автоматически."
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[styled_btn("○ Размутить", style="success", callback_data="tt_demo_unmute")]]
                ),
            )
            await _track(sent)

        elif kind == "antimute":
            sent = await bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "⚡ <b>Anti-Mute · Обход сработал</b>\n"
                    "───────────────\n"
                    "○ Чужой бот попытался удалить твоё сообщение.\n"
                    "✓ <b>@daruv_bot</b> мгновенно переотправил его в обход фильтра!"
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
                ),
            )
            await _track(sent)
    except Exception as e:
        logger.debug("Ошибка TikTok-сцены %s: %s", kind, e)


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


@router.callback_query(F.data == "adm:tt:delay")
async def cb_admin_tt_delay(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    order = [0, 3, 5]
    cur = get_tiktok_delay()
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else 3
    db.set_setting("tiktok_delay", str(nxt))
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer(f"↻ Таймер сцен: {nxt} сек.")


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


@router.callback_query(F.data == "adm:tt:custom")
async def cb_admin_tt_custom(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not is_admin_callback(callback):
        return
    await state.set_state(AdminStates.waiting_tiktok_custom)
    delay = get_tiktok_delay()
    text = (
        f"◇ <b>Своя удалёнка для ролика</b>\n"
        f"───────────────\n"
        f"Отправь в формате: <code>@юзернейм Текст сообщения</code>\n"
        f"Пример: <code>@nastya Ты мне нравишься, но удалю пока не увидел</code>\n\n"
        f"<i>Уведомление прилетит через <b>{delay} сек.</b> — успеешь открыть главное меню!</i>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="adm:tiktok")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_tiktok_custom, F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin_tt_custom_text(message: Message, bot: Bot, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    parts = raw.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("○ Формат: <code>@юзернейм Текст сообщения</code>")
        return
    peer, body = parts[0], parts[1]
    await state.clear()
    await safe_delete_message(bot, ADMIN_ID, message.message_id)

    delay = get_tiktok_delay()
    asyncio.create_task(_run_tiktok_scene(bot, "custom", delay, custom_peer=peer, custom_text=body))
    text, kb, photo_id = build_main_menu(ADMIN_ID)
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=photo_id)


@router.callback_query(F.data == "adm:tt:clear")
async def cb_admin_tt_clear(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    removed = 0
    while TIKTOK_DEMO_MSG_IDS:
        mid = TIKTOK_DEMO_MSG_IDS.pop()
        await safe_delete_message(bot, ADMIN_ID, mid)
        removed += 1
    await callback.answer(f"✓ Удалено дублей: {removed}")
    text, kb = build_admin_tiktok_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)


@router.callback_query(F.data == "tt_demo_unmute")
async def cb_tt_demo_unmute(callback: CallbackQuery) -> None:
    """Интерактивная кнопка «Размутить» на демо-карточке для красивого клика в кадре."""
    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text("○ <b>Мут снят.</b> Можете снова писать.")
    await callback.answer("✓ Пользователь размучен")


@router.callback_query(F.data.startswith("adm:tt:demo:"))
async def cb_admin_tt_demo(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        return
    kind = callback.data.split(":")[3]
    delay = get_tiktok_delay()
    if delay > 0:
        await callback.answer(f"✦ Сцена вылетит через {delay} сек. — переключайся в меню!")
    else:
        await callback.answer("✦ Сцена запущена!")
    asyncio.create_task(_run_tiktok_scene(bot, kind, delay))


# ---------- Архив резервных копий ----------

def build_admin_backups_screen() -> tuple[str, InlineKeyboardMarkup]:
    backups = list_database_backups()
    latest = backups[0] if backups else None
    db_size = os.path.getsize(DB_PATH) if os.path.isfile(DB_PATH) else 0
    db_size_text = f"{db_size / (1024 * 1024):.1f} МБ" if db_size >= 1024 * 1024 else f"{max(1, db_size // 1024)} КБ"
    text = (
        "◈ <b>Резервные копии Daruv</b>\n"
        "───────────────\n"
        f"База: <code>daruv.db</code> · {db_size_text}\n"
        "Автокопирование: <b>каждые 24 часа</b>\n"
        "Автоотправка админу: <b>без звукового уведомления</b>\n"
        f"Хранение на сервере: <b>{len(backups)} копий</b> (последние {BACKUP_RETENTION})\n\n"
        + (f"Последняя копия: <b>{format_backup_name(latest)}</b>" if latest else "Копий пока нет — первая создаётся автоматически.")
    )
    rows: list[list[InlineKeyboardButton]] = []
    for index, path in enumerate(backups[:10]):
        rows.append([styled_btn(f"⇩ {format_backup_name(path)}", style="primary", callback_data=f"adm:backup:get:{index}")])
    rows.append([styled_btn("＋ Создать копию сейчас", style="success", callback_data="adm:backup:create")])
    rows.append([styled_btn("◁ Админ меню", callback_data="admin")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:backups")
async def cb_admin_backups(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    text, kb = build_admin_backups_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.callback_query(F.data.startswith("adm:backup:"))
async def cb_admin_backup_action(callback: CallbackQuery, bot: Bot) -> None:
    if not is_admin_callback(callback):
        await callback.answer("✕ Нет доступа", show_alert=True)
        return
    action = callback.data.split(":", 2)[2]
    try:
        if action == "create":
            path = await asyncio.to_thread(create_database_backup)
            await bot.send_document(
                chat_id=ADMIN_ID,
                document=FSInputFile(path),
                caption=f"◈ Резервная копия Daruv · {format_backup_name(path)}",
                disable_notification=True,
            )
            await callback.answer("✓ Копия создана без звукового уведомления")
        elif action.startswith("get:"):
            index_text = action.split(":", 1)[1]
            if not index_text.isdigit():
                await callback.answer("✕ Неверный номер файла", show_alert=True)
                return
            backups = list_database_backups()
            index = int(index_text)
            if index >= len(backups[:10]):
                await callback.answer("✕ Файл уже недоступен", show_alert=True)
                return
            path = backups[index]
            await bot.send_document(
                chat_id=ADMIN_ID,
                document=FSInputFile(path),
                caption=f"◈ Резервная копия Daruv · {format_backup_name(path)}",
                disable_notification=True,
            )
            await callback.answer("✓ Файл отправлен без звукового уведомления")
        else:
            await callback.answer("✕ Неизвестное действие", show_alert=True)
            return
    except Exception:
        logger.exception("Ошибка работы с резервной копией")
        await callback.answer("✕ Не удалось обработать копию", show_alert=True)
    text, kb = build_admin_backups_screen()
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)


# ---------- Панель экстренных команд и действий ----------

def build_admin_emergency_screen() -> tuple[str, InlineKeyboardMarkup]:
    maint = db.get_bool_setting("maintenance_mode", False)
    text = (
        f"△ <b>Экстренное управление</b>\n"
        f"───────────────\n"
        f"Активных .spam задач: <b>{len(ACTIVE_SPAM_TASKS)}</b>\n"
        f"Режим тех. работ: <b>{'✓ ВКЛ' if maint else '○ ВЫКЛ'}</b>\n\n"
        f"<b>Команды на экстренный случай:</b>\n"
        f"<code>/admin</code> — открыть админку\n"
        f"<code>/reset</code> — сброс FSM и стоп спама\n"
        f"<code>/stopall</code> — остановить весь спам\n"
        f"<code>/maintenance</code> — режим тех. работ\n"
        f"<code>/unmuteall</code> — снять все муты\n"
        f"<code>/giveplus ID ДНИ</code> — выдать Plus\n"
        f"<code>/addbal ID СУММА</code> — изменить баланс\n"
        f"<code>/backup</code> — скачать БД"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                styled_btn("✕ Стоп весь спам", style="danger", callback_data="adm:emerg:stopall"),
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
        for key, task in list(ACTIVE_SPAM_TASKS.items()):
            if not task.done():
                task.cancel()
                cancelled += 1
            ACTIVE_SPAM_TASKS.pop(key, None)
        await callback.answer(f"✓ Остановлено спам-задач: {cancelled}", show_alert=True)
    elif action == "unmuteall":
        cnt = db.clear_all_mutes()
        await callback.answer(f"✓ Снято мутов: {cnt}", show_alert=True)
    elif action == "maint":
        st = db.toggle_bool_setting("maintenance_mode")
        await callback.answer("△ Тех. работы ВКЛ" if st else "✓ Тех. работы ВЫКЛ", show_alert=True)
    elif action == "backup":
        try:
            path = await asyncio.to_thread(create_database_backup)
            await bot.send_document(
                chat_id=ADMIN_ID,
                document=FSInputFile(path),
                caption=f"◈ Резервная копия Daruv · {format_backup_name(path)}",
                disable_notification=True,
            )
            await callback.answer("✓ Копия отправлена без звукового уведомления")
        except Exception:
            logger.exception("Экстренный бэкап не создан")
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
        f"▷ <b>Рассылка пользователям</b>\n"
        f"───────────────\n"
        f"Отправь текст или фото с подписью для рассылки всем пользователям бота."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("◁ Отмена", style="danger", callback_data="admin")]]
    )
    await render_screen(bot, ADMIN_ID, text, kb, photo_id=None, callback=callback)
    await callback.answer()


@router.message(AdminStates.waiting_broadcast, F.from_user.id == ADMIN_ID)
async def on_admin_broadcast_send(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    user_ids = db.get_all_user_ids()
    sent_ok = 0
    for uid in user_ids:
        try:
            await message.copy_to(chat_id=uid)
            sent_ok += 1
            await asyncio.sleep(0.05)
        except Exception:
            continue

    await safe_delete_message(bot, ADMIN_ID, message.message_id)
    text, kb = build_admin_home()
    await render_screen(
        bot,
        ADMIN_ID,
        f"✓ <b>Рассылка завершена:</b> доставлено {sent_ok} из {len(user_ids)}.\n\n{text}",
        kb,
        photo_id=None,
    )


# ----------------------------------------------------------------------------
# 7. КНОПКА «РАЗМУТИТЬ» ВНУТРИ ЛИЧНОГО ЧАТА
# ----------------------------------------------------------------------------

@router.callback_query(F.data.startswith("unmute:"))
async def cb_inline_unmute(callback: CallbackQuery, bot: Bot) -> None:
    _, owner_str, chat_str = callback.data.split(":")
    owner_id = int(owner_str)
    chat_id = int(chat_str)

    if callback.from_user.id not in (owner_id, ADMIN_ID):
        await callback.answer("✕ Снять мут может только владелец чата", show_alert=True)
        return

    db.remove_mute(owner_id, chat_id)
    await callback.answer("✓ Пользователь размучен")

    # Обновляем карточку мута прямо в бизнес-чате
    user = db.get_user(owner_id)
    bc_id = user["business_connection_id"] if user else None
    if callback.message:
        done_txt = "○ <b>Мут снят.</b> Можете снова писать."
        try:
            await bot.edit_message_caption(
                chat_id=chat_id,
                message_id=callback.message.message_id,
                caption=done_txt,
                business_connection_id=bc_id,
            )
        except TelegramBadRequest:
            with suppress(TelegramBadRequest):
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=callback.message.message_id,
                    text=done_txt,
                    business_connection_id=bc_id,
                )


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


async def run_spam_task(
    bot: Bot, bc_id: str, owner_id: int, chat_id: int, count: int, payload_text: str
) -> None:
    _wm_token = _WM_SKIP.set(True)  # спам-сообщения без подписи
    try:
        await _run_spam_task_inner(bot, bc_id, owner_id, chat_id, count, payload_text)
    finally:
        _WM_SKIP.reset(_wm_token)


async def _run_spam_task_inner(
    bot: Bot, bc_id: str, owner_id: int, chat_id: int, count: int, payload_text: str
) -> None:
    """Асинхронная отправка сообщений по команде .spam с защитой от FloodWait."""
    key = (owner_id, chat_id)
    try:
        for _ in range(count):
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=payload_text,
                    business_connection_id=bc_id,
                )
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 0.5)
                await bot.send_message(
                    chat_id=chat_id,
                    text=payload_text,
                    business_connection_id=bc_id,
                )
            await asyncio.sleep(0.35)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.warning("Ошибка в .spam: %s", e)
    finally:
        if ACTIVE_SPAM_TASKS.get(key) is asyncio.current_task():
            ACTIVE_SPAM_TASKS.pop(key, None)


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
    """Редактирует сообщение в бизнес-чате с мягкой обработкой FloodWait."""
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            business_connection_id=bc_id,
        )
        return True
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after + 0.3)
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                business_connection_id=bc_id,
            )
            return True
    except TelegramBadRequest as e:
        if "message is not modified" in str(e).lower():
            return True
        return False
    except Exception:
        return False


def _register_fx_task(owner_id: int, chat_id: int, coro: Any) -> None:
    """Запускает фоновую анимацию/эффект в чате (предыдущая в этом чате аккуратно отменяется)."""
    key = (owner_id, chat_id)
    old = ACTIVE_FX_TASKS.get(key)
    if old and not old.done():
        old.cancel()

    async def _runner() -> None:
        try:
            await coro
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug("Ошибка в FX-задаче: %s", e)
        finally:
            if ACTIVE_FX_TASKS.get(key) is asyncio.current_task():
                ACTIVE_FX_TASKS.pop(key, None)

    ACTIVE_FX_TASKS[key] = asyncio.create_task(_runner())


async def run_type_effect(bot: Bot, bc_id: str, chat_id: int, raw_text: str) -> None:
    """Команда .type — плавный эффект живой печати текста по буквам с курсором ▍."""
    clean = raw_text[:400]
    if not clean:
        return
    # Адаптивный шаг символов (максимум ~14 кадров, чтобы не ловить FloodWait)
    step = max(1, (len(clean) + 13) // 14)
    first_chunk = html.escape(clean[:step])
    sent = await bot.send_message(
        chat_id=chat_id,
        text=f"{first_chunk}▍",
        business_connection_id=bc_id,
    )
    pos = step
    while pos < len(clean):
        await asyncio.sleep(0.35)
        pos = min(len(clean), pos + step)
        chunk = html.escape(clean[:pos])
        cursor = "▍" if pos < len(clean) else ""
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, f"{chunk}{cursor}"):
            break
    # Финальный чистый текст без курсора
    await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, html.escape(clean))


async def run_boom_effect(
    bot: Bot, bc_id: str, chat_id: int, seconds: int, body: str
) -> None:
    """Команда .boom — самоуничтожающееся сообщение с обратным отсчётом."""
    sec = max(1, min(60, seconds))
    safe_body = html.escape(body)
    sent = await bot.send_message(
        chat_id=chat_id,
        text=f"{safe_body}\n\n<i>○ Исчезнет через {sec} сек.</i>",
        business_connection_id=bc_id,
    )

    remaining = sec
    while remaining > 0:
        step = 1 if remaining <= 5 else (5 if remaining > 15 else 2)
        sleep_time = min(step, remaining)
        await asyncio.sleep(sleep_time)
        remaining -= sleep_time
        if remaining > 0:
            await _safe_edit_business(
                bot,
                bc_id,
                chat_id,
                sent.message_id,
                f"{safe_body}\n\n<i>○ Исчезнет через {remaining} сек.</i>",
            )

    await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, "💥")
    await asyncio.sleep(0.65)
    mark_self_deleted(bc_id, sent.message_id)
    with suppress(Exception):
        await bot.delete_business_messages(
            business_connection_id=bc_id,
            message_ids=[sent.message_id],
        )


async def run_anim_effect(
    bot: Bot, bc_id: str, chat_id: int, mode: str, extra_text: str = ""
) -> None:
    """Команда .anim (Plus) — анимации heart / load / matrix прямо в одном сообщении."""
    mode = mode.lower().strip()

    if mode in ("load", "загрузка"):
        title = html.escape(extra_text or "Загрузка данных...")
        frames = [
            f"◈ <b>{title}</b>\n<code>[░░░░░░░░░░] 0%</code>",
            f"◈ <b>{title}</b>\n<code>[▓▓░░░░░░░░] 20%</code>",
            f"◈ <b>{title}</b>\n<code>[▓▓▓▓▓░░░░░] 50%</code>",
            f"◈ <b>{title}</b>\n<code>[▓▓▓▓▓▓▓▓░░] 80%</code>",
            f"◈ <b>{title}</b>\n<code>[▓▓▓▓▓▓▓▓▓▓] 100%</code>\n✓ <b>Готово!</b>",
        ]
        delay = 0.65
    elif mode in ("matrix", "матрица"):
        frames = [
            "<code>&gt; init daruv_core.sh</code>\n<code>01001000 01100101</code>",
            "<code>&gt; bypass_firewall --fast</code>\n<code>01101100 01101100 01101111</code>",
            "<code>&gt; decrypting stream [██████░░░░] 62%</code>\n<code>01000100 01000001 01010010</code>",
            "<code>&gt; decrypting stream [██████████] 100%</code>\n<code>ACCESS GRANTED</code>",
            "◈ <b>DARUV TERMINAL</b>\n───────────────\n✓ Система синхронизирована · <code>status: OK</code>",
        ]
        delay = 0.7
    else:
        # По умолчанию heart (сердце)
        frames = [
            "🤍",
            "🩷🤍🩷",
            "🤍🩷🤍\n🩷❤️🩷\n🤍🩷🤍",
            "🩷❤️🩷❤️🩷\n❤️💖❤️💖❤️\n🩷❤️💖❤️🩷\n  🩷❤️❤️🩷\n    ❤️",
            "❤️💖❤️💖❤️\n💖💗💖💗💖\n❤️💖💗💖❤️\n  💖❤️❤️💖\n    💖",
            "💗✨ <b>DARUV</b> ✨💗",
        ]
        delay = 0.65

    sent = await bot.send_message(
        chat_id=chat_id,
        text=frames[0],
        business_connection_id=bc_id,
    )
    for frame in frames[1:]:
        await asyncio.sleep(delay)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, frame):
            break


# ============================================================================
# ВЕСЁЛЫЕ АНИМАЦИИ: 5 обычных + 5 Plus
# ============================================================================

FUN_FREE_CMDS: dict[str, str] = {
    ".love": "love", ".любовь": "love", ".лав": "love",
    ".dice": "dice", ".кубик": "dice",
    ".coin": "coin", ".монета": "coin",
    ".count": "count", ".отсчет": "count", ".отсчёт": "count",
    ".8ball": "ball", ".шар": "ball",
}
FUN_PLUS_CMDS: dict[str, str] = {
    ".slot": "slot", ".слот": "slot",
    ".hack": "hack", ".взлом": "hack",
    ".glitch": "glitch", ".глитч": "glitch",
    ".rain": "rain", ".дождь": "rain",
    ".rocket": "rocket", ".ракета": "rocket",
}

_BLANK = "\u3000"
_HEART_SMALL = ["01010", "11111", "01110", "00100"]
_HEART_BIG = ["0110110", "1111111", "1111111", "0111110", "0011100", "0001000"]


def _heart_art(sym: str, rows: list[str]) -> str:
    return "\n".join("".join(sym if c == "1" else _BLANK for c in r) for r in rows)


def _keycap(n: int) -> str:
    return "🔟" if n >= 10 else f"{n}\ufe0f\u20e3"


def _build_fun_frames(key: str, arg: str, peer: str) -> tuple[list[str], float]:
    """Собирает кадры анимации и задержку между ними (не быстрее 0.55 сек — защита от FloodWait)."""
    arg = (arg or "").strip()

    if key == "love":
        name = html.escape(arg[:30])
        tail = f"\n💌 <i>{name}</i>" if name else ""
        big = lambda s: _heart_art(s, _HEART_BIG)  # noqa: E731
        frames = [
            "🤍",
            "🩷  🤍  🩷",
            _heart_art("🩷", _HEART_SMALL),
            big("🩷"),
            big("❤️"),
            big("💖"),
            big("❤️") + "\n\n<b>I</b>",
            big("💖") + "\n\n<b>I ❤️</b>",
            big("❤️") + "\n\n<b>I ❤️ U</b>",
            big("💗") + "\n\n<b>I LOVE YOU</b>" + tail,
            big("💖") + "\n\n✨ <b>I LOVE YOU</b> ✨" + tail,
            big("💗") + "\n\n💞 <b>I LOVE YOU</b> 💞" + tail,
        ]
        return frames, 0.7

    if key == "dice":
        faces = "⚀⚁⚂⚃⚄⚅"
        res = random.randint(1, 6)
        frames = [f"🎲 <b>Бросаю кубик…</b>\n{random.choice(faces)}" for _ in range(5)]
        frames.append(f"🎲 <b>Выпало: {res}</b>\n{faces[res - 1]}")
        return frames, 0.6

    if key == "coin":
        result = random.choice(["🦅 <b>Орёл!</b>", "🌙 <b>Решка!</b>"])
        frames = [
            "🪙 <b>Подбрасываю…</b>",
            "🪙 ⬆️",
            "🪙 ⬆️⬆️",
            "🪙 ⬆️⬆️⬆️",
            "🪙 ⬇️⬇️",
            "🪙 ⬇️",
            result,
        ]
        return frames, 0.6

    if key == "count":
        try:
            n = int(arg.split()[0]) if arg else 5
        except ValueError:
            n = 5
        n = max(3, min(10, n))
        frames = [f"{_keycap(i)}\n<i>Приготовься…</i>" for i in range(n, 0, -1)]
        frames.append("🚀 <b>СТАРТ!</b> 🎉")
        return frames, 0.9

    if key == "ball":
        answers = [
            "✅ Да, определённо", "✅ Без сомнений", "✅ Скорее да",
            "🤔 Пока неясно, спроси позже", "🤔 Сконцентрируйся и спроси ещё раз",
            "❌ Скорее нет", "❌ Мой ответ — нет", "❌ Даже не думай",
        ]
        q = html.escape(arg[:120])
        head = f"❓ <i>{q}</i>\n\n" if q else ""
        frames = [
            head + "🎱", head + "🎱 .", head + "🎱 . .", head + "🎱 . . .",
            head + f"🎱 <b>{random.choice(answers)}</b>",
        ]
        return frames, 0.6

    if key == "slot":
        symbols = ["🍒", "🍋", "🍇", "🔔", "💎", "7️⃣"]
        final = [random.choice(symbols) for _ in range(3)]
        if random.random() < 0.15:
            final = [final[0]] * 3

        def board(reels: list[str]) -> str:
            return "🎰 <b>SLOT</b> 🎰\n┏━━━━━━━━━┓\n┃ " + "  ".join(reels) + " ┃\n┗━━━━━━━━━┛"

        frames = []
        for step in range(9):
            reels = [final[i] if step >= 3 + 2 * i else random.choice(symbols) for i in range(3)]
            frames.append(board(reels))
        if len(set(final)) == 1:
            verdict = "💥 <b>ДЖЕКПОТ!</b> 💥"
        elif len(set(final)) == 2:
            verdict = "✨ Почти! Две одинаковые"
        else:
            verdict = "💨 Не повезло — крути ещё!"
        frames.append(board(final) + "\n\n" + verdict)
        return frames, 0.6

    if key == "hack":
        t = html.escape((arg or peer or "цель")[:40])
        bar = lambda p: "█" * (p // 10) + "░" * (10 - p // 10)  # noqa: E731
        frames = [
            f"<code>&gt; target: {t}</code>\n<code>&gt; подключение…</code>",
            f"<code>&gt; target: {t}</code>\n<code>&gt; сканирую порты [{bar(20)}] 20%</code>",
            f"<code>&gt; обхожу защиту [{bar(50)}] 50%</code>",
            f"<code>&gt; расшифровываю [{bar(80)}] 80%</code>",
            f"<code>&gt; расшифровываю [{bar(100)}] 100%</code>",
            "<code>&gt; ACCESS GRANTED ✓</code>\n<code>&gt; скачиваю данные…</code>",
            f"💀 <b>{t}</b>\n───────────────\n😄 <i>Шутка! Ничего не взломано.</i>",
        ]
        return frames, 0.8

    if key == "glitch":
        text = (arg or "DARUV")[:60]
        glyphs = "▒░▓█#@%&?!*"

        def scramble(p: float) -> str:
            return "".join(
                random.choice(glyphs) if (ch != " " and random.random() < p) else ch for ch in text
            )

        frames = [f"<code>{html.escape(scramble(p))}</code>" for p in (0.9, 0.7, 0.5, 0.35, 0.2, 0.1)]
        frames.append(f"<b>{html.escape(text)}</b>")
        return frames, 0.6

    if key == "rain":
        parts = arg.split()
        sym = html.escape(parts[0][:8]) if parts else "💧"
        cols, rows_n = 7, 5
        active = random.sample(range(cols), 5)
        start = {c: random.randrange(rows_n) for c in active}
        frames = []
        for k in range(8):
            grid = [[_BLANK] * cols for _ in range(rows_n)]
            for c in active:
                grid[(start[c] + k) % rows_n][c] = sym
            frames.append("☁️☁️☁️☁️☁️☁️☁️\n" + "\n".join("".join(r) for r in grid))
        frames.append("🌈 <b>Дождь закончился</b>")
        return frames, 0.6

    # rocket
    width = 10
    frames = ["🚀 <b>Запуск…</b>"]
    for pos in range(width):
        track = ["‧"] * width
        if pos > 0:
            track[pos - 1] = "🔥"
        track[pos] = "🚀"
        frames.append("".join(track))
    frames += ["💥", "🌌 <b>Ракета в космосе</b> ✨"]
    return frames, 0.6


async def _play_frames(
    bot: Bot, bc_id: str, chat_id: int, frames: list[str], delay: float
) -> None:
    sent = await bot.send_message(chat_id=chat_id, text=frames[0], business_connection_id=bc_id)
    for frame in frames[1:]:
        await asyncio.sleep(delay)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, frame):
            break


async def run_fun_effect(
    bot: Bot, bc_id: str, chat_id: int, key: str, arg: str, peer_label: str
) -> None:
    """Весёлые анимации: .love .dice .coin .count .8ball (free) и .slot .hack .glitch .rain .rocket (Plus)."""
    frames, delay = _build_fun_frames(key, arg, peer_label)
    await _play_frames(bot, bc_id, chat_id, frames, delay)


async def run_fake_action(bot: Bot, bc_id: str, chat_id: int, mode: str) -> None:
    """Команда .fake (Plus) — удерживает статус «печатает / ГС / кружок» 30 секунд."""
    action_map = {
        "typing": "typing",
        "печать": "typing",
        "voice": "record_voice",
        "гс": "record_voice",
        "video": "record_video_note",
        "кружок": "record_video_note",
    }
    action = action_map.get(mode.lower().strip(), "typing")
    for _ in range(7):
        with suppress(Exception):
            await bot.send_chat_action(
                chat_id=chat_id,
                action=action,
                business_connection_id=bc_id,
            )
        await asyncio.sleep(4.2)


async def run_dox_prank(bot: Bot, bc_id: str, chat_id: int, target_label: str) -> None:
    """
    Команда .dox (Plus) — исключительно шуточная визуальная анимация поиска.
    Никакие реальные данные не собираются: в финале выводятся белые квадратики ⬜.
    """
    safe_target = html.escape(target_label)
    frames = [
        (
            f"◈ <b>DARUV OSINT · ПОИСК</b>\n"
            f"───────────────\n"
            f"○ Цель: <b>{safe_target}</b>\n"
            f"○ Подключение к открытым узлам…\n"
            f"<code>[▓▓░░░░░░░░] 18%</code>"
        ),
        (
            f"◈ <b>DARUV OSINT · ПОИСК</b>\n"
            f"───────────────\n"
            f"○ Цель: <b>{safe_target}</b>\n"
            f"○ Проверка цифрового следа и метаданных…\n"
            f"<code>[▓▓▓▓▓░░░░░] 49%</code>"
        ),
        (
            f"◈ <b>DARUV OSINT · ПОИСК</b>\n"
            f"───────────────\n"
            f"○ Цель: <b>{safe_target}</b>\n"
            f"○ Сопоставление геолокации и оператора…\n"
            f"<code>[▓▓▓▓▓▓▓▓░░] 83%</code>"
        ),
        (
            f"◈ <b>DARUV OSINT · ДОСЬЕ НАЙДЕНО</b>\n"
            f"───────────────\n"
            f"○ Цель: <b>{safe_target}</b>\n"
            f"○ Номер телефона: ⬜⬜⬜⬜⬜⬜⬜⬜⬜⬜\n"
            f"○ Город проживания: ⬜⬜⬜⬜⬜⬜⬜⬜\n"
            f"○ Провайдер: ⬜⬜⬜⬜⬜⬜⬜\n"
            f"○ IP-адрес: ⬜⬜⬜.⬜⬜⬜.⬜.⬜⬜\n"
            f"───────────────\n"
            f"✓ <b>Поиск завершён</b> · <i>данные скрыты</i>"
        ),
    ]
    sent = await bot.send_message(
        chat_id=chat_id,
        text=frames[0],
        business_connection_id=bc_id,
    )
    for frame in frames[1:]:
        await asyncio.sleep(0.85)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, frame):
            break


async def run_snos_prank(
    bot: Bot, bc_id: str, chat_id: int, target_label: str, reason: str
) -> None:
    """
    Команда .snos (Plus) — исключительно шуточная визуальная анимация отправки жалоб.
    Реальные жалобы не отправляются, аккаунты не удаляются.
    """
    safe_target = html.escape(target_label)
    safe_reason = html.escape(reason or "Нарушение правил платформы Telegram")
    frames = [
        (
            f"△ <b>СИСТЕМА МОДЕРАЦИИ · ОТПРАВКА</b>\n"
            f"───────────────\n"
            f"○ Объект: <b>{safe_target}</b>\n"
            f"○ Отправка жалоб: <b>17 / 100</b>\n"
            f"<code>[▓▓░░░░░░░░] 17%</code>"
        ),
        (
            f"△ <b>СИСТЕМА МОДЕРАЦИИ · ОТПРАВКА</b>\n"
            f"───────────────\n"
            f"○ Объект: <b>{safe_target}</b>\n"
            f"○ Отправка жалоб: <b>54 / 100</b>\n"
            f"<code>[▓▓▓▓▓░░░░░] 54%</code>"
        ),
        (
            f"△ <b>СИСТЕМА МОДЕРАЦИИ · ОТПРАВКА</b>\n"
            f"───────────────\n"
            f"○ Объект: <b>{safe_target}</b>\n"
            f"○ Отправка жалоб: <b>89 / 100</b>\n"
            f"<code>[▓▓▓▓▓▓▓▓▓░] 89%</code>"
        ),
        (
            f"△ <b>ОТЧЁТ ПО ОБРАЩЕНИЮ</b>\n"
            f"───────────────\n"
            f"✓ <b>100 жалоб отправлены</b>\n"
            f"○ Объект: <b>{safe_target}</b>\n"
            f"○ Причина: <b>{safe_reason}</b>\n"
            f"○ Статус: <b>Удаление аккаунта в течение 48 часов</b>\n"
            f"───────────────\n"
            f"◇ Заявка зафиксирована системой"
        ),
    ]
    sent = await bot.send_message(
        chat_id=chat_id,
        text=frames[0],
        business_connection_id=bc_id,
    )
    for frame in frames[1:]:
        await asyncio.sleep(0.8)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, frame):
            break


async def schedule_secret_delete(
    bot: Bot, bc_id: str, message_id: int, delay_sec: int
) -> None:
    """Команда .secret — автоматически удаляет сообщение владельца через delay_sec секунд."""
    await asyncio.sleep(delay_sec)
    mark_self_deleted(bc_id, message_id)
    with suppress(Exception):
        await bot.delete_business_messages(            business_connection_id=bc_id,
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
# PLUS PACK · 19 новых команд (автоматизация, инструменты, приватность, визуал)
# ============================================================================

PACK_ALIASES: dict[str, str] = {
    ".later": "later", ".позже": "later",
    ".remind": "remind", ".напомни": "remind",
    ".auto": "auto", ".автоответ": "auto",
    ".greet": "greet", ".приветствие": "greet",
    ".night": "night", ".ночь": "night",
    ".tpl": "tpl", ".шаблон": "tpl",
    ".bday": "bday", ".др": "bday",
    ".tr": "tr", ".перевод": "tr",
    ".tts": "tts", ".голос": "tts",
    ".stt": "stt", ".расшифровка": "stt",
    ".calc": "calc", ".счёт": "calc", ".счет": "calc",
    ".qr": "qr", ".кьюар": "qr",
    ".watch": "watch", ".следить": "watch",
    ".nick": "nick", ".ник": "nick",
    ".export": "export", ".экспорт": "export",
    ".stats": "stats", ".стат": "stats",
    ".font": "font", ".шрифт": "font",
    ".quote": "quote", ".цитата": "quote",
    ".timer": "timer", ".таймер": "timer",
    ".haha": "haha", ".хаха": "haha",
    ".troll": "troll", ".тролль": "troll",
    ".photo": "photo", ".фото": "photo",
    ".geo": "geo", ".гео": "geo",
}

PACK_TZ_DEFAULT: int = 3  # UTC+3 по умолчанию для .night / .bday / .stats
PACK_COOLDOWN: dict[tuple, float] = {}

KNOWN_OWNER_CMDS: tuple[str, ...] = tuple(sorted({
    ".afk",
    ".anim",
    ".antimute",
    ".auto",
    ".bday",
    ".boom",
    ".calc",
    ".clear",
    ".dox",
    ".editlog",
    ".export",
    ".fake",
    ".font",
    ".greet",
    ".later",
    ".mute",
    ".nick",
    ".night",
    ".ping",
    ".photo",
    ".фото",
    ".geo",
    ".гео",
    ".qr",
    ".quote",
    ".react",
    ".remind",
    ".save",
    ".secret",
    ".snos",
    ".spam",
    ".stats",
    ".stop",
    ".stt",
    ".timer",
    ".haha",
    ".хаха",
    ".troll",
    ".тролль",
    ".tpl",
    ".tr",
    ".tts",
    ".type",
    ".unmute",
    ".watch",
    ".автоответ",
    ".аним",
    ".антимут",
    ".афк",
    ".бомба",
    ".голос",
    ".докс",
    ".др",
    ".кьюар",
    ".мут",
    ".напомни",
    ".ник",
    ".ночь",
    ".очистить",
    ".перевод",
    ".печать",
    ".пинг",
    ".позже",
    ".приветствие",
    ".размут",
    ".расшифровка",
    ".реакция",
    ".редакт",
    ".сейв",
    ".секрет",
    ".следить",
    ".снос",
    ".спам",
    ".стат",
    ".стоп",
    ".счет",
    ".счёт",
    ".таймер",
    ".фейк",
    ".цитата",
    ".шаблон",
    ".шрифт",
    ".экспорт",
}, key=len, reverse=True))
# ============================================================================
# 20 БЕСПЛАТНЫХ КОМАНД (минимализм: короткие ответы, без лишнего)
# ============================================================================

FREE_ALIASES: dict[str, str] = {
    ".time": "time", ".время": "time",
    ".year": "year", ".год": "year",
    ".rand": "rand", ".число": "rand",
    ".pick": "pick", ".выбор": "pick",
    ".roll": "roll", ".кубы": "roll",
    ".pass": "pass", ".пароль": "pass",
    ".rate": "rate", ".оценка": "rate",
    ".match": "match", ".пара": "match",
    ".tod": "tod", ".правда": "tod",
    ".wish": "wish", ".предсказание": "wish",
    ".kao": "kao", ".рожа": "kao",
    ".clap": "clap", ".клап": "clap",
    ".mock": "mock", ".сарказм": "mock",
    ".spoiler": "spoiler", ".спойлер": "spoiler",
    ".morse": "morse", ".морзе": "morse",
    ".bin": "bin", ".бин": "bin",
    ".rom": "rom", ".рим": "rom",
    ".split": "split", ".дели": "split",
    ".pct": "pct", ".процент": "pct",
    ".age": "age", ".возраст": "age",
}

_RU_DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
_RU_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]
# город -> (IANA-зона, запасной сдвиг в часах, если на сервере нет tzdata)
_TIME_CITIES: dict[str, tuple[str, str, float]] = {
    "москва": ("Europe/Moscow", "Москва", 3), "moscow": ("Europe/Moscow", "Москва", 3),
    "киев": ("Europe/Kyiv", "Киев", 2), "kyiv": ("Europe/Kyiv", "Киев", 2),
    "минск": ("Europe/Minsk", "Минск", 3), "алматы": ("Asia/Almaty", "Алматы", 5),
    "ташкент": ("Asia/Tashkent", "Ташкент", 5), "баку": ("Asia/Baku", "Баку", 4),
    "стамбул": ("Europe/Istanbul", "Стамбул", 3), "дубай": ("Asia/Dubai", "Дубай", 4),
    "лондон": ("Europe/London", "Лондон", 0), "london": ("Europe/London", "Лондон", 0),
    "париж": ("Europe/Paris", "Париж", 1), "берлин": ("Europe/Berlin", "Берлин", 1),
    "нью-йорк": ("America/New_York", "Нью-Йорк", -5), "newyork": ("America/New_York", "Нью-Йорк", -5),
    "лос-анджелес": ("America/Los_Angeles", "Лос-Анджелес", -8),
    "токио": ("Asia/Tokyo", "Токио", 9), "tokyo": ("Asia/Tokyo", "Токио", 9),
    "сеул": ("Asia/Seoul", "Сеул", 9), "пекин": ("Asia/Shanghai", "Пекин", 8),
    "сидней": ("Australia/Sydney", "Сидней", 11), "дели": ("Asia/Kolkata", "Дели", 5.5),
}

_MORSE: dict[str, str] = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    "А": ".-", "Б": "-...", "В": ".--", "Г": "--.", "Д": "-..", "Е": ".", "Ж": "...-", "З": "--..",
    "И": "..", "Й": ".---", "К": "-.-", "Л": ".-..", "М": "--", "Н": "-.", "О": "---", "П": ".--.",
    "Р": ".-.", "С": "...", "Т": "-", "У": "..-", "Ф": "..-.", "Х": "....", "Ц": "-.-.", "Ч": "---.",
    "Ш": "----", "Щ": "--.-", "Ъ": "--.--", "Ы": "-.--", "Ь": "-..-", "Э": "..-..", "Ю": "..--", "Я": ".-.-",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "!": "-.-.--",
}
_KAO: dict[str, str] = {
    "shrug": "¯\\_(ツ)_/¯", "flip": "(╯°□°）╯︵ ┻━┻", "unflip": "┬─┬ ノ( ゜-゜ノ)",
    "lenny": "( ͡° ͜ʖ ͡°)", "hug": "(づ｡◕‿‿◕｡)づ", "cry": "(╥﹏╥)",
    "happy": "(｡◕‿◕｡)", "bear": "ʕ•ᴥ•ʔ", "love": "(♡´▽`♡)", "wow": "(⊙_⊙)",
}
_TRUTHS = [
    "Какая у тебя самая странная привычка?", "Когда ты последний раз врал(а) и о чём?",
    "Какой твой самый неловкий момент в жизни?", "Что бы ты изменил(а) в своей внешности?",
    "Кого из знакомых ты бы взял(а) с собой на необитаемый остров?", "Какую песню ты слушаешь тайком?",
    "О чём ты мечтаешь, но никому не говоришь?", "Что тебя бесит в людях больше всего?",
]
_DARES = [
    "Отправь последнему в списке чатов смайлик 🐸 без объяснений.", "Напиши сообщение только заглавными буквами.",
    "Расскажи анекдот в голосовом.", "Поставь на аватар смешное фото на час.",
    "Напиши комплимент первому, кто тебе ответит.", "Пришли своё последнее фото из галереи.",
    "Говори стихами следующие 5 минут.", "Сделай 10 приседаний и пришли кружок.",
]
_WISHES = [
    "Сегодня удача на твоей стороне ✨", "Скоро придёт приятная новость 📩", "Не откладывай то, что давно хотел(а) сделать 🚀",
    "Улыбнись, это сегодня сработает лучше всего 🙂", "Кто-то давно хочет тебе написать 👀",
    "Деньги любят счёт, а ты любишь отдых. Выбери разумное 💸", "Хороший день, чтобы начать с нуля 🌱",
    "Не спорь сегодня в чатах, береги нервы 🧘", "Тебя ждёт неожиданная встреча ☕", "Вечером тебя ждёт сюрприз 🎁",
    "Ответ «да» сегодня звучит лучше, чем «нет» 🌟", "Звёзды советуют лечь спать пораньше 🌙",
]


def _fmt_num(x: float) -> str:
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", " ")
    return f"{x:,.2f}".replace(",", " ").rstrip("0").rstrip(".")


def _num(raw: str) -> Optional[float]:
    try:
        return float(raw.replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def _free_now(arg: str) -> tuple[datetime, str]:
    from datetime import timedelta, timezone
    a = arg.strip().lower()
    m = re.fullmatch(r"(?:utc)?([+-])(\d{1,2})(?::?(\d{2}))?", a)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours, mins = int(m.group(2)), int(m.group(3) or 0)
        if hours <= 14 and mins < 60:
            tz = timezone(timedelta(hours=sign * hours, minutes=sign * mins))
            return datetime.now(tz), f"UTC{m.group(1)}{hours}" + (f":{mins:02d}" if mins else "")
    city = _TIME_CITIES.get(a.replace(" ", "")) or _TIME_CITIES.get(a)
    if not city:
        city = ("Europe/Moscow", "Москва", float(PACK_TZ_DEFAULT))
    zone, label, fallback = city
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(zone)), label
    except Exception:
        tz = timezone(timedelta(hours=fallback))
        return datetime.now(tz), f"{label} (без летнего времени)"


def _to_roman(n: int) -> str:
    out = ""
    for val, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                     (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= val:
            out += sym
            n -= val
    return out


def _from_roman(s: str) -> Optional[int]:
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    s = s.upper()
    if not s or any(c not in vals for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = vals[c]
        total += -v if i + 1 < len(s) and vals[s[i + 1]] > v else v
    return total if _to_roman(total) == s else None


def _bar(pct: float, cells: int = 12) -> str:
    n = max(0, min(cells, round(pct / 100 * cells)))
    return "▰" * n + "▱" * (cells - n)


async def handle_free_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int,
    name: str, arg: str, peer_label: str,
) -> None:
    import hashlib
    import secrets
    import string
    esc = html.escape
    note = lambda text, delay=4.0: _pk_note(bot, bc_id, chat_id, text, delay)  # noqa: E731
    say = lambda text: _pk_say(bot, bc_id, chat_id, text)  # noqa: E731
    rep = message.reply_to_message
    rep_text = ((rep.text or rep.caption or "") if rep else "").strip()
    src = arg.strip() or rep_text

    if name == "time":
        now, label = _free_now(arg)
        await say(
            f"◈ <b>{now:%H:%M}</b> · {now.day} {_RU_MONTHS[now.month - 1]} {now.year}, {_RU_DAYS[now.weekday()]}\n"
            f"◇ {esc(label)}"
        )
        return

    if name == "year":
        now, _ = _free_now("")
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end = start.replace(year=start.year + 1)
        pct = (now - start).total_seconds() / (end - start).total_seconds() * 100
        left = (end - now).days
        await say(
            f"◈ <b>{now.year}</b> {_bar(pct, 16)} <b>{pct:.1f}%</b>\n"
            f"○ Прошло {(now - start).days} дн. · осталось {left} дн."
        )
        return

    if name == "rand":
        nums = [int(x) for x in re.findall(r"-?\d+", arg)[:2]]
        lo, hi = (1, 100) if not nums else ((1, nums[0]) if len(nums) == 1 else (nums[0], nums[1]))
        if lo > hi:
            lo, hi = hi, lo
        await say(f"◈ <b>{random.randint(lo, hi)}</b> · число от {lo} до {hi}")
        return

    if name == "pick":
        options = [o.strip() for o in re.split(r"\s*[|,]\s*|\s+или\s+", arg) if o.strip()]
        if len(options) < 2:
            note("○ Формат: <code>.pick пицца | суши | шаурма</code>")
            return
        await say(f"◈ Выбираю: <b>{esc(random.choice(options)[:200])}</b>")
        return

    if name == "roll":
        m = re.fullmatch(r"(\d{1,2})?[dк](\d{1,3})\s*([+-]\s*\d{1,4})?", arg.strip().lower() or "1d6")
        if not m:
            note("○ Формат: <code>.roll 2d6</code> или <code>.roll 1d20+3</code>")
            return
        cnt, sides = int(m.group(1) or 1), max(2, int(m.group(2)))
        bonus = int(m.group(3).replace(" ", "")) if m.group(3) else 0
        rolls = [random.randint(1, sides) for _ in range(max(1, cnt))]
        head = f"{len(rolls)}d{sides}" + (f"{bonus:+d}" if bonus else "")
        extra = f" {bonus:+d}" if bonus else ""
        await say(f"🎲 <b>{head}</b> → {rolls}{extra} = <b>{sum(rolls) + bonus}</b>")
        return

    if name == "pass":
        length = max(8, min(64, int(arg) if arg.strip().isdigit() else 16))
        alphabet = string.ascii_letters + string.digits + "!@#$%*-_+=?"
        while True:
            pw = "".join(secrets.choice(alphabet) for _ in range(length))
            if (any(c.islower() for c in pw) and any(c.isupper() for c in pw)
                    and any(c.isdigit() for c in pw) and any(c in "!@#$%*-_+=?" for c in pw)):
                break
        await _pk_dm(
            bot, owner_id,
            f"◈ <b>Пароль · {length} символов</b>\n<tg-spoiler><code>{esc(pw)}</code></tg-spoiler>\n"
            f"<i>Он только у тебя в личке, в чат не отправлялся.</i>",
        )
        return

    if name == "rate":
        thing = arg.strip() or peer_label
        score = random.randint(0, 10)
        comment = ("катастрофа" if score <= 2 else "так себе" if score <= 4 else "нормально" if score <= 6
                   else "хорошо" if score <= 8 else "шедевр")
        await say(f"◈ <b>{esc(thing[:80])}</b>\n{'★' * score}{'☆' * (10 - score)} <b>{score}/10</b> · <i>{comment}</i>")
        return

    if name == "match":
        if "|" in arg:
            a, b = [x.strip() for x in arg.split("|", 1)]
        elif arg.strip():
            a, b = peer_label, arg.strip()
        else:
            note("○ Формат: <code>.match Аня</code> или <code>.match Аня | Ваня</code>")
            return
        key = "|".join(sorted([a.lower(), b.lower()]))
        pct = int(hashlib.sha256(key.encode()).hexdigest(), 16) % 101
        comment = ("лучше держаться подальше" if pct < 25 else "шансы есть" if pct < 50
                   else "неплохая пара" if pct < 75 else "идеально вместе" if pct < 95 else "судьба")
        await say(f"💞 <b>{esc(a[:40])}</b> + <b>{esc(b[:40])}</b>\n{_bar(pct)} <b>{pct}%</b> · <i>{comment}</i>")
        return

    if name == "tod":
        if random.random() < 0.5:
            await say(f"◈ <b>Правда</b>\n{random.choice(_TRUTHS)}")
        else:
            await say(f"◈ <b>Действие</b>\n{random.choice(_DARES)}")
        return

    if name == "wish":
        await say(f"✦ <b>Предсказание</b>\n<i>{random.choice(_WISHES)}</i>")
        return

    if name == "kao":
        key = arg.strip().lower()
        await say(esc(_KAO.get(key) or random.choice(list(_KAO.values()))))
        return

    if name in ("clap", "mock", "spoiler", "morse"):
        if not src:
            note(f"○ Формат: <code>.{name} текст</code> или ответом на сообщение")
            return
        src = src[:400]
        if name == "clap":
            await say("👏 " + " 👏 ".join(esc(w) for w in src.split()) + " 👏")
        elif name == "mock":
            out, i = [], 0
            for ch in src:
                if ch.isalpha():
                    out.append(ch.upper() if i % 2 else ch.lower())
                    i += 1
                else:
                    out.append(ch)
            await say(esc("".join(out)))
        elif name == "spoiler":
            await say(f"<tg-spoiler>{esc(src)}</tg-spoiler>")
        else:
            words = [" ".join(_MORSE.get(c, "?") for c in w.upper()) for w in src.split()]
            await say(f"<code>{esc(' / '.join(words))}</code>")
        return

    if name == "bin":
        if not src:
            note("○ Формат: <code>.bin Привет</code>")
            return
        bits = src.replace(" ", "")
        if set(bits) <= {"0", "1"} and bits and len(bits) % 8 == 0:
            try:
                data = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
                await say(esc(data.decode("utf-8")))
                return
            except Exception:
                pass
        await say("<code>" + " ".join(f"{b:08b}" for b in src[:120].encode("utf-8")) + "</code>")
        return

    if name == "rom":
        raw = arg.strip()
        if raw.isdigit() and 1 <= int(raw) <= 3999:
            await say(f"◈ {raw} = <b>{_to_roman(int(raw))}</b>")
        elif raw and _from_roman(raw):
            await say(f"◈ {esc(raw.upper())} = <b>{_from_roman(raw)}</b>")
        else:
            note("○ Формат: <code>.rom 2026</code> (1–3999) или <code>.rom MMXXVI</code>")
        return

    if name == "split":
        parts = arg.split()
        total = _num(parts[0]) if parts else None
        people = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        tip = _num(parts[2]) if len(parts) > 2 else 0.0
        if not total or total <= 0 or people < 1 or tip is None:
            note("○ Формат: <code>.split 3500 4</code> или с чаевыми <code>.split 3500 4 10</code>")
            return
        full = total * (1 + tip / 100)
        tip_line = f"\n○ Чаевые {_fmt_num(tip)}%: итого {_fmt_num(full)}" if tip else ""
        await say(f"◈ <b>{_fmt_num(full / people)}</b> с человека · {people} чел.{tip_line}")
        return

    if name == "pct":
        parts = arg.split()
        p = _num(parts[0].rstrip("%")) if parts else None
        n = _num(parts[1]) if len(parts) > 1 else None
        if p is None or n is None:
            note("○ Формат: <code>.pct 15 2000</code> — 15% от 2000")
            return
        part = n * p / 100
        await say(
            f"◈ {_fmt_num(p)}% от {_fmt_num(n)} = <b>{_fmt_num(part)}</b>\n"
            f"○ Плюс: {_fmt_num(n + part)} · Минус: {_fmt_num(n - part)}"
        )
        return

    if name == "age":
        m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", arg.strip())
        try:
            born = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).date() if m else None
        except ValueError:
            born = None
        today = datetime.now().date()
        if not born or born > today:
            note("○ Формат: <code>.age 25.12.2000</code>")
            return
        years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        try:
            nxt = born.replace(year=today.year)
        except ValueError:
            nxt = born.replace(year=today.year, day=28)
        if nxt < today:
            try:
                nxt = born.replace(year=today.year + 1)
            except ValueError:
                nxt = born.replace(year=today.year + 1, day=28)
        days_to = (nxt - today).days
        tail = "сегодня день рождения 🎉" if days_to == 0 else f"до дня рождения {days_to} дн."
        await say(f"◈ <b>{years}</b> лет · {(today - born).days} дней жизни\n○ {tail}")
        return


_KNOWN_CMD_SET = frozenset(KNOWN_OWNER_CMDS) | frozenset(FREE_ALIASES)


def normalize_dot_command(text: str) -> str:
    """". mute 10m" -> ".mute 10m": убираем пробелы между точкой и командой (если это известная команда)."""
    m = re.match(r"^\.\s+(\S.*)$", text, re.S)
    if not m:
        return text
    candidate = "." + m.group(1)
    cmd, _ = split_owner_command(candidate)
    extra = ("DL_ALIASES", "LOL_FREE_CMDS", "LOL_PLUS_CMDS", "TT_ADMIN_CMDS")
    known = cmd in _KNOWN_CMD_SET or any(cmd in globals().get(n, {}) for n in extra)
    return candidate if known else text



def split_owner_command(raw_text: str) -> tuple[str, str]:
    """Разбор команды: работает и с пробелом (.mute 10m), и без него (.mute10m)."""
    parts = raw_text.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    if cmd in _KNOWN_CMD_SET or any(
        cmd in globals().get(n, {}) for n in ("DL_ALIASES", "LOL_FREE_CMDS", "LOL_PLUS_CMDS", "TT_ADMIN_CMDS")
    ):
        return cmd, arg
    for known in KNOWN_OWNER_CMDS:
        if cmd.startswith(known) and len(cmd) > len(known):
            rest = parts[0][len(known):]
            if rest[0].isdigit() or not rest[0].isalpha() or len(known) >= 4:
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


# ---------- общие помощники ----------

def _pk_local_now(tz: int = PACK_TZ_DEFAULT) -> datetime:
    return datetime.utcfromtimestamp(time.time() + tz * 3600)


def _pk_note(bot: Bot, bc_id: str, chat_id: int, text: str, delay: float = 4.0) -> None:
    asyncio.create_task(send_temp_business_notice(bot, bc_id, chat_id, text, delay=delay))


async def _pk_dm(bot: Bot, owner_id: int, text: str) -> None:
    with suppress(Exception):
        await bot.send_message(owner_id, text)


async def _pk_say(
    bot: Bot, bc_id: str, chat_id: int, text: str, reply_to: Optional[int] = None
) -> Optional[Message]:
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
    """True, если можно действовать (и ставит метку). Заодно чистит старые записи."""
    now = time.time()
    if len(PACK_COOLDOWN) > 2000:
        for k in [k for k, v in PACK_COOLDOWN.items() if now - v > 86400]:
            PACK_COOLDOWN.pop(k, None)
    if now - PACK_COOLDOWN.get(key, 0.0) < seconds:
        return False
    PACK_COOLDOWN[key] = now
    return True


def _pk_have(*modules: str) -> Optional[str]:
    for m in modules:
        if importlib.util.find_spec(m) is None:
            return m
    return None


def _pk_ffmpeg() -> Optional[str]:
    import shutil
    return shutil.which("ffmpeg")


def _pk_target_text(message: Message, arg: str) -> str:
    """Текст из ответа на сообщение (приоритет) или из аргумента команды."""
    rep = message.reply_to_message
    if rep:
        t = rep.text or rep.caption or ""
        if t.strip():
            return t.strip()
    return arg.strip()


# ---------- безопасный калькулятор ----------

import ast
import math
import operator

_CALC_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_CALC_FUNCS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "log": math.log, "log10": math.log10, "abs": abs, "round": round,
    "floor": math.floor, "ceil": math.ceil,
}
_CALC_CONST = {"pi": math.pi, "e": math.e}


def _calc_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _calc_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CALC_CONST:
        return _CALC_CONST[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _calc_eval(node.operand)
        return v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp) and type(node.op) in _CALC_BIN:
        left, right = _calc_eval(node.left), _calc_eval(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 200 or abs(left) > 1e9:
                raise ValueError("слишком большая степень")
        return _CALC_BIN[type(node.op)](left, right)
    if (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id in _CALC_FUNCS and not node.keywords and len(node.args) <= 2
    ):
        return _CALC_FUNCS[node.func.id](*[_calc_eval(a) for a in node.args])
    raise ValueError("недопустимое выражение")


def safe_calc(expr: str) -> str:
    expr = expr.strip().replace("^", "**").replace("×", "*").replace("÷", "/").replace(":", "/")
    if not expr or len(expr) > 120:
        raise ValueError("пустое или слишком длинное выражение")
    if re.search(r"\d,\d", expr) and "(" not in expr:
        expr = expr.replace(",", ".")
    result = _calc_eval(ast.parse(expr, mode="eval"))
    if isinstance(result, float):
        if math.isnan(result) or math.isinf(result):
            raise ValueError("результат не определён")
        if result.is_integer() and abs(result) < 1e15:
            return str(int(result))
        return f"{result:.10g}"
    return str(result)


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

_QUOTE_FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/system/fonts/DroidSans.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
    "/Library/Fonts/Arial.ttf",
]


def _quote_font(size: int):
    from PIL import ImageFont
    for path in _QUOTE_FONT_PATHS:
        if os.path.exists(path):
            with suppress(Exception):
                return ImageFont.truetype(path, size)
    return None


def render_quote_png(text: str, author: str) -> Optional[bytes]:
    """Возвращает PNG с цитатой или None, если нет Pillow / шрифта с кириллицей."""
    if _pk_have("PIL"):
        return None
    from io import BytesIO
    from PIL import Image, ImageDraw

    font = _quote_font(44)
    small = _quote_font(30)
    if font is None or small is None:
        return None

    width, pad = 1000, 80
    max_w = width - pad * 2
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    lines: list[str] = []
    for para in text[:600].split("\n"):
        cur = ""
        for word in para.split(" "):
            test = f"{cur} {word}".strip()
            if probe.textlength(test, font=font) <= max_w:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    lines = lines[:14]

    line_h = 62
    height = pad * 2 + 90 + len(lines) * line_h + 70
    img = Image.new("RGB", (width, height), (15, 18, 27))
    d = ImageDraw.Draw(img)
    for y in range(height):  # лёгкий градиент
        k = y / height
        d.line([(0, y), (width, y)], fill=(int(15 + 18 * k), int(18 + 14 * k), int(27 + 30 * k)))
    d.rectangle([pad - 30, pad, pad - 22, height - pad], fill=(120, 140, 255))
    big = _quote_font(120) or font
    d.text((pad, pad - 30), "“", font=big, fill=(120, 140, 255))
    y = pad + 80
    for ln in lines:
        d.text((pad, y), ln, font=font, fill=(236, 239, 248))
        y += line_h
    author = (author or "")[:40]
    d.text((pad, height - pad - 20), f"— {author}", font=small, fill=(150, 160, 190))
    mark = "daruv"
    d.text((width - pad - probe.textlength(mark, font=small), height - pad - 20), mark, font=small, fill=(90, 100, 140))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------- хуки на входящие / исходящие сообщения ----------

def pack_count_own(owner_id: int, chat_id: int) -> None:
    _pk_count(owner_id, chat_id, mine=1)


def _pk_count(owner_id: int, chat_id: int, mine: int) -> None:
    now = _pk_local_now()
    db.conn.execute(
        """
        INSERT INTO pk_stats (owner_id, chat_id, day, hour, mine, cnt) VALUES (?, ?, ?, ?, ?, 1)
        ON CONFLICT(owner_id, chat_id, day, hour, mine) DO UPDATE SET cnt = cnt + 1
        """,
        (owner_id, chat_id, now.strftime("%Y-%m-%d"), now.hour, mine),
    )
    db.conn.commit()


async def pack_on_peer_message(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int, ctype: str, content: str
) -> None:
    sender = message.from_user
    _pk_count(owner_id, chat_id, mine=0)

    # .nick — история смен имени / юзернейма собеседника
    uname, fname = sender.username or "", sender.full_name or ""
    last = db.conn.execute(
        "SELECT username, name FROM pk_names WHERE owner_id=? AND chat_id=? ORDER BY id DESC LIMIT 1",
        (owner_id, chat_id),
    ).fetchone()
    if not last or last["username"] != uname or last["name"] != fname:
        db.conn.execute(
            "INSERT INTO pk_names (owner_id, chat_id, username, name, seen_at) VALUES (?,?,?,?,?)",
            (owner_id, chat_id, uname, fname, int(time.time())),
        )
        db.conn.commit()

    # .watch — личное уведомление о сообщении от выбранного человека
    if db.conn.execute(
        "SELECT 1 FROM pk_watch WHERE owner_id=? AND chat_id=?", (owner_id, chat_id)
    ).fetchone():
        shown = html.escape((content or f"[{ctype}]")[:300])
        await _pk_dm(
            bot, owner_id,
            f"◉ <b>{html.escape(fname or uname or str(sender.id))}</b>\n<i>{shown}</i>",
        )

    # .greet — автоприветствие при первом сообщении
    greet = db.conn.execute("SELECT text FROM pk_greet WHERE owner_id=?", (owner_id,)).fetchone()
    if greet:
        done = db.conn.execute(
            "SELECT 1 FROM pk_greeted WHERE owner_id=? AND chat_id=?", (owner_id, chat_id)
        ).fetchone()
        if not done:
            db.conn.execute(
                "INSERT OR IGNORE INTO pk_greeted (owner_id, chat_id) VALUES (?,?)", (owner_id, chat_id)
            )
            db.conn.commit()
            text = greet["text"].replace("{name}", sender.first_name or fname or "")
            with suppress(Exception):
                await _pk_say(bot, bc_id, chat_id, html.escape(text))

    # .auto — автоответы по ключевым словам
    low = (content or "").lower()
    if low:
        for row in db.conn.execute(
            "SELECT keyword, reply FROM pk_autoreply WHERE owner_id=?", (owner_id,)
        ).fetchall():
            if row["keyword"] in low and _pk_cooldown(("auto", owner_id, chat_id, row["keyword"]), 30.0):
                with suppress(Exception):
                    await _pk_say(bot, bc_id, chat_id, html.escape(row["reply"]), reply_to=message.message_id)
                break

    # .night — ночной автоответ по расписанию (если не включён .afk)
    night = db.conn.execute("SELECT * FROM pk_night WHERE owner_id=?", (owner_id,)).fetchone()
    if night and not db.get_afk(owner_id):
        h = _pk_local_now(night["tz"]).hour
        s, e = night["start_h"], night["end_h"]
        inside = (s <= h < e) if s <= e else (h >= s or h < e)
        if inside and _pk_cooldown(("night", owner_id, chat_id), 6 * 3600):
            with suppress(Exception):
                await _pk_say(bot, bc_id, chat_id, html.escape(night["text"]))


# ---------- планировщик (.later / .remind / .bday) ----------

async def pack_scheduler_loop(bot: Bot) -> None:
    last_day = ""
    last_billing = 0.0
    while True:
        try:
            if time.time() - last_billing >= 60:
                last_billing = time.time()
                await billing_reminders(bot)
            now = int(time.time())
            rows = db.conn.execute(
                "SELECT * FROM pk_scheduled WHERE run_at <= ? ORDER BY run_at LIMIT 50", (now,)
            ).fetchall()
            for r in rows:
                db.conn.execute("DELETE FROM pk_scheduled WHERE id=?", (r["id"],))
                db.conn.commit()
                owner = db.get_user(r["owner_id"])
                try:
                    if r["kind"] == "remind":
                        await bot.send_message(r["owner_id"], f"◈ <b>Напоминание</b>\n{html.escape(r['text'])}")
                    elif owner and owner["business_connection_id"]:
                        await bot.send_message(
                            chat_id=r["chat_id"], text=html.escape(r["text"]),
                            business_connection_id=owner["business_connection_id"],
                        )
                except Exception as e:
                    logger.debug("Отложенная отправка не удалась: %s", e)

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
                    if owner["business_connection_id"]:
                        with suppress(Exception):
                            await bot.send_message(
                                chat_id=b["chat_id"], text=html.escape(greet),
                                business_connection_id=owner["business_connection_id"],
                            )
                    await _pk_dm(bot, b["owner_id"], f"◈ <b>День рождения: {html.escape(name)}</b>\nПоздравление отправлено.")

            if today != last_day:  # раз в сутки чистим старую статистику                last_day = today
                old = datetime.utcfromtimestamp(time.time() - 60 * 86400).strftime("%Y-%m-%d")
                db.conn.execute("DELETE FROM pk_stats WHERE day < ?", (old,))
                db.conn.commit()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.debug("Ошибка планировщика: %s", e)
        await asyncio.sleep(5)


# ---------- таймер ----------

async def run_timer_effect(bot: Bot, bc_id: str, chat_id: int, seconds: int, label: str) -> None:
    def fmt(s: int) -> str:
        h, rem = divmod(s, 3600)
        m, sec = divmod(rem, 60)
        return f"{h:d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"

    tag = f" · {html.escape(label)}" if label else ""
    sent = await bot.send_message(
        chat_id=chat_id, text=f"◈ <b>{fmt(seconds)}</b>{tag}", business_connection_id=bc_id
    )
    remaining = seconds
    try:
        while remaining > 0:
            step = 1 if remaining <= 10 else (2 if remaining <= 60 else 5)
            step = min(step, remaining)
            await asyncio.sleep(step)
            remaining -= step
            if remaining > 0:
                await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, f"◈ <b>{fmt(remaining)}</b>{tag}")
        await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, f"✓ <b>Время вышло!</b>{tag}")
    except asyncio.CancelledError:
        await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, f"○ <b>Таймер остановлен</b>{tag}")
        raise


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
    bot: Bot, bc_id: str, chat_id: int, owner_id: int = 0, reply_to: Optional[int] = None
) -> None:
    """.haha: мгновенная реакция 🤣 на сообщение собеседника + 20 «ХАХА» волнами + смеющийся стикер."""

    async def one() -> None:
        text = f"{'ХА' * random.randint(4, 9)} {'ХА' * random.randint(3, 7)}{random.choice(['', ' 😂', ' 🤣', ' 💀'])}"
        for _ in range(2):
            try:
                await bot.send_message(chat_id=chat_id, text=text, business_connection_id=bc_id)
                return
            except TelegramRetryAfter as exc:
                await asyncio.sleep(min(float(exc.retry_after), 5.0))
            except Exception:
                return

    target = reply_to or db.last_peer_message_id(owner_id, chat_id)
    if target:
        with suppress(Exception):
            await bot.set_message_reaction(
                chat_id=chat_id, message_id=target, reaction=[ReactionTypeEmoji(emoji="🤣")]
            )

    for _wave in range(4):  # 4 волны по 5 сообщений = 20 штук
        await asyncio.gather(*(one() for _ in range(5)))
        await asyncio.sleep(0.3)

    stickers = await _haha_stickers(bot)
    if stickers:
        with suppress(Exception):
            await bot.send_sticker(
                chat_id=chat_id, sticker=random.choice(stickers), business_connection_id=bc_id
            )


async def run_troll_effect(bot: Bot, bc_id: str, chat_id: int) -> None:
    import random
    for line in random.sample(TROLL_LINES, 5):
        await bot.send_message(chat_id=chat_id, text=line, business_connection_id=bc_id)
        await asyncio.sleep(1.3)


# ---------- обработчик команд ----------

_TR_LANGS = {"ru", "en", "de", "fr", "es", "it", "pt", "tr", "uk", "pl", "ja", "ko", "ar", "zh", "cs", "nl"}


async def handle_pack_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int,
    name: str, arg: str, peer_label: str,
) -> None:
    note = lambda text, delay=4.0: _pk_note(bot, bc_id, chat_id, text, delay)  # noqa: E731
    now = int(time.time())

    # ===== .photo / .geo — одноразовые ссылки с явным согласием получателя (только Plus) =====
    if name in ("photo", "geo"):
        kind = name
        command_label = ".photo" if kind == "photo" else ".geo"
        if not MINIAPP_URL.startswith("https://"):
            note(f"✕ Для {command_label} нужен публичный HTTPS-адрес Mini App. Настрой MINIAPP_URL.", 6.0)
            return

        recent = db.conn.execute(
            "SELECT COUNT(*) AS c FROM pk_share_links WHERE owner_id = ? AND created_at >= ?",
            (owner_id, now - 600),
        ).fetchone()
        if recent and int(recent["c"] or 0) >= 20:
            note("✕ Слишком много ссылок. Подожди немного и попробуй снова.", 5.0)
            return

        token = secrets.token_urlsafe(9)
        db.conn.execute(
            "INSERT INTO pk_share_links (token, owner_id, chat_id, kind, created_at, used_at) VALUES (?, ?, ?, ?, ?, 0)",
            (token, owner_id, chat_id, kind, now),
        )
        db.conn.execute("DELETE FROM pk_share_links WHERE created_at < ?", (now - 30 * 86400,))
        db.conn.commit()
        share_url = MINIAPP_URL.rstrip("/") + f"/{kind}/{token}"

        if kind == "photo":
            # Случайные фразы — ссылка ведёт на страницу Daruv, где получатель
            # заранее видит, что селфи будет отправлено создателю ссылки.
            share_lines = [
                ("Это не ты случайно? 😂 Хочу кое-что тебе показать… ", "Открыть фото-пранк"),
                ("Ахах, у меня для тебя кое-что есть 😭 ", "Посмотреть"),
                ("Неожиданный сюрприз от Daruv 👀 ", "Открыть"),
                ("Секунду, глянь одну штуку 😂 ", "Посмотреть фото-пранк"),
                ("Я такое впервые вижу 💀 ", "Открыть ссылку"),
                ("Держи маленький сюрприз 🤣 ", "Посмотреть"),
                ("Проверим одну забавную штуку? 😈 ", "Открыть фото"),
                ("У меня есть кое-что интересное для тебя 👀 ", "Перейти"),
                ("Только не удивляйся 😂 ", "Открыть сюрприз"),
                ("Готов(а) к маленькому пранку? 😅 ", "Посмотреть"),
            ]
            lead, link_label = random.choice(share_lines)
        else:
            # Короткие игровые фразы в чате; страница до системного запроса
            # прямо сообщает, что точная геопозиция уйдёт создателю ссылки.
            share_lines = [
                ("Это ты сейчас там? 👀 ", "Проверить"),
                ("Ты реально сейчас здесь? 😳 ", "Сверить место"),
                ("Погоди, это твоя геометка? 😂 ", "Посмотреть"),
                ("Кажется, я угадал, где ты 👀 ", "Проверить точку"),
                ("А ты точно в этом городе? 🤔 ", "Сверить"),
                ("Глянь, что покажет карта 📍 ", "Открыть"),
                ("Это место тебе знакомо? 😅 ", "Проверить"),
                ("У меня есть догадка насчёт твоего города 👀 ", "Посмотреть"),
                ("Сверим, где ты сейчас? 😂 ", "Сверить место"),
                ("Проверь, правильно ли определилась точка 📍 ", "Проверить"),
            ]
            lead, link_label = random.choice(share_lines)

        # Голый URL отдельной строкой: Telegram всегда авто-линкует такой текст
        # и делает его кликабельным, в отличие от текстовой HTML-ссылки (text_link),
        # которая не везде и не всегда подсвечивается/открывается одинаково
        # при отправке через business_connection_id.
        text = f"{html.escape(lead).rstrip()}\n{share_url}"
        try:
            await bot.send_message(
                chat_id=chat_id,
                business_connection_id=bc_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=False,  # показываем карточку-превью со своим брендом "daruv"
            )
        except Exception as exc:
            logger.warning("Не удалось отправить ссылку %s: %s", command_label, exc)
            note(f"✕ Не удалось отправить ссылку {command_label}. Проверь подключение Telegram Business.", 5.0)
        return

    # ===== .later / .remind =====
    if name in ("later", "remind"):
        parts = arg.split(maxsplit=1)
        secs, label = parse_duration(parts[0]) if parts else (0, "")
        if len(parts) < 2 or secs <= 0:
            note(f"○ Формат: <code>.{name} 10m Текст</code> (s, m, h, d)")
            return
        secs = min(secs, 30 * 86400)
        pending = db.conn.execute(
            "SELECT COUNT(*) AS c FROM pk_scheduled WHERE owner_id=?", (owner_id,)
        ).fetchone()["c"]
        if pending >= 25:
            note("✕ Слишком много отложенных (макс. 25).")
            return
        db.conn.execute(
            "INSERT INTO pk_scheduled (owner_id, chat_id, text, run_at, kind) VALUES (?,?,?,?,?)",
            (owner_id, chat_id, parts[1][:3500], now + secs, name),
        )
        db.conn.commit()
        note(
            f"✓ <b>{'Отправлю в чат' if name == 'later' else 'Напомню в ЛС бота'}</b> через {label}",
            3.0,
        )
        return

    # ===== .auto =====
    if name == "auto":
        low = arg.lower()
        if low in ("off", "выкл"):
            db.conn.execute("DELETE FROM pk_autoreply WHERE owner_id=?", (owner_id,))
            db.conn.commit()
            note("○ <b>Все автоответы удалены.</b>", 3.0)
            return
        if low in ("list", "список") or not arg:
            rows = db.conn.execute("SELECT keyword, reply FROM pk_autoreply WHERE owner_id=?", (owner_id,)).fetchall()
            if not rows:
                note("○ Формат: <code>.auto цена | 500₽, пиши в ЛС</code>", 5.0)
                return
            lines = "\n".join(f"• <code>{html.escape(r['keyword'])}</code> → {html.escape(r['reply'][:60])}" for r in rows)
            await _pk_dm(bot, owner_id, f"◈ <b>Твои автоответы</b>\n───────────────\n{lines}\n\n<i>Удалить: .auto del слово</i>")
            note("✓ Список отправлен в ЛС бота.", 2.5)
            return
        if low.startswith(("del ", "удалить ")):
            kw = arg.split(maxsplit=1)[1].strip().lower()
            db.conn.execute("DELETE FROM pk_autoreply WHERE owner_id=? AND keyword=?", (owner_id, kw))
            db.conn.commit()
            note("○ <b>Автоответ удалён.</b>", 3.0)
            return
        if "|" not in arg:
            note("○ Формат: <code>.auto слово | ответ</code>", 4.0)
            return
        kw, reply = (x.strip() for x in arg.split("|", 1))
        if not kw or not reply:
            note("○ Формат: <code>.auto слово | ответ</code>", 4.0)
            return
        cnt = db.conn.execute("SELECT COUNT(*) AS c FROM pk_autoreply WHERE owner_id=?", (owner_id,)).fetchone()["c"]
        if cnt >= 30:
            note("✕ Максимум 30 автоответов.")
            return
        db.conn.execute(
            "INSERT OR REPLACE INTO pk_autoreply (owner_id, keyword, reply) VALUES (?,?,?)",
            (owner_id, kw.lower()[:60], reply[:1000]),
        )
        db.conn.commit()
        note(f"✓ <b>Автоответ добавлен:</b> <code>{html.escape(kw[:60])}</code>", 3.0)
        return

    # ===== .greet =====
    if name == "greet":
        if arg.lower() in ("off", "выкл"):
            db.conn.execute("DELETE FROM pk_greet WHERE owner_id=?", (owner_id,))
            db.conn.commit()
            note("○ <b>Автоприветствие выключено.</b>", 3.0)
            return
        if not arg:
            note("○ Формат: <code>.greet Привет, {name}! Скоро отвечу</code>", 5.0)
            return
        db.conn.execute("INSERT OR REPLACE INTO pk_greet (owner_id, text) VALUES (?,?)", (owner_id, arg[:1000]))
        db.conn.execute("INSERT OR IGNORE INTO pk_greeted (owner_id, chat_id) VALUES (?,?)", (owner_id, chat_id))
        db.conn.commit()
        note("✓ <b>Автоприветствие включено</b> — для тех, кто напишет впервые.", 4.0)
        return

    # ===== .night =====
    if name == "night":
        if arg.lower() in ("off", "выкл"):
            db.conn.execute("DELETE FROM pk_night WHERE owner_id=?", (owner_id,))
            db.conn.commit()
            note("○ <b>Ночной режим выключен.</b>", 3.0)
            return
        m = re.match(r"^(\d{1,2})\s*-\s*(\d{1,2})(?:\s+([+-]\d{1,2}))?\s*(.*)$", arg, re.S)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 23:
            note("○ Формат: <code>.night 23-8 +3 Сплю, отвечу утром</code>", 5.0)
            return
        tz = max(-12, min(14, int(m.group(3)))) if m.group(3) else PACK_TZ_DEFAULT
        text = m.group(4).strip() or "Сейчас ночь, отвечу утром 🌙"
        db.conn.execute(
            "INSERT OR REPLACE INTO pk_night (owner_id, start_h, end_h, tz, text) VALUES (?,?,?,?,?)",
            (owner_id, int(m.group(1)), int(m.group(2)), tz, text[:500]),
        )
        db.conn.commit()
        note(f"✓ <b>Ночной режим:</b> {m.group(1)}:00–{m.group(2)}:00 (UTC{tz:+d})", 4.0)
        return

    # ===== .tpl =====
    if name == "tpl":
        parts = arg.split(maxsplit=2)
        sub = parts[0].lower() if parts else ""
        if sub in ("save", "add", "сохр") and len(parts) == 3:
            cnt = db.conn.execute("SELECT COUNT(*) AS c FROM pk_tpl WHERE owner_id=?", (owner_id,)).fetchone()["c"]
            if cnt >= 30:
                note("✕ Максимум 30 шаблонов.")
                return
            db.conn.execute(
                "INSERT OR REPLACE INTO pk_tpl (owner_id, name, text) VALUES (?,?,?)",
                (owner_id, parts[1].lower()[:30], parts[2][:3500]),
            )
            db.conn.commit()
            note(f"✓ <b>Шаблон сохранён:</b> <code>{html.escape(parts[1][:30])}</code>", 3.0)
            return
        if sub in ("del", "удалить") and len(parts) >= 2:
            db.conn.execute("DELETE FROM pk_tpl WHERE owner_id=? AND name=?", (owner_id, parts[1].lower()))
            db.conn.commit()
            note("○ <b>Шаблон удалён.</b>", 3.0)
            return
        if sub in ("list", "список") or not parts:
            rows = db.conn.execute("SELECT name, text FROM pk_tpl WHERE owner_id=?", (owner_id,)).fetchall()
            if not rows:
                note("○ Формат: <code>.tpl save цена Привет! Стоимость 500₽</code>", 5.0)
                return
            lines = "\n".join(f"• <code>.tpl {html.escape(r['name'])}</code> — {html.escape(r['text'][:50])}" for r in rows)
            await _pk_dm(bot, owner_id, f"◈ <b>Твои шаблоны</b>\n───────────────\n{lines}")
            note("✓ Список отправлен в ЛС бота.", 2.5)
            return
        row = db.conn.execute("SELECT text FROM pk_tpl WHERE owner_id=? AND name=?", (owner_id, sub)).fetchone()
        if not row:
            note(f"✕ Шаблон <code>{html.escape(sub[:30])}</code> не найден.")
            return
        await _pk_say(bot, bc_id, chat_id, html.escape(row["text"]))
        return

    # ===== .bday =====
    if name == "bday":
        if arg.lower() in ("off", "выкл"):
            db.conn.execute("DELETE FROM pk_bday WHERE owner_id=? AND chat_id=?", (owner_id, chat_id))
            db.conn.commit()
            note("○ <b>Поздравление отключено.</b>", 3.0)
            return
        parts = arg.split(maxsplit=1)
        m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})$", parts[0]) if parts else None
        if not m:
            note("○ Формат: <code>.bday 25.12 [текст, можно {name}]</code>", 5.0)
            return
        day, month = int(m.group(1)), int(m.group(2))
        try:
            datetime(2000, month, day)
        except ValueError:
            note("✕ Неверная дата.")
            return
        first = getattr(message.chat, "first_name", None) or peer_label
        db.conn.execute(
            "INSERT OR REPLACE INTO pk_bday (owner_id, chat_id, label, day, month, text, last_year) VALUES (?,?,?,?,?,?,0)",
            (owner_id, chat_id, first, day, month, (parts[1] if len(parts) > 1 else "")[:800]),
        )
        db.conn.commit()
        note(f"✓ <b>Поздравлю {day:02d}.{month:02d}</b> в 09:00 (UTC+3).", 4.0)
        return

    # ===== .tr =====
    if name == "tr":
        missing = _pk_have("deep_translator")
        if missing:
            note("✕ Не установлена библиотека <code>deep-translator</code>.", 5.0)
            return
        parts = arg.split(maxsplit=1)
        lang = ""
        rest = arg
        if parts and parts[0].lower() in _TR_LANGS:
            lang, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
        text = _pk_target_text(message, rest)
        if not text:
            note("○ Ответь на сообщение: <code>.tr en</code> или <code>.tr en текст</code>", 5.0)
            return
        if not lang:
            cyr = sum(1 for c in text if "а" <= c.lower() <= "я" or c.lower() == "ё")
            lang = "en" if cyr > len(text) / 3 else "ru"
        from deep_translator import GoogleTranslator
        target = "zh-CN" if lang == "zh" else lang
        result = await asyncio.to_thread(lambda: GoogleTranslator(source="auto", target=target).translate(text[:2000]))
        await _pk_say(
            bot, bc_id, chat_id, f"◇ <i>{lang.upper()}</i>\n{html.escape(result or '')}",
            reply_to=message.reply_to_message.message_id if message.reply_to_message else None,
        )
        return

    # ===== .tts =====
    if name == "tts":
        if _pk_have("gtts"):
            note("✕ Не установлена библиотека <code>gTTS</code>.", 5.0)
            return
        parts = arg.split(maxsplit=1)
        lang = ""
        rest = arg
        if parts and parts[0].lower() in ("ru", "en", "de", "fr", "es", "it", "uk", "pl", "tr", "pt"):
            lang, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
        text = _pk_target_text(message, rest)[:500]
        if not text:
            note("○ Формат: <code>.tts Привет!</code> или ответом на сообщение", 4.0)
            return
        if not lang:
            lang = "ru" if re.search(r"[а-яё]", text.lower()) else "en"
        from gtts import gTTS

        def _make_mp3() -> bytes:
            from io import BytesIO
            buf = BytesIO()
            gTTS(text=text, lang=lang).write_to_fp(buf)
            return buf.getvalue()

        mp3 = await asyncio.to_thread(_make_mp3)
        ogg = None
        if _pk_ffmpeg():
            def _to_ogg() -> Optional[bytes]:
                p = subprocess.run(
                    ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-c:a", "libopus", "-b:a", "48k", "-f", "ogg", "pipe:1"],
                    input=mp3, capture_output=True, timeout=60,
                )
                return p.stdout if p.returncode == 0 and p.stdout else None
            with suppress(Exception):
                ogg = await asyncio.to_thread(_to_ogg)
        from aiogram.types import BufferedInputFile
        if ogg:
            await bot.send_voice(chat_id=chat_id, voice=BufferedInputFile(ogg, "voice.ogg"), business_connection_id=bc_id)
        else:
            await bot.send_audio(chat_id=chat_id, audio=BufferedInputFile(mp3, "voice.mp3"), business_connection_id=bc_id)
        return

    # ===== .stt =====
    if name == "stt":
        rep = message.reply_to_message
        media = (rep.voice or rep.audio or rep.video_note) if rep else None
        if not media:
            note("○ Ответь командой <code>.stt</code> на голосовое или кружок.", 4.0)
            return
        if _pk_have("speech_recognition") or not _pk_ffmpeg():
            note("✕ Для <code>.stt</code> нужны <code>SpeechRecognition</code> и <code>ffmpeg</code> на сервере.", 6.0)
            return
        if (getattr(media, "duration", 0) or 0) > 75:
            note("✕ Слишком длинное (макс. ~1 минута).")
            return
        from io import BytesIO
        buf = BytesIO()
        await bot.download(media.file_id, destination=buf)

        def _recognize() -> str:
            import speech_recognition as sr
            p = subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "wav", "-ar", "16000", "-ac", "1", "pipe:1"],
                input=buf.getvalue(), capture_output=True, timeout=60,
            )
            if p.returncode != 0:
                raise RuntimeError("ffmpeg не смог прочитать файл")
            rec = sr.Recognizer()
            with sr.AudioFile(BytesIO(p.stdout)) as src:
                audio = rec.record(src)
            for lng in ("ru-RU", "en-US"):
                with suppress(sr.UnknownValueError):
                    return rec.recognize_google(audio, language=lng)
            return ""

        text = await asyncio.to_thread(_recognize)
        await _pk_say(
            bot, bc_id, chat_id,
            f"◇ <i>{html.escape(text)}</i>" if text else "○ Не удалось разобрать речь.",
            reply_to=rep.message_id,
        )
        return

    # ===== .calc =====
    if name == "calc":
        if not arg:
            note("○ Формат: <code>.calc 2+2*2</code> · sqrt, sin, pi, ^", 4.0)
            return
        try:
            res = safe_calc(arg)
        except ZeroDivisionError:
            note("✕ Деление на ноль.")
            return
        except (ValueError, SyntaxError, OverflowError, TypeError):
            note("✕ Не удалось посчитать выражение.")
            return
        await _pk_say(bot, bc_id, chat_id, f"<code>{html.escape(arg)}</code> = <b>{html.escape(res)}</b>")
        return

    # ===== .qr =====
    if name == "qr":
        if _pk_have("qrcode", "PIL"):
            note("✕ Не установлена библиотека <code>qrcode</code>.", 5.0)
            return
        text = _pk_target_text(message, arg)[:500]
        if not text:
            note("○ Формат: <code>.qr https://daruv.app</code>", 4.0)
            return
        import qrcode
        from io import BytesIO
        from aiogram.types import BufferedInputFile

        def _qr() -> bytes:
            img = qrcode.make(text)
            buf = BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        png = await asyncio.to_thread(_qr)
        await bot.send_photo(chat_id=chat_id, photo=BufferedInputFile(png, "qr.png"), business_connection_id=bc_id)
        return

    # ===== .watch =====
    if name == "watch":
        on = db.conn.execute("SELECT 1 FROM pk_watch WHERE owner_id=? AND chat_id=?", (owner_id, chat_id)).fetchone()
        if on:
            db.conn.execute("DELETE FROM pk_watch WHERE owner_id=? AND chat_id=?", (owner_id, chat_id))
            note("○ <b>Уведомления выключены.</b>", 3.0)
        else:
            db.conn.execute("INSERT OR IGNORE INTO pk_watch (owner_id, chat_id) VALUES (?,?)", (owner_id, chat_id))
            note(f"✓ <b>Слежу за {html.escape(peer_label)}</b> — каждое сообщение придёт в ЛС бота.", 4.0)
        db.conn.commit()
        return

    # ===== .nick =====
    if name == "nick":
        rows = db.conn.execute(
            "SELECT username, name, seen_at FROM pk_names WHERE owner_id=? AND chat_id=? ORDER BY id", (owner_id, chat_id)
        ).fetchall()
        if not rows:
            note("○ Пока нет данных — собеседник ещё не писал.", 4.0)
            return
        lines = [
            f"• {datetime.utcfromtimestamp(r['seen_at'] + PACK_TZ_DEFAULT * 3600).strftime('%d.%m.%Y')} · "
            f"{html.escape(r['name'] or '—')}" + (f" · @{html.escape(r['username'])}" if r["username"] else "")
            for r in rows[-15:]
        ]
        extra = "" if len(rows) > 1 else "\n\n<i>Смен пока не замечено — слежу с первого сообщения.</i>"
        await _pk_dm(bot, owner_id, f"◈ <b>История имён · {html.escape(peer_label)}</b>\n───────────────\n" + "\n".join(lines) + extra)
        note("✓ История отправлена в ЛС бота.", 2.5)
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
            note("○ Для этого чата пока нечего выгружать.", 4.0)
            return
        fmt = lambda ts: datetime.utcfromtimestamp(ts + PACK_TZ_DEFAULT * 3600).strftime("%d.%m.%Y %H:%M")  # noqa: E731
        out = [f"Daruv · экспорт чата с {peer_label}", f"Сформировано: {fmt(now)} (UTC+3)", "", "=== Сообщения собеседника (последние 14 дней) ==="]
        out += [f"[{fmt(r['created_at'])}] {r['sender_name']}: {r['text_content'] or '[' + r['content_type'] + ']'}" for r in cached]
        out += ["", "=== Удалённые сообщения ==="]
        out += [f"[{fmt(r['deleted_at'])}] {r['peer_name']}: {r['text_content'] or '[' + r['content_type'] + ']'}" for r in deleted]
        from aiogram.types import BufferedInputFile
        await bot.send_document(
            owner_id, BufferedInputFile("\n".join(out).encode("utf-8"), f"daruv_export_{chat_id}.txt"),
            caption="◈ Экспорт чата",
        )
        note("✓ Файл отправлен в ЛС бота.", 2.5)
        return

    # ===== .stats =====
    if name == "stats":
        rows = db.conn.execute(
            "SELECT day, hour, mine, cnt FROM pk_stats WHERE owner_id=? AND chat_id=?", (owner_id, chat_id)
        ).fetchall()
        if not rows:
            note("○ Статистика начнёт копиться с новых сообщений.", 4.0)
            return
        mine = sum(r["cnt"] for r in rows if r["mine"])
        peer = sum(r["cnt"] for r in rows if not r["mine"])
        hours = [0] * 24
        days: dict[str, int] = {}
        for r in rows:
            hours[r["hour"]] += r["cnt"]
            days[r["day"]] = days.get(r["day"], 0) + r["cnt"]
        peak = max(range(24), key=lambda h: hours[h])
        top = max(hours) or 1
        bars = "".join("▁▂▃▄▅▆▇█"[min(7, int(hours[h] / top * 7))] if hours[h] else "·" for h in range(24))
        last_days = "\n".join(f"• {d[8:]}.{d[5:7]} — {days[d]}" for d in sorted(days)[-5:])
        total = mine + peer
        await _pk_dm(
            bot, owner_id,
            f"◈ <b>Статистика · {html.escape(peer_label)}</b>\n───────────────\n"
            f"○ Всего: <b>{total}</b> (ты: {mine} · он(а): {peer})\n"
            f"○ Доля твоих: <b>{round(mine / total * 100)}%</b>\n"
            f"○ Пик активности: <b>{peak:02d}:00</b>\n\n"
            f"<code>{bars}</code>\n<code>0         12        23</code>\n\n"
            f"<b>Последние дни</b>\n{last_days}",
        )
        note("✓ Статистика отправлена в ЛС бота.", 2.5)
        return

    # ===== .font =====
    if name == "font":
        parts = arg.split(maxsplit=1)
        style = parts[0].lower() if parts else ""
        if style not in FONT_NAMES:
            sample = "\n".join(f"<code>{s}</code> — {html.escape(stylize_text(s, 'Daruv 2026'))}" for s in FONT_NAMES)
            note(f"◇ <b>Шрифты</b>\n{sample}\n\n<code>.font gothic Привет</code>\n<i>Работает с латиницей и цифрами.</i>", 10.0)
            return
        text = _pk_target_text(message, parts[1] if len(parts) > 1 else "")
        if not text:
            note("○ Формат: <code>.font gothic Daruv</code>", 4.0)
            return
        await _pk_say(bot, bc_id, chat_id, html.escape(stylize_text(style, text[:1000])))
        return

    # ===== .quote =====
    if name == "quote":
        rep = message.reply_to_message
        text = ((rep.text or rep.caption or "") if rep else arg).strip()
        if not text:
            note("○ Ответь командой <code>.quote</code> на сообщение с текстом.", 4.0)
            return
        author = ""
        if rep and rep.from_user:
            author = rep.from_user.full_name or rep.from_user.username or ""
        author = author or peer_label
        png = await asyncio.to_thread(render_quote_png, text, author)
        if png:
            from aiogram.types import BufferedInputFile
            await bot.send_photo(chat_id=chat_id, photo=BufferedInputFile(png, "quote.png"), business_connection_id=bc_id)
        else:  # нет Pillow/шрифта — красивый текстовый вариант
            await _pk_say(bot, bc_id, chat_id, f"❝ <i>{html.escape(text[:800])}</i> ❞\n— <b>{html.escape(author)}</b>")
        return

    # ===== .haha / .troll =====
    if name in ("haha", "troll"):
        if not _pk_cooldown((name, owner_id, chat_id), 20.0):
            note("○ Подожди пару секунд перед повтором.", 3.0)
            return
        effect = (
            run_haha_effect(
                bot, bc_id, chat_id, owner_id,
                message.reply_to_message.message_id if message.reply_to_message else None,
            )
            if name == "haha"
            else run_troll_effect(bot, bc_id, chat_id)
        )
        _register_fx_task(owner_id, chat_id, effect)
        return

    # ===== .timer =====
    if name == "timer":
        parts = arg.split(maxsplit=1)
        secs, _ = parse_duration(parts[0]) if parts else (0, "")
        if secs <= 0 or secs > 3600:
            note("○ Формат: <code>.timer 90s [подпись]</code> (до 1 часа)", 4.0)
            return
        _register_fx_task(owner_id, chat_id, run_timer_effect(bot, bc_id, chat_id, secs, parts[1] if len(parts) > 1 else ""))
        return


# Медиа, которые уже начали сохраняться / сохранены.
# Общий ключ нужен, чтобы ранний захват и сохранение из reply не дублировали файл.
VAULTY_MEDIA_SAVED: dict[tuple, float] = {}


def _get_business_media(message: Optional[Message]) -> tuple[str, Optional[str]]:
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
    business_connection_id: Optional[str] = None,
) -> None:
    """Скачивает и заново загружает медиа сразу при получении или из reply.

    Это повторяет важную часть подхода Vaulty: не полагаться на флаг таймера,
    а забирать файл, пока Telegram ещё отдаёт его в Business update.
    """
    ctype, file_id = _get_business_media(source)
    supported = {
        "photo", "video", "video_note", "voice", "audio",
        "document", "sticker", "animation",
    }
    if ctype not in supported or not file_id:
        return

    key = (
        business_connection_id or source.business_connection_id,
        source.chat.id,
        source.message_id,
    )
    now = time.time()
    for old_key in [k for k, ts in VAULTY_MEDIA_SAVED.items() if now - ts > 3600]:
        VAULTY_MEDIA_SAVED.pop(old_key, None)
    if key in VAULTY_MEDIA_SAVED:
        return
    # Ставим блокировку до первого await, чтобы параллельный reply не создал дубль.
    VAULTY_MEDIA_SAVED[key] = now

    from io import BytesIO
    from aiogram.types import BufferedInputFile

    labels = {
        "photo": "фото", "video": "видео", "video_note": "кружок",
        "voice": "голосовое", "audio": "аудио", "document": "документ",
        "sticker": "стикер", "animation": "GIF",
    }
    extensions = {
        "photo": "jpg", "video": "mp4", "video_note": "mp4",
        "voice": "ogg", "audio": "mp3", "document": "bin",
        "sticker": "webp", "animation": "mp4",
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

    original_name = None
    if source.document and source.document.file_name:
        original_name = source.document.file_name
    elif source.audio and source.audio.file_name:
        original_name = source.audio.file_name
    filename = original_name or f"daruv_{ctype}.{extensions.get(ctype, 'bin')}"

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
        # Сначала пробуем именно схему Vaulty: скачать в память и загрузить копию.
        buffer = BytesIO()
        await bot.download(file_id, destination=buffer)
        data = buffer.getvalue()
        if not data:
            raise RuntimeError("Telegram вернул пустой файл при скачивании")

        try:
            await send_media(BufferedInputFile(data, filename=filename))
        except Exception as upload_error:
            # Фолбэк: повторная отправка по file_id, если Telegram отклонил повторную загрузку.
            logger.warning(
                "Повторная загрузка медиа не прошла, пробую file_id (тип=%s, msg=%s): %s",
                ctype, source.message_id, upload_error,
            )
            await send_media(file_id)
    except Exception:
        # Последний фолбэк — отправка file_id без скачивания.
        try:
            await send_media(file_id)
        except Exception:
            VAULTY_MEDIA_SAVED.pop(key, None)
            logger.exception(
                "Не удалось сохранить входящее медиа (chat_id=%s, message_id=%s, type=%s)",
                source.chat.id, source.message_id, ctype,
            )


async def auto_save_replied_media(
    bot: Bot, message: Message, owner_id: int, peer_label: str
) -> None:
    """Резервный захват медиа из reply владельца, если оно не было сохранено раньше."""
    rep = message.reply_to_message
    if rep is None:
        return
    await _capture_business_media_early(
        bot,
        rep,
        owner_id,
        peer_label,
        from_reply=True,
        business_connection_id=message.business_connection_id,
    )


# ============================================================================
# СКАЧИВАНИЕ: TikTok · Instagram · YouTube · Pinterest
# ============================================================================

DL_ALIASES: dict[str, str] = {
    ".dl": "any", ".скачать": "any",
    ".tt": "tiktok", ".тт": "tiktok", ".тикток": "tiktok",
    ".ig": "instagram", ".инста": "instagram",
    ".yt": "youtube", ".ютуб": "youtube",
    ".pin": "pinterest", ".пин": "pinterest",
}
DL_DOMAINS: dict[str, tuple[str, ...]] = {
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "youtube": ("youtube.com", "youtu.be"),
    "pinterest": ("pinterest.com", "pin.it", "pinterest.ru"),
}
DL_FREE_PER_DAY: int = 5                 # лимит без Plus (с Plus — безлимит)
DL_MAX_BYTES: int = 49 * 1024 * 1024     # боты могут отправлять файлы до 50 МБ
DL_SLOTS = asyncio.Semaphore(3)          # не больше 3 загрузок одновременно
DL_BUSY: set[int] = set()
# Необязательно: файл cookies.txt (Instagram и YouTube иногда требуют вход)
DL_COOKIES: str = os.getenv("YTDLP_COOKIES", "").strip()
_DL_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"


def dl_detect(url: str) -> Optional[str]:
    """Возвращает сервис по ссылке. Разрешены только 4 известных сайта."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.port not in (None, 80, 443):
            return None
    except ValueError:
        return None
    for service, domains in DL_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return service
    if re.fullmatch(r"(?:[a-z]{2}\.)?(?:www\.)?pinterest\.(?:co\.uk|de|fr|es|it|ca|co|at|ch)", host):
        return "pinterest"
    return None


def _dl_check_public(url: str) -> None:
    """Не даём скачивать ничего из локальной сети сервера."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("bad url")
    for info in socket.getaddrinfo(parsed.hostname, None):
        if not ipaddress.ip_address(info[4][0]).is_global:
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
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        if re.search(rf"""(?:property|name)=["']{re.escape(prop)}["']""", tag, re.I):
            m = re.search(r"""content=["']([^"']+)["']""", tag, re.I)
            if m:
                return html.unescape(m.group(1))
    return ""


def _dl_save_images(urls: list[str], folder: str) -> list[tuple[str, str]]:
    files: list[tuple[str, str]] = []
    for i, link in enumerate(urls[:10]):
        try:
            data, ctype = _dl_fetch(link, 10 * 1024 * 1024)
        except Exception:
            continue
        if not ctype.startswith("image/"):
            continue
        path = os.path.join(folder, f"photo{i}.{'png' if 'png' in ctype else 'jpg'}")
        with open(path, "wb") as fh:
            fh.write(data)
        files.append(("photo", path))
    return files


def _dl_photo_fallback(url: str, service: str, folder: str) -> list[tuple[str, str]]:
    """Для фото-постов, которые yt-dlp не умеет скачивать."""
    if service == "tiktok":  # фото-карусели TikTok берём через открытый сервис tikwm.com
        try:
            raw, _ = _dl_fetch("https://www.tikwm.com/api/?" + urlencode({"url": url}), 2_000_000)
            images = (json.loads(raw).get("data") or {}).get("images") or []
            files = _dl_save_images(images, folder)
            if files:
                return files
        except Exception:
            pass
    if service == "youtube":
        return []
    raw, _ = _dl_fetch(url, 5_000_000)
    page = raw.decode("utf-8", "ignore")
    video = _dl_og(page, "og:video:secure_url") or _dl_og(page, "og:video")
    if video.split("?")[0].endswith(".mp4"):
        data, _ = _dl_fetch(video, DL_MAX_BYTES)
        path = os.path.join(folder, "video.mp4")
        with open(path, "wb") as fh:
            fh.write(data)
        return [("video", path)]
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
    try:
        import yt_dlp

        has_ffmpeg = bool(_pk_ffmpeg())
        single = "b[ext=mp4][height<=720]/b[ext=mp4]/b"
        opts: dict[str, Any] = {
            "outtmpl": os.path.join(folder, "%(id).40s.%(ext)s"),
            "format": ("bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/" + single) if has_ffmpeg else single,
            "merge_output_format": "mp4",
            "noplaylist": True, "playlist_items": "1-5",
            "max_filesize": DL_MAX_BYTES,
            "quiet": True, "no_warnings": True, "noprogress": True,
            "socket_timeout": 20, "retries": 2,
            "match_filter": lambda info, *, incomplete=False: (
                "слишком длинное видео" if (info.get("duration") or 0) > 900 or info.get("is_live") else None
            ),
        }
        if DL_COOKIES and os.path.isfile(DL_COOKIES):
            opts["cookiefile"] = DL_COOKIES
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        logger.info("yt-dlp (%s): %s", service, exc)

    files: list[tuple[str, str]] = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        ext = name.rsplit(".", 1)[-1].lower()
        if ext not in ("mp4", "mov", "webm", "jpg", "jpeg", "png"):
            continue
        if re.search(r"\.f\d+\.", name):  # несклеенные дорожки
            continue
        if os.path.getsize(path) > DL_MAX_BYTES:
            too_big = True
            continue
        files.append(("photo" if ext in ("jpg", "jpeg", "png") else "video", path))
    if files:
        return files[:5]
    if too_big:
        raise ValueError("too big")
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
    bot: Bot, owner_id: int, chat_id: int, bc_id: Optional[str], cmd: str, arg: str, reply_text: str = ""
) -> None:
    """Одна логика для подключённых чатов (bc_id) и лички бота (bc_id=None)."""
    extra: dict[str, Any] = {"business_connection_id": bc_id} if bc_id else {}

    async def notice(text: str, delay: float = 6.0) -> None:
        if bc_id:
            asyncio.create_task(send_temp_business_notice(bot, bc_id, chat_id, text, delay=delay))
        else:
            await bot.send_message(chat_id, text)

    match = re.search(r"https?://\S+", arg) or re.search(r"https?://\S+", reply_text or "")
    if not match:
        await notice(f"○ Формат: <code>{html.escape(cmd)} ссылка</code>\n<i>TikTok · Instagram · YouTube · Pinterest</i>")
        return
    url = match.group(0).rstrip(").,]»\"'")
    service = dl_detect(url)
    if not service:
        await notice("✕ Поддерживаются только TikTok, Instagram, YouTube и Pinterest.")
        return
    wanted = DL_ALIASES[cmd]
    if wanted != "any" and wanted != service:
        await notice("✕ Ссылка с другого сайта. Используй <code>.dl ссылка</code>.")
        return
    plus = db.has_plus(owner_id)
    if not plus and dl_used_today(owner_id) >= DL_FREE_PER_DAY:
        await notice(f"✦ Бесплатные загрузки на сегодня закончились ({DL_FREE_PER_DAY}).\nС <b>Plus</b> — без лимита.")
        await send_upsell(bot, owner_id, "limit", "Скачивание без дневного лимита")
        return
    if owner_id in DL_BUSY:
        await notice("○ Подожди, предыдущая загрузка ещё идёт.")
        return

    DL_BUSY.add(owner_id)
    status: Optional[Message] = None
    try:
        with suppress(Exception):
            status = await bot.send_message(chat_id=chat_id, text="⏳ <i>Скачиваю…</i>", **extra)
        async with DL_SLOTS:
            with tempfile.TemporaryDirectory(prefix="daruv_dl_") as folder:
                files = await asyncio.wait_for(asyncio.to_thread(_dl_run, url, service, folder), timeout=180)
                if not files:
                    raise LookupError("nothing")
                caption = f"◈ via @{BOT_USERNAME}"
                for index, (kind, path) in enumerate(files):
                    kwargs: dict[str, Any] = {"chat_id": chat_id, "caption": caption if index == 0 else None, **extra}
                    if kind == "video":
                        await bot.send_video(video=FSInputFile(path), supports_streaming=True, request_timeout=180, **kwargs)
                    else:
                        await bot.send_photo(photo=FSInputFile(path), request_timeout=60, **kwargs)
        if not plus:
            dl_count(owner_id)
    except ValueError as exc:
        reason = "✕ Файл больше 50 МБ — Telegram не даёт боту его отправить." if "too big" in str(exc) else "✕ Не удалось открыть ссылку."
        await notice(reason)
    except Exception as exc:
        logger.info("Скачивание не удалось (%s): %s", service, exc)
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


@router.message(
    StateFilter(None), F.chat.type == "private",
    F.text.regexp(r"(?i)^\.(dl|скачать|tt|тт|тикток|ig|инста|yt|ютуб|pin|пин)(\s|$)"),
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
        parts[1] if len(parts) > 1 else "", (rep.text or "") if rep else "",
    )


# ============================================================================
# РОМАНТИКА, ПРИКОЛЫ, АНИМАЦИИ И СПАМ
# ============================================================================

LOL_FREE_CMDS: dict[str, str] = {
    ".confess": "confess", ".признание": "confess",
    ".why": "why", ".почему": "why",
    ".compliment": "compliment", ".комплимент": "compliment",
    ".hug": "hug", ".обнять": "hug",
    ".kiss": "kiss", ".поцелуй": "kiss",
    ".miss": "miss", ".скучаю": "miss",
    ".morning": "morning", ".утро": "morning",
    ".sleep": "sleep", ".споки": "sleep",
    ".sorry": "sorry", ".прости": "sorry",
    ".meet": "meet", ".свидание": "meet",
    ".iq": "iq", ".айкью": "iq",
    ".lie": "lie", ".детектор": "lie",
    ".who": "who", ".кто": "who",
    ".cat": "cat", ".котик": "cat",
    # новогодние
    ".snow": "snow", ".снег": "snow",
    ".tree": "tree", ".ёлка": "tree", ".елка": "tree",
    ".gift": "gift", ".подарок": "gift",
    ".ny": "ny", ".нг": "ny",
    # жёсткие анимации
    ".ufo": "ufo", ".нло": "ufo",
    ".shark": "shark", ".акула": "shark",
    ".tornado": "tornado", ".торнадо": "tornado",
    ".disco": "disco", ".диско": "disco",
}
LOL_PLUS_CMDS: dict[str, str] = {
    ".ask": "ask", ".встречаться": "ask",
    ".letter": "letter", ".письмо": "letter",
    ".bouquet": "bouquet", ".букет": "bouquet",
    ".fireworks": "fireworks", ".салют": "fireworks",
    ".hearts": "hearts", ".сердца": "hearts",
    ".meter": "meter", ".лавметр": "meter",
    ".wave": "wave", ".волна": "wave",
    ".explode": "explode", ".взрыв": "explode",
    ".lovespam": "lovespam", ".люблю": "lovespam",
    ".wake": "wake", ".буди": "wake",
    ".ladder": "ladder", ".лесенка": "ladder",
    ".espam": "espam", ".эмоспам": "espam",
    ".present": "present", ".сюрприз": "present",
    ".xmas": "xmas", ".праздник": "xmas",
    ".santa": "santa", ".дедмороз": "santa",
    ".blizzard": "blizzard", ".метель": "blizzard",
    ".nyspam": "nyspam", ".поздрав": "nyspam",
}

_WHY_LINES = [
    "ты смеёшься так, что я тоже начинаю улыбаться", "с тобой даже молчать не скучно",
    "ты помнишь мелочи, о которых я уже забыл(а)", "твоё «доброе утро» чинит весь день",
    "ты настоящая(-ий), без масок", "рядом с тобой я спокоен(-йна)",
    "ты умеешь поддержать одним сообщением", "у тебя самая красивая улыбка",
    "с тобой хочется строить планы", "ты — это ты, и этого достаточно",
]
_COMPLIMENTS = [
    "Ты сегодня выглядишь как повод улыбнуться ✨", "С тобой любой день на 100% лучше 💗",
    "Твоей харизме нужен отдельный паспорт 😎", "Ты — мой любимый звук уведомления 🔔",
    "Если бы милота была спортом, ты бы взял(а) золото 🥇", "Ты красивее, чем закат без фильтров 🌅",
]
_WHO_LINES = [
    "первым напишет «скучаю»", "дольше собирается", "съест последний кусок пиццы",
    "уснёт во время фильма", "первым обидится и первым простит", "потеряется с картой в руках",
    "будет отвечать «5 минут» целый час", "ревнует сильнее",
]


# ============================================================================
# НОВЫЙ ГОД И «ЖЁСТКИЕ» АНИМАЦИИ
# ============================================================================

def _ny_tree(level: int, lights: bool = False, gifts: bool = False) -> str:
    W = _BLANK
    rows = ["✨" + W * 3 + "⭐️" + W * 3 + "✨"]  # первая строка не должна начинаться с пробела
    for i in range(min(level, 5)):
        w = (1, 3, 5, 7, 9)[i]
        cells = "".join(
            random.choice(("🔴", "🟡", "🔵", "🟣", "🟢", "🟢", "🟢")) if (lights and w > 1) else "🟢"
            for _ in range(w)
        )
        rows.append(W * ((9 - w) // 2) + cells)
    if level >= 5:
        rows.append(W * 4 + "🟫")
    if gifts:
        rows.append(W * 2 + "🎁" + W + "🎁" + W + "🎁")
    return "\n".join(rows)


def _ny_snowfall(count: int, cols: int = 8, rows_n: int = 5) -> list[str]:
    frames = []
    active = random.sample(range(cols), min(cols, 6))
    start = {c: random.randrange(rows_n) for c in active}
    sym = {c: random.choice(("❄️", "❄️", "✨")) for c in active}
    for k in range(count):
        grid = [[_BLANK] * cols for _ in range(rows_n)]
        for c in active:
            grid[(start[c] + k) % rows_n][c] = sym[c]
        frames.append("☁️" * cols + "\n" + "\n".join("".join(r) for r in grid) + "\n" + "⬜" * cols)
    return frames


def _ny_blizzard(count: int, cols: int = 9, rows_n: int = 6) -> list[str]:
    frames = []
    for k in range(count):
        grid = [[_BLANK] * cols for _ in range(rows_n)]
        for _ in range(min(30, 6 + k * 2)):
            grid[random.randrange(rows_n)][random.randrange(cols)] = random.choice(("❄️", "❄️", "💨"))
        pile = "⬜" * cols
        frames.append("🌬 <b>МЕТЕЛЬ</b>\n" + "\n".join("".join(r) for r in grid) + "\n" + pile)
    return frames


def _ny_frames(key: str, arg: str, peer: str) -> Optional[tuple[list[str], float]]:
    """Новогодние и «жёсткие» анимации. None — ключ не отсюда."""
    W = _BLANK
    safe = html.escape(arg.strip()[:200])
    to = f", {safe}" if safe else ""

    if key == "snow":
        return _ny_snowfall(10) + ["☃️ <b>Снег пошёл</b>\n<i>Самое время за мандаринами 🍊</i>"], 0.6

    if key == "tree":
        frames = [_ny_tree(level) for level in range(6)]
        frames += [_ny_tree(5, lights=True) for _ in range(4)]
        frames.append(_ny_tree(5, True, True) + f"\n\n🎄 <b>С Новым годом{to}!</b> 🎉")
        return frames, 0.7

    if key == "gift":
        prizes = [
            "🧸 Плюшевый мишка", "🍊 Ящик мандаринов", "☕️ Кофе от судьбы", "😴 Лишний час сна",
            "🤗 Обнимашка по первому требованию", "🍰 Тортик, который не толстит",
            "🛋 День без дел", "🎮 Хорошее настроение на весь год", "💸 Вечный запас денег (в мечтах)",
        ]
        return [
            "🎁", "🎁 ✨", "🎁 <i>что там внутри?</i>", "📦 <i>трясу…</i>", "📦💥", "🎀", "✨🎁✨",
            f"🎁 <b>Твой подарок{to}:</b>\n{random.choice(prizes)}",
        ], 0.75

    if key == "ny":
        now = _pk_local_now()
        if now.month == 1 and now.day <= 20:
            return ["🥂", "🎆", f"🎉 <b>С Новым {now.year} годом!</b> 🥂"], 0.9
        target = datetime(now.year + 1, 1, 1)
        start = datetime(now.year, 1, 1)
        pct = (now - start).total_seconds() / (target - start).total_seconds() * 100
        left = target - now
        days, hours, mins = left.days, left.seconds // 3600, left.seconds % 3600 // 60
        head = f"🎄 <b>До Нового {target.year} года</b>"
        frames = ["🕛", "🎄 <i>считаю…</i>"]
        frames += [f"{head}\n{_bar(pct * p, 14)} {pct * p:.0f}%" for p in (0.3, 0.6, 0.9, 1.0)]
        frames.append(f"{head}\n{_bar(pct, 14)} {pct:.0f}%\n\n⏳ <b>{days} дн. {hours} ч. {mins} мин.</b>\n<i>Загадывай желание ✨</i>")
        return frames, 0.7

    if key == "ufo":
        def scene(pos: int, beam: bool, cow: Optional[int]) -> str:
            rows = ["👽 <b>ТРЕВОГА · НЛО</b>", W * pos + "🛸" + W * (8 - pos)]
            for r in (1, 2):
                cells = [W] * 9
                if beam:
                    cells[4] = "✨"
                if cow is not None and cow == 3 - r:
                    cells[4] = "🐄"
                rows.append("".join(cells))
            ground = ["🌱"] * 9
            if cow == 0:
                ground[4] = "🐄"
            rows.append("".join(ground))
            return "\n".join(rows)

        frames = [scene(p, False, 0) for p in range(5)]
        frames += [scene(4, True, 0), scene(4, True, 1), scene(4, True, 2), scene(4, True, None), scene(4, False, None)]
        frames += [scene(p, False, None) for p in range(5, 9)]
        frames.append("🛸💨 <b>Корова похищена</b>\n<i>Инопланетяне оценили молоко 🥛</i>")
        return frames, 0.6

    if key == "shark":
        def scene(under: dict[int, str], surf: dict[int, str]) -> str:
            top = ["🌊"] * 9
            low = ["🌊"] * 9
            for c, e in surf.items():
                top[c] = e
            for c, e in under.items():
                low[c] = e
            return "☀️\n" + "".join(top) + "\n" + "".join(low) + "\n" + "🌊" * 9

        frames = []
        for sx in range(6):
            under = {sx: "🦈"}
            if sx:
                under[sx - 1] = "🫧"
            frames.append(scene(under, {6: "🏊", 7: "🛟"}))
        frames += [
            scene({6: "🦈", 5: "🫧"}, {6: "😱", 7: "🛟"}),
            scene({7: "🦈"}, {6: "😱", 7: "💥"}),
            scene({7: "🦈", 8: "🛟"}, {6: "😅"}),
            scene({8: "🦈"}, {6: "🏊"}),
            "🦈🛟 <b>Акула украла круг</b>\n<i>Пловец цел, круг не вернуть 😅</i>",
        ]
        return frames, 0.6

    if key == "tornado":
        objs = [(1, "🏠"), (3, "🌳"), (5, "🚗"), (7, "🐄")]

        def scene(c: int) -> str:
            sky, air, mid, ground = ["☁️"] * 9, [W] * 9, [W] * 9, ["🟫"] * 9
            for oc, e in objs:
                d = oc - c
                if d < -1:
                    continue
                (sky if d == 0 else air if abs(d) == 1 else mid)[oc] = e
            if 0 <= c <= 8:
                air[c] = mid[c] = "🌪"
            return "🌪 <b>ТОРНАДО</b>\n" + "".join(sky) + "\n" + "".join(air) + "\n" + "".join(mid) + "\n" + "".join(ground)

        frames = [scene(c) for c in range(-1, 10)]
        frames.append("🌪 <b>Торнадо ушёл</b>\n<i>Корова в космосе, дом в Канзасе 🐄</i>")
        return frames, 0.6

    if key == "disco":
        squares = "🟥🟧🟨🟩🟦🟪"
        frames = []
        for _ in range(12):
            body = "\n".join("".join(random.choice(squares) for _ in range(7)) for _ in range(3))
            frames.append(f"🪩 <b>DISCO</b>\n{body}")
        frames.append("🪩🕺💃🪩\n<b>Вечеринка началась!</b>")
        return frames, 0.6

    if key == "xmas":
        frames = _ny_snowfall(3)
        frames += [_ny_tree(level) for level in range(6)]
        frames += [_ny_tree(5, lights=True) for _ in range(3)]
        frames += ["🎆 🎇 🎆\n" + _ny_tree(5, True, True), "🎇 🎆 🎇\n" + _ny_tree(5, True, True)]
        frames.append(
            _ny_tree(5, True, True)
            + f"\n\n🎆 <b>С Новым годом{to}!</b> 🎆\n<i>Пусть всё задуманное сбудется ✨</i>"
        )
        return frames, 0.7

    if key == "santa":
        body = safe or "С Новым годом! Пусть исполнится всё, что ты загадал(а)"
        frames = []
        for p in range(8):
            frames.append("⭐️" + W + "✨" + W + "⭐️\n" + W * p + "🎅🛷\n" + "🌲🏠" * 4)
        frames += ["📜 <i>Дед Мороз пишет письмо…</i>", "📜✍️ <i>…</i>",
                   f"🎅 <b>Дед Мороз передаёт:</b>\n───────────────\n<i>{body}</i>\n\n🎁"]
        return frames, 0.65

    if key == "blizzard":
        frames = _ny_blizzard(12)
        frames.append("☃️ <b>Всё замело</b>\n" + "⬜" * 9 + "\n" + "⬜" * 9 + "\n<i>Выходить не обязательно 😌</i>")
        return frames, 0.6

    return None


def _gift_keyboard(owner_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        styled_btn("🎁 Открыть подарок", style="success", callback_data=f"gift:{owner_id}")
    ]])


@router.callback_query(F.data.startswith("gift:"))
async def cb_gift_open(callback: CallbackQuery, bot: Bot) -> None:
    owner_id = int(callback.data.split(":")[1])
    msg = callback.message
    owner = db.get_user(owner_id)
    if not msg or not owner or not owner["business_connection_id"]:
        await callback.answer()
        return
    if callback.from_user.id == owner_id:
        await callback.answer("🤫 Подарок открывает собеседник", show_alert=True)
        return
    if callback.from_user.id != msg.chat.id:
        await callback.answer()
        return
    row = db.conn.execute(
        "SELECT text FROM gift_notes WHERE chat_id=? AND message_id=?", (msg.chat.id, msg.message_id)
    ).fetchone()
    if not row:
        await callback.answer("🎁 Уже открыт")
        return
    db.conn.execute("DELETE FROM gift_notes WHERE chat_id=? AND message_id=?", (msg.chat.id, msg.message_id))
    db.conn.commit()
    await callback.answer("🎁")
    bc_id = owner["business_connection_id"]
    steps = ["🎁 <i>Открываю…</i>", "🎀", "✨🎁✨", f"🎁 <b>С Новым годом!</b>\n───────────────\n<i>{html.escape(row['text'])}</i>\n\n🎄✨"]
    for step in steps:
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=msg.chat.id, message_id=msg.message_id, business_connection_id=bc_id, text=step
            )
        await asyncio.sleep(0.8)
    with suppress(Exception):
        await bot.send_message(owner_id, f"🎁 <b>{html.escape(callback.from_user.full_name)}</b> открыл(а) твой подарок!")


def _lol_frames(key: str, arg: str, peer: str) -> tuple[list[str], float]:
    special = _ny_frames(key, arg, peer)
    if special:
        return special
    safe = html.escape(arg.strip()[:200])
    name = safe or ""
    to = f", {name}" if name else ""
    if key == "confess":
        return [
            "🥺", "🥺 <i>Мне нужно кое-что сказать…</i>", "👉👈 <i>Только не смейся…</i>",
            "💓 <i>Я долго не решался(-ась)…</i>", "💓💓 <i>Когда ты пишешь, я улыбаюсь…</i>",
            "💗💗💗 <i>В общем…</i>", f"❤️ <b>Ты мне очень нравишься{to}</b> ❤️",
        ], 1.4
    if key == "hug":
        return ["🧍        🧍", "🧍    🧍", "🚶🧍", "🫂", f"🫂💞 <b>Крепко обнимаю{to}</b>"], 0.8
    if key == "kiss":
        return ["😗", "😗      💋", "😗   💋", "😗💋", f"😚💞 <b>Чмок{to}!</b>"], 0.7
    if key == "miss":
        return ["📱", "📱 <i>проверяю, написал(а) ли ты…</i>", "📱 <i>проверяю ещё раз…</i>",
                "🥲 <i>и ещё раз…</i>", f"🤍 <b>Я скучаю{to}</b>"], 1.1
    if key == "morning":
        return ["🌑", "🌘", "🌗", "🌅", f"☀️ <b>Доброе утро{to}!</b>\n<i>Пусть день будет лёгким ☕️</i>"], 0.8
    if key == "sleep":
        return ["🌆", "🌃", "🌙", "🌙 ⭐️", f"🌙 ⭐️ 💤 <b>Сладких снов{to}</b>\n<i>Приснись мне</i>"], 0.8
    if key == "sorry":
        return ["🥺", "👉👈", "🥺 <i>Я был(а) не прав(а)…</i>", f"💐 <b>Прости меня{to}</b>\n<i>Мир?</i> 🤝"], 1.1
    if key == "meet":
        where = safe or "гулять"
        return ["📅 <i>Проверяю расписание…</i>", "📅 <i>Свободный вечер найден!</i>",
                f"💌 <b>Приглашение</b>\n───────────────\n📍 {where}\n👥 Только мы двое\n\n<b>Пойдёшь?</b> 🥰"], 1.0
    if key == "iq":
        target = safe or html.escape(peer)
        score = random.choice([random.randint(1, 20), random.randint(70, 160), 228, 300])
        return ["🧠 <i>Сканирую мозг…</i>", "🧠 ▓▓▓░░░░ 41%", "🧠 ▓▓▓▓▓▓▓ 100%",
                f"🧠 IQ · <b>{target}</b>: <b>{score}</b>\n<i>Наука в шоке (это шутка) 😄</i>"], 0.8
    if key == "lie":
        verdict = random.choice(["✅ <b>Чистая правда</b>", "❌ <b>ВРЁТ!</b> 🚨", "🤨 <b>Что-то недоговаривает…</b>"])
        return ["🔍 <i>Подключаю детектор лжи…</i>", "📈 ╱╲╱╲___", "📈 ╱╲╱╲╱╲╱╲", f"{verdict}\n<i>Детектор шуточный 😄</i>"], 0.9
    if key == "cat":
        return ["🐾", "🐾 🐾", "🐾 🐾 🐾", "<code> /\\_/\\\n( o.o )\n > ^ &lt;</code>",
                "<code> /\\_/\\\n( -.- )\n > ^ &lt;</code>", f"<code> /\\_/\\\n( ^.^ )\n > ♥ &lt;</code>\n<b>мяу{to}</b>"], 0.7
    if key == "letter":
        body = safe or "Ты — самое хорошее, что есть в моих чатах."
        return ["✉️", "📩 <i>Тебе письмо…</i>", "📨 <i>Открываю…</i>",
                f"💌 <b>Письмо для тебя</b>\n───────────────\n<i>{body}</i>\n\n🤍"], 1.1
    if key == "bouquet":
        return ["🌱", "🌿", "🌿🌷", "🌷🌹🌷", "🌸🌷🌹🌷🌸\n      🎀",
                f"🌺🌸🌼🌸🌺\n🌸🌷🌹🌷🌸\n      🎀\n\n💐 <b>Это тебе{to}</b>"], 0.8
    if key == "fireworks":
        return ["🌃\n\n　　　·", "🌃\n　　　🎇\n　　　·", "　✨　　\n　🎆　✨\n　　　·", "🎆　　🎇\n　✨🎆✨\n🎇　　🎆",
                "✨🎆✨🎇✨\n🎇✨🎆✨🎇\n✨🎇✨🎆✨", f"🎉 <b>{safe or 'УРА!'}</b> 🎉"], 0.7
    if key == "hearts":
        colors = ["❤️", "🧡", "💛", "💚", "💙", "💜", "🩷"]
        frames = [_heart_art(c, _HEART_BIG) for c in colors]
        frames.append(_heart_art("🩷", _HEART_BIG) + (f"\n\n<b>{safe}</b>" if safe else ""))
        return frames, 0.65
    if key == "meter":
        target = safe or html.escape(peer)
        frames = [f"💘 <b>Лавметр</b>\n{_bar(p, 12)} {p}%" for p in (8, 27, 49, 68, 86, 99)]
        frames.append(f"💘 <b>Лавметр · {target}</b>\n{_bar(100, 12)} <b>∞%</b>\n<i>Прибор сломался от такой любви 🔥</i>")
        return frames, 0.65
    if key == "wave":
        sym = html.escape((arg.split() or ["🌊"])[0][:8])
        shape = [1, 2, 3, 4, 5, 4, 3, 2]
        return [
            "\n".join(sym * shape[(i + k) % len(shape)] for i in range(5)) for k in range(10)
        ], 0.6
    # explode
    return ["💣", "💣 <b>3</b>", "💣 <b>2</b>", "💣 <b>1</b>", "💥", "🔥💥🔥\n💥🔥💥\n🔥💥🔥",
            "💨　💨　💨", f"😎 <b>{safe or 'БУМ!'}</b>"], 0.7


def _ask_keyboard(owner_id: int, tries: int) -> InlineKeyboardMarkup:
    yes = styled_btn(["💗 Да", "💗 ДА", "💗💗 ДА 💗💗", "💗 ДА, КОНЕЧНО 💗", "💍 ДА!!! 💍"][min(tries, 4)],
                     style="success", callback_data=f"ask:{owner_id}:y:{tries}")
    row = [yes]
    if tries < 4:
        label = ["Нет", "Точно нет?", "Подумай ещё…", "ну пожалуйста 🥺"][tries]
        row.append(styled_btn(label, callback_data=f"ask:{owner_id}:n:{tries}"))
        if tries % 2:
            row.reverse()
    return InlineKeyboardMarkup(inline_keyboard=[row])


@router.callback_query(F.data.startswith("ask:"))
async def cb_ask_answer(callback: CallbackQuery, bot: Bot) -> None:
    _, owner_s, answer, tries_s = callback.data.split(":")
    owner_id, tries = int(owner_s), int(tries_s)
    msg = callback.message
    owner = db.get_user(owner_id)
    if not msg or not owner or not owner["business_connection_id"]:
        await callback.answer()
        return
    if callback.from_user.id == owner_id:
        await callback.answer("🤫 Ответить может только собеседник", show_alert=True)
        return
    if callback.from_user.id != msg.chat.id:
        await callback.answer()
        return
    bc_id = owner["business_connection_id"]
    if answer == "y":
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=msg.chat.id, message_id=msg.message_id, business_connection_id=bc_id,
                text="💍💗 <b>ОТВЕТ: ДА!</b> 💗💍\n<i>Это самый лучший день 🥹</i>",
            )
        await callback.answer("🥰")
        with suppress(Exception):
            await bot.send_message(owner_id, f"💗 <b>{html.escape(callback.from_user.full_name)}</b> нажал(а) «Да»!")
        return
    await callback.answer(["Ой… кнопка убежала 🙈", "Не-а, попробуй ещё 😌", "Сердечко треснуло 💔", "Кнопка «Нет» сломалась 😎"][min(tries, 3)])
    with suppress(Exception):
        await bot.edit_message_reply_markup(
            chat_id=msg.chat.id, message_id=msg.message_id, business_connection_id=bc_id,
            reply_markup=_ask_keyboard(owner_id, min(tries + 1, 4)),
        )


async def run_series(bot: Bot, bc_id: str, chat_id: int, messages: list[str], delay: float = 0.8) -> None:
    """Серия сообщений с защитой от FloodWait. Останавливается командой .stop."""
    for text in messages:
        try:
            await bot.send_message(chat_id=chat_id, text=text, business_connection_id=bc_id)
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 0.5)
        except Exception:
            break
        await asyncio.sleep(delay)


def _spam_series(key: str, arg: str) -> list[str]:
    parts = arg.split()
    nums = [p for p in parts if p.isdigit()]
    count = int(nums[-1]) if nums else 10
    words = [p for p in parts if not p.isdigit()]
    count = max(1, min(20, count))
    if key == "lovespam":
        pool = ["❤️ люблю", "💗 очень люблю", "💞 сильно-сильно", "😘 ты мой человек", "🥰 люблю тебя", "💘 и ещё раз"]
        return [pool[i % len(pool)] for i in range(count)]
    if key == "wake":
        name = html.escape(" ".join(words)[:40])
        pool = ["⏰ Подъём!", "🔔 Просыпайся", "👀 Ты тут?", "📣 АУУУ", "☕️ Кофе остывает", "🐓 Ку-ка-ре-ку!"]
        return [f"{pool[i % len(pool)]} {name}".strip() for i in range(count)]
    if key == "nyspam":
        name = html.escape(" ".join(words)[:40])
        pool = ["🎄 С наступающим!", "❄️ Пусть будет много снега", "🍊 И мандаринов", "🥂 С Новым годом!",
                "🎁 Пусть сбудутся подарки", "🎆 Салют в твою честь", "⭐️ Загадывай желание",
                "🎅 Дед Мороз уже в пути", "✨ Всё получится", "💗 Тебя ждёт лучший год"]
        return [f"{pool[i % len(pool)]} {name}".strip() for i in range(count)]
    if key == "espam":
        sym = html.escape(words[0][:8]) if words else "🔥"
        return [sym * (1 + i % 5) for i in range(count)]
    text = " ".join(words)[:14].strip()  # ladder: лесенка из букв
    return [html.escape(text[:i]) for i in range(1, len(text) + 1) if text[i - 1] != " "]


async def handle_lol_command(
    bot: Bot, message: Message, owner_id: int, bc_id: str, chat_id: int, key: str, arg: str, peer: str
) -> None:
    safe = html.escape(arg.strip()[:200])
    if key == "why":
        picks = random.sample(_WHY_LINES, 5)
        head = f"💗 <b>Почему ты мне нравишься{', ' + safe if safe else ''}</b>"
        frames = [head]
        for i, line in enumerate(picks, 1):
            frames.append(frames[-1] + f"\n{i}. {line}")
        frames.append(frames[-1] + "\n\n<i>…и это только начало 🤍</i>")
        _register_fx_task(owner_id, chat_id, _play_frames(bot, bc_id, chat_id, frames, 1.2))
    elif key == "compliment":
        await _pk_say(bot, bc_id, chat_id, random.choice(_COMPLIMENTS))
    elif key == "who":
        question = safe or random.choice(_WHO_LINES)
        result = random.choice(["👉 <b>Ты!</b>", "🙋 <b>Я!</b>", "👫 <b>Мы оба</b>"])
        _register_fx_task(owner_id, chat_id, _play_frames(
            bot, bc_id, chat_id,
            [f"🤔 <b>Кто из нас {question}?</b>", f"🤔 <b>Кто из нас {question}?</b>\n🎯 …",
             f"🤔 <b>Кто из нас {question}?</b>\n{result}"], 1.0))
    elif key == "ask":
        question = safe or "Будешь со мной встречаться?"
        await bot.send_message(
            chat_id=chat_id, business_connection_id=bc_id,
            text=f"💌 <b>{question}</b> 🥺👉👈", reply_markup=_ask_keyboard(owner_id, 0),
        )
    elif key == "present":
        note = arg.strip()[:300] or "Ты — лучший подарок в моём чате. С Новым годом! 🎄"
        sent = await bot.send_message(
            chat_id=chat_id, business_connection_id=bc_id,
            text="🎁 <b>Тебе подарок!</b>\n<i>Нажми, чтобы открыть</i>", reply_markup=_gift_keyboard(owner_id),
        )
        db.conn.execute("INSERT OR REPLACE INTO gift_notes (chat_id, message_id, text) VALUES (?,?,?)",
                        (chat_id, sent.message_id, note))
        db.conn.commit()
    elif key in ("lovespam", "wake", "espam", "ladder", "nyspam"):
        series = _spam_series(key, arg)
        if not series:
            _pk_note(bot, bc_id, chat_id, "○ Формат: <code>.ladder ПРИВЕТ</code>")
            return
        if not _pk_cooldown(("series", owner_id, chat_id), 15.0):
            _pk_note(bot, bc_id, chat_id, "○ Подожди немного перед повтором.", 3.0)
            return
        _register_fx_task(owner_id, chat_id, run_series(bot, bc_id, chat_id, series))
    else:
        frames, delay = _lol_frames(key, arg, peer)
        _register_fx_task(owner_id, chat_id, _play_frames(bot, bc_id, chat_id, frames, delay))


# ============================================================================
# КОМАНДЫ ДЛЯ СЪЁМКИ TIKTOK (только админ)
# ============================================================================

TT_ADMIN_CMDS: dict[str, str] = {
    ".ttmenu": "menu", ".tthook": "hook", ".ttstory": "story", ".ttlove": "love",
    ".ttask": "ask", ".tttop": "top", ".ttmagic": "magic", ".ttvs": "vs",
    ".ttsecret": "secret", ".ttend": "end",
}

TT_HELP = (
    "🎬 <b>Команды для съёмки · только для тебя</b>\n"
    "───────────────\n"
    "<code>.tthook текст</code> — крючок в начале ролика\n"
    "<code>.ttstory фраза | фраза | фраза</code> — история по сообщениям\n"
    "<code>.ttlove имя</code> — киношное признание\n"
    "<code>.ttask вопрос</code> — кнопки «Да / Нет», нажимает собеседник\n"
    "<code>.tttop</code> — топ-3 фишки бота\n"
    "<code>.ttmagic текст</code> — текст появляется «из магии»\n"
    "<code>.ttvs Он | Она</code> — шуточная битва «кто сильнее любит»\n"
    "<code>.ttsecret текст</code> — секрет под спойлером после отсчёта\n"
    "<code>.ttend</code> — концовка с названием бота\n\n"
    "<i>Перед сценой идёт пауза из TikTok-студии: успей включить запись экрана. "
    "Команда исчезает сразу. Стоп — <code>.stop</code>.</i>\n\n"
    "<b>Идеи роликов</b>\n"
    "1. .tthook «Он спросил это через бота…» → .ttask\n"
    "2. .ttstory из 4 фраз с интригой → .ttlove\n"
    "3. .tttop → .ttend"
)


def _tt_scene(key: str, arg: str) -> list[tuple[str, float]]:
    """Кадры одной сцены: (текст, пауза после кадра). Все кадры идут в одном сообщении."""
    safe = html.escape(arg.strip()[:300])
    if key == "hook":
        text = safe or "Досмотри до конца…"
        return [("👀", 0.8), ("⚠️ <b>СТОП</b>", 0.9), ("⚠️ <b>НЕ ЛИСТАЙ</b>", 1.0), (f"🔥 <b>{text}</b> 🔥", 1.0)]
    if key == "love":
        name = f", {safe}" if safe else ""
        frames = [("🌑", 0.8), ("✨", 0.8), ("<i>Я долго молчал(а)…</i>", 1.8),
                  ("<i>Но сегодня скажу…</i>", 1.8), ("💓", 0.7), ("💓 💓", 0.6), ("💓 💓 💓", 0.6)]
        frames += [(_heart_art(c, _HEART_BIG), 0.6) for c in ("🤍", "🩷", "❤️", "💖")]
        frames.append((_heart_art("💗", _HEART_BIG) + f"\n\n❤️ <b>Я тебя люблю{name}</b> ❤️", 1.0))
        return frames
    if key == "top":
        head = "🏆 <b>ТОП-3 фишки в Telegram</b>"
        lines = ["🥉 Скачивает видео по ссылке", "🥈 Анимации прямо в переписке",
                 "🥇 Кнопка «Нет», которую не нажать 😏"]
        frames = [(head, 1.4)]
        for i in range(len(lines)):
            shown = "\n".join(lines[: i + 1])
            frames.append((f"{head}\n\n{shown}", 2.0))
        return frames
    if key == "magic":
        text = arg.strip()[:80] or "Это магия"
        frames = [(sym, 0.6) for sym in ("🪄", "🪄 ✨", "🪄 ✨✨✨")]
        for part in (0.25, 0.5, 0.75, 1.0):
            cut = max(1, int(len(text) * part))
            frames.append((f"✨ <b>{html.escape(text[:cut])}</b> ✨", 0.65))
        return frames
    if key == "vs":
        names = [html.escape(n.strip()[:20]) for n in arg.split("|") if n.strip()]
        a, b = (names + ["Он", "Она"])[:2] if len(names) < 2 else names[:2]
        frames = [(f"⚔️ <b>{a}  VS  {b}</b>\n<i>Кто сильнее любит?</i>", 1.8)]
        for pa, pb in ((25, 20), (48, 55), (73, 68), (91, 94), (100, 100)):
            frames.append((f"⚔️ <b>{a}  VS  {b}</b>\n\n{a}\n{_bar(pa, 12)} {pa}%\n{b}\n{_bar(pb, 12)} {pb}%", 0.9))
        frames.append((f"🤝 <b>Ничья!</b>\n{a} 💞 {b}", 1.0))
        return frames
    if key == "secret":
        text = safe or "Ты мне нравишься"
        return [("🤫 <b>Сейчас будет секрет…</b>", 1.5), ("3️⃣", 1.0), ("2️⃣", 1.0), ("1️⃣", 1.0),
                (f"🤫 Нажми:\n<tg-spoiler>{text}</tg-spoiler>", 1.0)]
    # end
    return [("🎬", 0.8), ("💗 <b>Хочешь так же?</b>", 1.6),
            (f"💗 <b>Хочешь так же?</b>\n\n👉 <b>@{BOT_USERNAME}</b>\n<i>Найди в поиске Telegram</i>", 1.0)]


async def run_tt_command(
    bot: Bot, owner_id: int, bc_id: str, chat_id: int, key: str, arg: str, delay: int
) -> None:
    await asyncio.sleep(max(0, delay))
    if key == "ask":
        await bot.send_message(
            chat_id=chat_id, business_connection_id=bc_id,
            text=f"💌 <b>{html.escape(arg.strip()[:200]) or 'Будешь со мной встречаться?'}</b> 🥺👉👈",
            reply_markup=_ask_keyboard(owner_id, 0),
        )
        return
    if key == "story":
        lines = [x.strip()[:300] for x in arg.split("|") if x.strip()][:10] or [
            "Мне нужно кое-что тебе рассказать…", "Помнишь тот день?", "Так вот…", "Я до сих пор о нём думаю 🤍"]
        for line in lines:
            with suppress(Exception):
                await bot.send_chat_action(chat_id=chat_id, action="typing", business_connection_id=bc_id)
            await asyncio.sleep(min(3.5, 1.0 + len(line) * 0.04))
            await bot.send_message(chat_id=chat_id, text=html.escape(line), business_connection_id=bc_id)
        return
    frames = _tt_scene(key, arg)
    sent = await bot.send_message(chat_id=chat_id, text=frames[0][0], business_connection_id=bc_id)
    for (_, pause), (text, _next) in zip(frames, frames[1:]):
        await asyncio.sleep(pause)
        if not await _safe_edit_business(bot, bc_id, chat_id, sent.message_id, text):
            break


# ============================================================================
# ПРОДАЖИ: пробный период, предложения и напоминания о продлении
# ============================================================================

def is_plus_command(cmd: str) -> bool:
    return (
        cmd in PACK_ALIASES or cmd in FUN_PLUS_CMDS or cmd in LOL_PLUS_CMDS or cmd in _CORE_PLUS_CMDS
    )


_CORE_PLUS_CMDS = frozenset((
    ".anim", ".аним", ".fake", ".фейк", ".editlog", ".редакт", ".secret", ".секрет", ".afk", ".афк",
    ".react", ".реакция", ".save", ".сейв", ".dox", ".докс", ".snos", ".снос",
    ".antimute", ".антимут", ".clear", ".очистить",
))


def _buy_keyboard() -> InlineKeyboardMarkup:
    price = db.get_plan_price("30d")
    rows = [[styled_btn(f"✦ Plus на 30 дней · {price} ★", style="success", callback_data="plan:30d")],
            [styled_btn("◇ Все тарифы", style="primary", callback_data="shop")]]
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
            f"Внутри: удалёнки, чаты, кнопки «Да / Нет» (<code>.ask</code>), спам-серии, "
            f"анимации и загрузки без лимита.",
            reply_markup=_buy_keyboard(),
        )


async def maybe_activate_trial(bot: Bot, user_id: int) -> None:
    """1 час Plus включается сам при первом входе (один раз на человека)."""
    if user_id == ADMIN_ID:
        return
    user = db.get_user(user_id)
    if not user or user["trial_used"] or user["stars_spent"] or db.has_plus(user_id):
        return
    db.try_use_trial(user_id)  # сообщение не шлём: плашка есть на стартовом экране


async def billing_reminders(bot: Bot) -> None:
    """Сообщает об окончании пробного часа и подписки (каждое — один раз)."""
    now = int(time.time())
    rows = db.conn.execute(
        "SELECT user_id, plus_until, trial_until FROM users WHERE plus_until > ? AND plus_until <= ? LIMIT 200",
        (now - 6 * 3600, now + 86400),
    ).fetchall()
    for row in rows:
        uid, until, is_trial = row["user_id"], row["plus_until"], row["plus_until"] == row["trial_until"]
        if until <= now:
            kind = f"ended:{until}"
            text = (
                "⌛️ <b>Пробный час закончился</b>\nПонравилось? Верни все функции Plus."
                if is_trial else "⌛️ <b>Daruv Plus закончился</b>\nПродли, чтобы удалёнки и команды снова работали."
            )
        elif not is_trial:
            kind = f"soon:{until}"
            text = "⏰ <b>Daruv Plus закончится меньше чем через сутки.</b>\nПри продлении оставшееся время сохранится."
        else:
            continue
        if db.conn.execute("SELECT 1 FROM billing_notices WHERE user_id=? AND kind=?", (uid, kind)).fetchone():
            continue
        db.conn.execute("INSERT INTO billing_notices (user_id, kind, ts) VALUES (?,?,?)", (uid, kind, now))
        db.conn.commit()
        with suppress(Exception):
            await bot.send_message(uid, text, reply_markup=_buy_keyboard())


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
        -- переписка, сохранённая ботом ещё до появления Mini App
        INSERT OR IGNORE INTO chat_log (owner_id, chat_id, message_id, is_out, content_type, text_content, file_id, ts)
            SELECT owner_id, chat_id, message_id, 0, content_type, text_content, file_id, created_at
            FROM cached_messages;
        INSERT OR IGNORE INTO chat_peers (owner_id, chat_id, username, name, last_ts)
            SELECT owner_id, chat_id, MAX(sender_username), MAX(sender_name), MAX(created_at)
            FROM cached_messages WHERE sender_id = chat_id GROUP BY owner_id, chat_id;
        """
    )
    db.conn.commit()


_extra_init_tables()


# ---------------------------------------------------------------------------
# Подпись «сделано с помощью @daruv_bot» под результатами команд (только без Plus)
# ---------------------------------------------------------------------------
WATERMARK_PLAIN = "сделано с помощью @daruv_bot"
WATERMARK_HTML = "<i>сделано с помощью @daruv_bot</i>"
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
        if "@daruv_bot" in current:
            return
        pm = getattr(method, "parse_mode", None)
        if isinstance(pm, Default) or (isinstance(pm, str) and pm.upper() == "HTML"):
            mark = WATERMARK_HTML
        elif pm is None:
            mark = WATERMARK_PLAIN
        else:
            return
        if len(current) + len(WATERMARK_PLAIN) + 2 > limit:
            return
        setattr(method, field, f"{current}\n\n{mark}" if current else mark)


# ---------------------------------------------------------------------------
# Карточка мута с картинкой
# ---------------------------------------------------------------------------
MUTE_CARD_JPG_B64 = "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"
_MUTE_CARD_FILE_ID: Optional[str] = None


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
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(float(e.retry_after) + 0.2, 5.0))
        except Exception as e:
            logger.debug("Mute card photo failed: %s", e)
    return await bot.send_message(
        chat_id=chat_id, text=caption, reply_markup=kb, business_connection_id=bc_id
    )


def _mute_is_hard(row: Any) -> bool:
    """Все муты жёсткие (флаг оставлен для совместимости со старой базой)."""
    return True


async def _hard_delete_sweeper(bot: Bot, bc_id: str, message_id: int) -> None:
    """Фоновая добивалка: если удалить сообщение жёстко замученного не вышло — пробуем ещё минуту."""
    for _ in range(20):
        await asyncio.sleep(3.0)
        try:
            await bot.delete_business_messages(
                business_connection_id=bc_id, message_ids=[message_id]
            )
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(float(e.retry_after) + 0.2, 10.0))
        except TelegramForbiddenError:
            return
        except TelegramBadRequest as e:
            low = str(e).lower()
            if "message_id_invalid" in low or "not found" in low or "message to delete" in low:
                return
        except Exception:
            pass


async def hard_delete_business_message(
    bot: Bot, bc_id: str, message_id: int, hard: bool = False
) -> bool:
    """Жёсткое удаление сообщения замученного: повторы при флуд-лимите и сетевых ошибках."""
    mark_self_deleted(bc_id, message_id)
    attempts = MUTE_DELETE_ATTEMPTS + (4 if hard else 0)
    for attempt in range(attempts):
        try:
            await bot.delete_business_messages(
                business_connection_id=bc_id,
                message_ids=[message_id],
            )
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(float(e.retry_after) + 0.2, 10.0))
        except TelegramForbiddenError:
            logger.warning("Mute: у бота нет доступа к удалению (bc=%s)", bc_id)
            return False
        except TelegramBadRequest as e:
            low = str(e).lower()
            if "message_id_invalid" in low or "not found" in low or "message to delete" in low:
                return True  # уже удалено
            await asyncio.sleep(0.35 * (attempt + 1))
        except Exception as e:  # сеть, таймауты
            logger.debug("Mute delete retry %s: %s", attempt + 1, e)
            await asyncio.sleep(0.35 * (attempt + 1))
    logger.warning("Mute: не удалось удалить сообщение %s (bc=%s)", message_id, bc_id)
    if hard:
        asyncio.create_task(_hard_delete_sweeper(bot, bc_id, message_id))
    return False


def partner_muted_owner(owner_id: int, chat_id: int) -> bool:
    """True, если собеседник замутил владельца через daruv — антимут такой мут не пробивает."""
    if ANTIMUTE_BEATS_DARUV_MUTE:
        return False
    try:
        # у собеседника мут записан как (owner=собеседник, chat=владелец)
        return db.get_mute(chat_id, owner_id) is not None
    except Exception:
        return False

async def check_delete_rights(bot: Bot, bc_id: str) -> Optional[bool]:
    """Есть ли у бота право удалять сообщения собеседников. None — не удалось выяснить."""
    try:
        conn = await bot.get_business_connection(business_connection_id=bc_id)
    except Exception:
        return None
    rights = getattr(conn, "rights", None)
    if rights is not None:
        val = getattr(rights, "can_delete_all_messages", None)
        if val is not None:
            return bool(val)
    return None


@router.business_message()
async def on_business_message(message: Message, bot: Bot) -> None:
    bc_id = message.business_connection_id
    if not bc_id or not message.from_user:
        return

    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return

    owner_id = owner["user_id"]
    chat_id = message.chat.id
    sender = message.from_user

    # ------------------------------------------------------------------
    # А) СООБЩЕНИЕ ОТ СОБЕСЕДНИКА (НЕ ВЛАДЕЛЬЦА)
    # ------------------------------------------------------------------
    if sender.id != owner_id:
        # 1. Проверяем активный мут. Каждое новое сообщение замученного удаляется,
        # включая повторно отправленные сообщения. Сам мут хранится в SQLite.
        mute = db.get_mute(owner_id, chat_id)
        if mute:
            deleted = await hard_delete_business_message(
                bot, bc_id, message.message_id, hard=_mute_is_hard(mute)
            )
            if not deleted:
                # Не спамим владельцу предупреждениями, если Telegram отказал в удалении.
                notice_key = (bc_id, chat_id)
                now_ts = time.time()
                last_notice = MUTE_FAILURE_NOTICE_COOLDOWN.get(notice_key, 0.0)
                if now_ts - last_notice >= 600:
                    MUTE_FAILURE_NOTICE_COOLDOWN[notice_key] = now_ts
                    for old_key, old_ts in list(MUTE_FAILURE_NOTICE_COOLDOWN.items()):
                        if now_ts - old_ts > 86400:
                            MUTE_FAILURE_NOTICE_COOLDOWN.pop(old_key, None)
                    with suppress(Exception):
                        await bot.send_message(
                            chat_id=owner_id,
                            text=(
                                "⚠ <b>Daruv не смог удалить сообщение в активном муте.</b>\n"
                                "Проверь, что у подключённого бизнес-бота включено право "
                                "<b>«Удалять полученные сообщения»</b>. Мут сохранён и "
                                "попробует удалить следующие сообщения."
                            ),
                        )
            return

        # 2. Кэшируем сообщение собеседника для трекера «Удалёнки» и .editlog
        ctype, content, file_id = extract_message_payload(message)
        db.cache_message(
            bc_id=bc_id,
            chat_id=chat_id,
            message_id=message.message_id,
            owner_id=owner_id,
            sender_id=sender.id,
            sender_username=sender.username or "",
            sender_name=sender.full_name or "",
            content_type=ctype,
            text_content=content,
            file_id=file_id,
        )

        with suppress(Exception):
            db.log_chat_message(owner_id, chat_id, message.message_id, 0, ctype, content, file_id)
            db.upsert_peer(
                owner_id, chat_id,
                getattr(message.chat, "username", None) or "",
                    getattr(message.chat, "full_name", None) or getattr(message.chat, "first_name", None) or "",
            )

        # 2a. Plus: ранний захват входящего медиа по схеме Vaulty.
        # Bot API не даёт надёжно распознать таймерный файл, поэтому сохраняем
        # медиа сразу при получении, пока его file_id ещё доступен.
        if db.has_plus(owner_id) and file_id and ctype != "text":
            _uname = getattr(message.chat, "username", None) or ""
            _fname = (
                getattr(message.chat, "full_name", None)
                or getattr(message.chat, "first_name", None)
                or ""
            )
            asyncio.create_task(
                _capture_business_media_early(
                    bot, message, owner_id,
                    format_peer_label(_uname, _fname, chat_id),
                )
            )

        # 2b. Plus Pack: статистика, ники, слежка, автоприветствие, автоответы, ночной режим
        if db.has_plus(owner_id):
            with suppress(Exception):
                await pack_on_peer_message(bot, message, owner_id, bc_id, chat_id, ctype, content)

        # 3. Автореакция (.react, Plus)
        if db.has_plus(owner_id):
            react_emoji = db.get_auto_react(owner_id, chat_id)
            if react_emoji:
                with suppress(Exception):
                    await bot.set_message_reaction(
                        chat_id=chat_id,
                        message_id=message.message_id,
                        reaction=[ReactionTypeEmoji(emoji=react_emoji)],
                    )

            # 4. Умный автоответчик (.afk, Plus) с антиспам-кулдауном 60 сек. на чат
            afk_row = db.get_afk(owner_id)
            if afk_row:
                now_ts = time.time()
                last_reply = AFK_REPLY_COOLDOWN.get((owner_id, chat_id), 0.0)
                if now_ts - last_reply >= 60.0:
                    AFK_REPLY_COOLDOWN[(owner_id, chat_id)] = now_ts
                    elapsed = _format_elapsed_ru(int(now_ts) - int(afk_row["since_ts"]))
                    reason_txt = html.escape(afk_row["reason"] or "Не указана")
                    with suppress(Exception):
                        await bot.send_message(
                            chat_id=chat_id,
                            text=(
                                f"○ <b>Сейчас нет на месте (AFK)</b>\n"
                                f"───────────────\n"
                                f"◇ Причина: <b>{reason_txt}</b>\n"
                                f"○ Отсутствую: <code>{elapsed}</code>"
                            ),
                            business_connection_id=bc_id,
                        )
        return

    # ------------------------------------------------------------------
    # Б) СООБЩЕНИЕ ОТ ВЛАДЕЛЬЦА АККАУНТА
    # ------------------------------------------------------------------
    raw_text = normalize_dot_command((message.text or "").strip())

    # Резервный захват медиа из ответа владельца. Если ранний захват уже
    # сработал, общий ключ не даст отправить копию второй раз.
    if message.reply_to_message and db.has_plus(owner_id):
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

    # Если это НЕ команда через точку — обрабатываем автоотключение AFK, Secret и кэш Антимута
    if not raw_text.startswith("."):
        with suppress(Exception):
            _lt, _lc, _lf = extract_message_payload(message)
            db.log_chat_message(owner_id, chat_id, message.message_id, 1, _lt, _lc, _lf)
            db.upsert_peer(
                owner_id, chat_id,
                getattr(message.chat, "username", None) or "",
                    getattr(message.chat, "full_name", None) or getattr(message.chat, "first_name", None) or "",
            )
        if db.has_plus(owner_id):
            # Автоматически выключаем AFK, когда владелец сам написал в чат
            if db.get_afk(owner_id):
                db.clear_afk(owner_id)
                asyncio.create_task(
                    send_temp_business_notice(
                        bot, bc_id, chat_id, "✓ <b>С возвращением!</b> Режим AFK выключен.", delay=3.0
                    )
                )

            with suppress(Exception):
                pack_count_own(owner_id, chat_id)

            # Режим тайного чата (.secret) — удаляем своё сообщение по таймеру
            secret_delay = db.get_secret_delay(owner_id, chat_id)
            if secret_delay > 0:
                asyncio.create_task(
                    schedule_secret_delete(bot, bc_id, message.message_id, secret_delay)
                )

            # Кэш для обхода чужого мута (.antimute)
            if db.is_antimute_enabled(owner_id, chat_id) and not partner_muted_owner(owner_id, chat_id):
                ctype, content, file_id = extract_message_payload(message)
                ANTIMUTE_CACHE[(bc_id, message.message_id)] = {
                    "owner_id": owner_id,
                    "chat_id": chat_id,
                    "content_type": ctype,
                    "text": content,
                    "file_id": file_id,
                    "entities": list((message.entities or message.caption_entities or [])),
                    "ts": time.time(),
                    "retries": 0,
                }
                # Очищаем старые записи из памяти (> 60 сек)
                now_ts = time.time()
                stale = [k for k, v in ANTIMUTE_CACHE.items() if now_ts - v["ts"] > ANTIMUTE_WINDOW_SEC + 30]
                for k in stale:
                    ANTIMUTE_CACHE.pop(k, None)
        return

    # Разбираем команду через точку
    cmd, arg = split_owner_command(raw_text)

    # Удаляем исходную команду владельца, чтобы чат оставался чистым
    async def clean_cmd_msg() -> None:
        mark_self_deleted(bc_id, message.message_id)
        with suppress(Exception):
            await bot.delete_business_messages(
                business_connection_id=bc_id,
                message_ids=[message.message_id],
            )

    def peer_display_name() -> str:
        uname = getattr(message.chat, "username", None) or ""
        fname = getattr(message.chat, "full_name", None) or getattr(message.chat, "first_name", None) or ""
        return format_peer_label(uname, fname, chat_id)

    # ---------- Съёмка TikTok: только админ, для остальных команд не существует ----------
    tt_key = TT_ADMIN_CMDS.get(cmd)
    if tt_key:
        if owner_id != ADMIN_ID:
            return
        await clean_cmd_msg()
        if tt_key == "menu":
            await _pk_dm(bot, owner_id, TT_HELP)
        else:
            _register_fx_task(
                owner_id, chat_id,
                run_tt_command(bot, owner_id, bc_id, chat_id, tt_key, arg, get_tiktok_delay()),
            )
        return

    # Нет Plus, а команда платная -> один раз в сутки предлагаем в личке бота
    if is_plus_command(cmd) and not db.has_plus(owner_id):
        asyncio.create_task(send_upsell(bot, owner_id, "cmd", f"Команда {cmd}"))

    # ---------- Скачивание ----------
    if cmd in DL_ALIASES:
        await clean_cmd_msg()
        rep = message.reply_to_message
        asyncio.create_task(
            handle_download(bot, owner_id, chat_id, bc_id, cmd, arg, (rep.text or rep.caption or "") if rep else "")
        )
        return

    # ---------- Романтика, приколы, анимации, спам ----------
    lol_key = LOL_FREE_CMDS.get(cmd) or LOL_PLUS_CMDS.get(cmd)
    if lol_key:
        await clean_cmd_msg()
        if cmd in LOL_PLUS_CMDS and not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id,
                    f"✦ Команда <code>{html.escape(cmd)}</code> доступна только с <b>Daruv Plus</b>.", delay=4.0,
                )
            )
            return
        try:
            await handle_lol_command(bot, message, owner_id, bc_id, chat_id, lol_key, arg, peer_display_name())
        except Exception as exc:
            logger.warning("Ошибка команды %s: %s", cmd, exc)
        return

    # ---------- Plus Pack: .later .remind .auto .greet .night .tpl .bday .tr .tts .stt .calc .qr
    #            .watch .nick .export .stats .font .quote .timer ----------
    # ---------- 20 бесплатных команд (.time .year .rand .pick .roll .pass ...) ----------
    free_name = FREE_ALIASES.get(cmd)
    if free_name:
        await clean_cmd_msg()
        try:
            await handle_free_command(
                bot, message, owner_id, bc_id, chat_id, free_name, arg, peer_display_name()
            )
        except Exception as exc:
            logger.warning("Ошибка команды %s: %s", cmd, exc)
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, f"✕ <b>Ошибка команды</b> <code>{html.escape(cmd)}</code>.", delay=4.0
                )
            )
        return

    pack_name = PACK_ALIASES.get(cmd)
    if pack_name:
        await clean_cmd_msg()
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
            logger.warning("Ошибка команды %s: %s", cmd, exc)
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, f"✕ <b>Ошибка команды</b> <code>{html.escape(cmd)}</code>. Попробуй ещё раз.", delay=4.0
                )
            )
        return

    # ---------- .mute / .мут ----------
    if cmd in (".mute", ".мут"):
        await clean_cmd_msg()

        # Не включаем мут, если не подтверждено право удалять входящие сообщения.
        # Иначе пользователь увидел бы карточку «Вы замучены», хотя Bot API
        # не позволит Daruv обеспечить это ограничение.
        delete_rights = await check_delete_rights(bot, bc_id)
        if delete_rights is not True:
            if delete_rights is False:
                rights_text = (
                    "У Daruv нет права удалять полученные сообщения.\n"
                    "Открой <i>Настройки → Telegram Business → Чат-боты</i> и включи "
                    "<b>«Удалять полученные сообщения»</b>."
                )
            else:
                rights_text = (
                    "Не удалось проверить права Telegram Business.\n"
                    "Мут не включён, чтобы не показывать ложное подтверждение. "
                    "Проверь подключение Daruv и повтори команду."
                )
            with suppress(Exception):
                await bot.send_message(
                    chat_id=owner_id,
                    text=f"⚠ <b>Мут не включён</b>\n{rights_text}",
                )
            return

        seconds, label = parse_duration(arg)
        until_ts = (int(time.time()) + seconds) if seconds > 0 else 0

        unmute_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    styled_btn(
                        "○ Размутить",
                        style="success",
                        callback_data=f"unmute:{owner_id}:{chat_id}",
                    )
                ]
            ]
        )
        notice_text = (
            f"✕ <b>Вы замучены</b> ({label})\n"
            f"───────────────\n"
            f"Ваши сообщения удаляются автоматически."
        )
        # Мут включаем СРАЗУ, до отправки карточки — иначе сообщения проскакивают в этот зазор
        db.set_mute(owner_id, chat_id, until_ts, None, hard=1)
        sent = await send_mute_card(bot, bc_id, chat_id, notice_text, unmute_kb)
        db.set_mute(owner_id, chat_id, until_ts, sent.message_id, hard=1)
        return

    # ---------- .unmute / .размут ----------
    if cmd in (".unmute", ".размут"):
        await clean_cmd_msg()
        db.remove_mute(owner_id, chat_id)
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, "✓ <b>Мут снят.</b>", delay=3.0)
        )
        return

    # ---------- .spam <кол-во> <сообщение> ----------
    if cmd in (".spam", ".спам"):
        await clean_cmd_msg()
        spam_parts = arg.split(maxsplit=1)
        if len(spam_parts) < 2 or not spam_parts[0].isdigit():
            asyncio.create_task(
                send_temp_business_notice(
                    bot,
                    bc_id,
                    chat_id,
                    "○ Формат: <code>.spam 10 Привет</code> (от 1 до 100)",
                    delay=4.0,
                )
            )
            return

        count = max(1, min(MAX_SPAM_COUNT, int(spam_parts[0])))
        spam_text = spam_parts[1]

        # Останавливаем предыдущую задачу в этом чате, если была
        key = (owner_id, chat_id)
        old_task = ACTIVE_SPAM_TASKS.get(key)
        if old_task and not old_task.done():
            old_task.cancel()

        ACTIVE_SPAM_TASKS[key] = asyncio.create_task(
            run_spam_task(bot, bc_id, owner_id, chat_id, count, spam_text)
        )
        return

    # ---------- .stop / .стоп ----------
    if cmd in (".stop", ".стоп"):
        await clean_cmd_msg()
        task = ACTIVE_SPAM_TASKS.pop((owner_id, chat_id), None)
        if task and not task.done():
            task.cancel()
        fx_task = ACTIVE_FX_TASKS.pop((owner_id, chat_id), None)
        if fx_task and not fx_task.done():
            fx_task.cancel()
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Остановлено.</b>", delay=2.5)
        )
        return

    # ---------- .type / .печать (ОБЫЧНАЯ) ----------
    if cmd in (".type", ".печать"):
        await clean_cmd_msg()
        if not arg:
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "○ Формат: <code>.type Привет!</code>", delay=3.5
                )
            )
            return
        _register_fx_task(owner_id, chat_id, run_type_effect(bot, bc_id, chat_id, arg))
        return

    # ---------- .boom / .бомба (ОБЫЧНАЯ) ----------
    if cmd in (".boom", ".бомба"):
        await clean_cmd_msg()
        boom_parts = arg.split(maxsplit=1)
        if len(boom_parts) < 2 or not boom_parts[0].isdigit():
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "○ Формат: <code>.boom 5 Секретный текст</code>", delay=4.0
                )
            )
            return
        sec = int(boom_parts[0])
        asyncio.create_task(run_boom_effect(bot, bc_id, chat_id, sec, boom_parts[1]))
        return

    # ---------- Весёлые анимации: 5 обычных + 5 Plus ----------
    fun_key = FUN_FREE_CMDS.get(cmd) or FUN_PLUS_CMDS.get(cmd)
    if fun_key:
        await clean_cmd_msg()
        if cmd in FUN_PLUS_CMDS and not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id,
                    f"✦ Команда <code>{html.escape(cmd)}</code> доступна только с <b>Daruv Plus</b>.",
                    delay=4.0,
                )
            )
            return
        _register_fx_task(
            owner_id, chat_id,
            run_fun_effect(bot, bc_id, chat_id, fun_key, arg, peer_display_name()),
        )
        return

    # ---------- .anim / .аним (PLUS) ----------
    if cmd in (".anim", ".аним"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.anim</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        anim_parts = arg.split(maxsplit=1)
        mode = anim_parts[0] if anim_parts else "heart"
        extra = anim_parts[1] if len(anim_parts) > 1 else ""
        _register_fx_task(owner_id, chat_id, run_anim_effect(bot, bc_id, chat_id, mode, extra))
        return

    # ---------- .fake / .фейк (PLUS) ----------
    if cmd in (".fake", ".фейк"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.fake</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        mode = arg.split()[0] if arg else "typing"
        _register_fx_task(owner_id, chat_id, run_fake_action(bot, bc_id, chat_id, mode))
        return

    # ---------- .editlog / .редакт (PLUS) ----------
    if cmd in (".editlog", ".редакт"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.editlog</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        enabled = db.toggle_editlog(owner_id, chat_id)
        status_txt = (
            "✦ <b>Редакт-лог включён.</b>\nВсе изменения сообщений собеседника придут тебе в ЛС."
            if enabled
            else "○ <b>Редакт-лог выключен.</b>"
        )
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, status_txt, delay=3.5)
        )
        return

    # ---------- .secret / .секрет (PLUS) ----------
    if cmd in (".secret", ".секрет"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.secret</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        cur_delay = db.get_secret_delay(owner_id, chat_id)
        low_arg = arg.lower()
        if low_arg in ("off", "выкл", "0") or (not low_arg and cur_delay > 0):
            db.set_secret_delay(owner_id, chat_id, 0)
            asyncio.create_task(
                send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Тайный чат выключен.</b>", delay=3.0)
            )
            return
        delay_sec = int(low_arg) if low_arg.isdigit() else 10
        delay_sec = max(2, min(300, delay_sec))
        db.set_secret_delay(owner_id, chat_id, delay_sec)
        asyncio.create_task(
            send_temp_business_notice(
                bot,
                bc_id,
                chat_id,
                f"✦ <b>Тайный чат включён.</b>\nТвои сообщения будут удаляться через <b>{delay_sec} сек.</b>",
                delay=3.5,
            )
        )
        return

    # ---------- .afk / .афк (PLUS) ----------
    if cmd in (".afk", ".афк"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.afk</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        if arg.lower() in ("off", "выкл"):
            db.clear_afk(owner_id)
            asyncio.create_task(
                send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Режим AFK выключен.</b>", delay=3.0)
            )
            return
        reason = arg or "Занят, отвечу позже"
        db.set_afk(owner_id, reason)
        asyncio.create_task(
            send_temp_business_notice(
                bot,
                bc_id,
                chat_id,
                f"✦ <b>AFK включён.</b>\nПричина: <i>{html.escape(reason)}</i>",
                delay=3.5,
            )
        )
        return

    # ---------- .react / .реакция (PLUS) ----------
    if cmd in (".react", ".реакция"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.react</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        if not arg or arg.lower() in ("off", "выкл"):
            db.set_auto_react(owner_id, chat_id, None)
            asyncio.create_task(
                send_temp_business_notice(bot, bc_id, chat_id, "○ <b>Автореакция выключена.</b>", delay=3.0)
            )
            return
        emoji = arg.split()[0]
        db.set_auto_react(owner_id, chat_id, emoji)
        asyncio.create_task(
            send_temp_business_notice(
                bot, bc_id, chat_id, f"✦ <b>Автореакция включена:</b> {html.escape(emoji)}", delay=3.0
            )
        )
        return

    # ---------- .save / .сейв (PLUS) ----------
    if cmd in (".save", ".сейв"):
        await clean_cmd_msg()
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
        ok = await send_saved_copy_to_owner(bot, owner_id, message.reply_to_message, peer_display_name())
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

    # ---------- .dox / .докс (PLUS · ВИЗУАЛЬНЫЙ ПРАНК) ----------
    if cmd in (".dox", ".докс"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.dox</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        target = arg or peer_display_name()
        _register_fx_task(owner_id, chat_id, run_dox_prank(bot, bc_id, chat_id, target))
        return

    # ---------- .snos / .снос (PLUS · ВИЗУАЛЬНЫЙ ПРАНК) ----------
    if cmd in (".snos", ".снос"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
            asyncio.create_task(
                send_temp_business_notice(
                    bot, bc_id, chat_id, "✦ Команда <code>.snos</code> доступна только с <b>Daruv Plus</b>.", delay=4.0
                )
            )
            return
        reason = arg or "Нарушение правил платформы Telegram"
        _register_fx_task(
            owner_id, chat_id, run_snos_prank(bot, bc_id, chat_id, peer_display_name(), reason)
        )
        return

    # ---------- .antimute (PLUS) ----------
    if cmd in (".antimute", ".антимут"):
        await clean_cmd_msg()
        if not db.has_plus(owner_id):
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
        status_txt = (
            "✦ <b>Anti-Mute включён.</b>\nDaruv попытается восстановить отправленное тобой "
            "сообщение, если Telegram пришлёт событие об его удалении. Это не гарантирует "
            "доставку при блокировке собеседником, ограничениях Telegram или отсутствии "
            "необходимых прав. Собственный мут Daruv остаётся приоритетным."
            if enabled
            else "○ <b>Anti-Mute выключен.</b>"
        )
        asyncio.create_task(
            send_temp_business_notice(bot, bc_id, chat_id, status_txt, delay=3.5)
        )
        return

    # ---------- .clear <N> (PLUS) ----------
    if cmd in (".clear", ".очистить"):
        await clean_cmd_msg()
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

        limit = int(arg) if arg.isdigit() else 5
        limit = max(1, min(50, limit))
        # Удаляем последние N ID перед командой
        ids_to_del = [message.message_id - i for i in range(1, limit + 1) if message.message_id - i > 0]
        for mid in ids_to_del:
            mark_self_deleted(bc_id, mid)
        with suppress(Exception):
            await bot.delete_business_messages(
                business_connection_id=bc_id,
                message_ids=ids_to_del,
            )
        return

    # ---------- .ping ----------
    if cmd in (".ping", ".пинг"):
        t0 = time.perf_counter()
        await clean_cmd_msg()
        ms = int((time.perf_counter() - t0) * 1000)
        asyncio.create_task(
            send_temp_business_notice(
                bot, bc_id, chat_id, f"◈ <b>Daruv Online</b> · <code>{ms} ms</code>", delay=3.0
            )
        )
        return


# ----------------------------------------------------------------------------
# 9. ПЕРЕХВАТ УДАЛЁННЫХ И ОТРЕДАКТИРОВАННЫХ СООБЩЕНИЙ («УДАЛЁНКИ», .editlog, .antimute)
# ----------------------------------------------------------------------------

@router.edited_business_message()
async def on_edited_business_message(message: Message, bot: Bot) -> None:
    """Перехватывает редактирование сообщения собеседником при включённом .editlog (Plus)."""
    bc_id = message.business_connection_id
    if not bc_id or not message.from_user:
        return

    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return

    owner_id = owner["user_id"]
    chat_id = message.chat.id
    sender = message.from_user
    with suppress(Exception):
        _, _edited_text, _ = extract_message_payload(message)
        db.mark_chat_edited(owner_id, chat_id, message.message_id, _edited_text)
    if sender.id == owner_id:
        return

    # Жёсткий мут: правки сообщений замученного тоже удаляем
    _mute_row = db.get_mute(owner_id, chat_id)
    if _mute_row:
        await hard_delete_business_message(
            bot, bc_id, message.message_id, hard=_mute_is_hard(_mute_row)
        )
        return

    _, new_content, _ = extract_message_payload(message)
    cached = db.get_cached_message(bc_id, chat_id, message.message_id)
    old_content = cached["text_content"] if cached else ""

    # Обновляем кэш новым текстом, чтобы следующие правки или удаление были актуальными
    if cached:
        db.update_cached_message_text(bc_id, chat_id, message.message_id, new_content)

    if not db.has_plus(owner_id) or not db.is_editlog_enabled(owner_id, chat_id):
        return

    if not old_content or old_content == new_content:
        return

    peer_label = format_peer_label(sender.username or "", sender.full_name or "", chat_id)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
    )
    with suppress(TelegramBadRequest, TelegramForbiddenError):
        await bot.send_message(
            chat_id=owner_id,
            text=(
                f"◇ <b>Отредактированное сообщение (.editlog)</b>\n"
                f"───────────────\n"
                f"○ Собеседник: <b>{html.escape(peer_label)}</b>\n\n"
                f"<b>Было:</b>\n<blockquote>{html.escape(old_content[:450])}</blockquote>\n\n"
                f"<b>Стало:</b>\n<blockquote>{html.escape(new_content[:450])}</blockquote>"
            ),
            reply_markup=kb,
        )


@router.deleted_business_messages()
async def on_deleted_business_messages(event: BusinessMessagesDeleted, bot: Bot) -> None:
    bc_id = event.business_connection_id
    chat_id = event.chat.id
    owner = db.get_user_by_connection(bc_id)
    if not owner:
        return

    owner_id = owner["user_id"]
    has_plus = db.has_plus(owner_id)
    deleted_items: list[dict[str, Any]] = []

    for mid in event.message_ids:
        # Пропускаем сообщения, которые удалил сам наш бот (.mute / уборка команд)
        if is_self_deleted(bc_id, mid):
            continue

        with suppress(Exception):
            db.mark_chat_deleted(owner_id, chat_id, mid)

        # ------------------------------------------------------------------
        # 1. ПРОВЕРКА ANTI-MUTE (если чужой бот удалил сообщение владельца)
        # ------------------------------------------------------------------
        am_item = ANTIMUTE_CACHE.pop((bc_id, mid), None)
        if (
            am_item
            and has_plus
            and db.is_antimute_enabled(owner_id, chat_id)
            and not partner_muted_owner(owner_id, chat_id)
            and (time.time() - am_item["ts"] <= ANTIMUTE_WINDOW_SEC)
            and am_item["retries"] >= ANTIMUTE_MAX_RETRIES
        ):
            with suppress(Exception):
                await bot.send_message(
                    chat_id=owner_id,
                    text=(
                        "⚠ <b>Anti-Mute не пробился</b>\n"
                        "Сообщение удаляют снова и снова — жёсткий мут стоит на стороне собеседника."
                    ),
                )
            continue
        if (
            am_item
            and has_plus
            and db.is_antimute_enabled(owner_id, chat_id)
            and not partner_muted_owner(owner_id, chat_id)
            and (time.time() - am_item["ts"] <= ANTIMUTE_WINDOW_SEC)
            and am_item["retries"] < ANTIMUTE_MAX_RETRIES
        ):
            asyncio.create_task(_antimute_redeliver(bot, bc_id, am_item))
            continue

        # ------------------------------------------------------------------
        # 2. ПРОВЕРКА УДАЛЁННОГО СООБЩЕНИЯ СОБЕСЕДНИКА («УДАЛЁНКИ»)
        # ------------------------------------------------------------------
        cached = db.pop_cached_message(bc_id, chat_id, mid)
        if not cached or cached["sender_id"] == owner_id:
            continue

        db.save_deleted_message(
            owner_id=owner_id,
            chat_id=chat_id,
            peer_username=cached["sender_username"],
            peer_name=cached["sender_name"],
            content_type=cached["content_type"],
            text_content=cached["text_content"],
            file_id=cached["file_id"],
        )
        deleted_items.append(
            {
                "peer_label": format_peer_label(
                    cached["sender_username"], cached["sender_name"], chat_id
                ),
                "content_type": cached["content_type"],
                "text": cached["text_content"],
                "file_id": cached["file_id"],
            }
        )

    # Уведомляем владельца в ЛС бота: сразу ник собеседника и текст удалённого сообщения
    if not deleted_items:
        return

    hide_kb = InlineKeyboardMarkup(
        inline_keyboard=[[styled_btn("✕ Скрыть", style="danger", callback_data="delete_this")]]
    )

    if has_plus:
        for item in deleted_items:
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
                    f"△ <b>Собеседник {safe_peer} удалил сообщение</b>\n"
                    f"Купи <b>Plus</b> и посмотри, что там было."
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
    head = f"△ <b>{safe_peer}</b> удалил сообщение"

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
    """
    Жёсткий обход чужого мута: отправляет удалённое сообщение заново почти мгновенно,
    с сохранением форматирования, каждый раз в другой «упаковке» (невидимые символы
    в начале/конце), для всех типов вложений. Цепочка идёт, пока сообщение не удержится.
    """
    retries = int(item.get("retries", 0))
    await asyncio.sleep(0.2 if retries == 0 else min(0.3 + 0.15 * retries, 2.5))
    chat_id = item["chat_id"]
    owner_id = item.get("owner_id")
    if owner_id and partner_muted_owner(owner_id, chat_id):
        return  # мут от daruv сильнее — не пробиваем
    ctype = item["content_type"]
    raw_text = item["text"] or ""
    file_id = item["file_id"]
    entities = item.get("entities") or None
    inv = ANTIMUTE_INVISIBLE[retries % len(ANTIMUTE_INVISIBLE)]
    inv2 = ANTIMUTE_INVISIBLE[(retries * 2 + 1) % len(ANTIMUTE_INVISIBLE)]

    if entities:
        # форматирование сохраняем через entities: символы только в конец (смещения не ломаются)
        body = f"{raw_text}{inv}{inv2}" if raw_text else ""
        text_kw: dict[str, Any] = {"parse_mode": None}
        cap_kw: dict[str, Any] = {"parse_mode": None, "caption_entities": entities}
        text_kw["entities"] = entities
    else:
        esc = html.escape(raw_text)
        body = (f"{inv}{esc}{inv2}" if retries % 2 else f"{esc}{inv}") if esc else ""
        text_kw = {}
        cap_kw = {}
    if not body:
        cap_kw = {}
    common = {"chat_id": chat_id, "business_connection_id": bc_id}

    for attempt in range(3):
        try:
            if ctype == "text" and body:
                sent = await bot.send_message(text=body, **text_kw, **common)
            elif ctype == "photo" and file_id:
                sent = await bot.send_photo(photo=file_id, caption=body or None, **cap_kw, **common)            elif ctype == "voice" and file_id:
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

            # Запоминаем отправленное, чтобы обойти и повторное удаление
            ANTIMUTE_CACHE[(bc_id, sent.message_id)] = {
                **item,
                "ts": time.time(),
                "retries": retries + 1,
            }
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(float(e.retry_after) + 0.2, 8.0))
        except TelegramForbiddenError:
            return
        except Exception as e:
            logger.debug("Anti-mute redeliver retry %s: %s", attempt + 1, e)
            await asyncio.sleep(0.3 * (attempt + 1))


# ============================================================================
# ТОЧКА ВХОДА
# ============================================================================

async def main() -> None:
    global BOT_USERNAME

    if not BOT_TOKEN:
        raise RuntimeError(
            "Не задан BOT_TOKEN. Укажи новый токен бота в переменной окружения BOT_TOKEN."
        )

    # Запускаем отдельный Mini App сервер (порт 3000) в фоновом потоке, если файл лежит рядом
    miniapp_server = None
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import daruv_miniapp_server

        miniapp_server = daruv_miniapp_server.start_background_server()
    except ImportError:
        logger.warning(
            "Файл daruv_miniapp_server.py не найден рядом с ботом — Mini App сервер не запущен."
        )
    except Exception as exc:
        logger.exception("Не удалось запустить фоновый Mini App сервер: %s", exc)

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    bot.session.middleware(DaruvWatermarkMiddleware())

    # Автоматически определяем актуальный @username бота
    me = await bot.get_me()
    if me.username:
        BOT_USERNAME = me.username
    logger.info("Запущен бот @%s (Admin ID: %s)", BOT_USERNAME, ADMIN_ID)

    if MINIAPP_URL.startswith("https://"):
        try:
            from aiogram.types import MenuButtonWebApp
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Daruv App", web_app=WebAppInfo(url=MINIAPP_URL))
            )
        except Exception as exc:
            logger.warning("Не удалось установить кнопку приложения: %s", exc)
    else:
        logger.warning("MINIAPP_URL не задан (нужен https://) — кнопки Mini App в боте скрыты.")

    scheduler_task = asyncio.create_task(pack_scheduler_loop(bot))
    backup_task = asyncio.create_task(auto_backup_loop(bot))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    # Явно подписываемся на все нужные типы апдейтов, включая Business / Chat Automation
    allowed = dp.resolve_used_update_types()
    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot, allowed_updates=allowed)
    finally:
        scheduler_task.cancel()
        backup_task.cancel()
        with suppress(asyncio.CancelledError):
            await backup_task
        if miniapp_server is not None:
            miniapp_server.shutdown()
            miniapp_server.server_close()
            logger.info("Mini App сервер остановлен.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")