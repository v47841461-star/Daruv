"""Deployment validation with standard-library imports only. Never print secret values."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import urlsplit

from daruv_storage import MARKER, StorageError, resolve_storage_paths, validate_database

# Compatibility only for the original installation. Never transfer its privileges to another bot.
_ORIGINAL_ADMIN = 8716189150


def admin_id(env=None) -> int:
    env = os.environ if env is None else env
    raw = env.get("DARUV_ADMIN_ID", "").strip()
    if not raw:
        return _ORIGINAL_ADMIN
    if not re.fullmatch(r"[1-9][0-9]{0,15}", raw) or int(raw) >= 1 << 52:
        raise ValueError(
            "DARUV_ADMIN_ID должен содержать числовой Telegram ID владельца."
        )
    return int(raw)


def require_owner(username: str, env=None) -> None:
    env = os.environ if env is None else env
    if (
        not env.get("DARUV_ADMIN_ID", "").strip()
        and username.strip().lstrip("@").lower() != "daruv_bot"
    ):
        raise RuntimeError(
            "Укажи DARUV_ADMIN_ID для своего бота. Старый администратор действует только для @daruv_bot."
        )
    admin_id(env)


def https_base(raw: str) -> str:
    """A public origin or mount path supplied by the administrator, never a request header."""
    raw = raw.strip().rstrip("/")
    try:
        p = urlsplit(raw)
        if (
            p.scheme != "https"
            or not p.hostname
            or p.username is not None
            or p.password is not None
            or p.port == 0
            or p.query
            or p.fragment
            or re.search(r"[\\\s?#\x00-\x1f\x7f]", raw)
        ):
            return ""
    except ValueError:
        return ""
    return raw


def check_storage(env, project):
    paths = resolve_storage_paths(project_dir=project, environ=env)
    if paths.db_path.is_file():
        validate_database(paths.db_path)
        return "Текущая база Daruv прошла проверку SQLite."
    if (paths.data_dir / MARKER).exists() or any(
        os.path.lexists(str(paths.db_path) + s)
        for s in ("", "-wal", "-shm", "-journal")
    ):
        raise StorageError("Lost or ambiguous data")
    candidates = (
        [paths.legacy_path]
        if paths.legacy_path
        else list(
            dict.fromkeys(
                f.resolve()
                for f in (
                    paths.project_dir / "daruv.db",
                    paths.project_dir / "daruv_bot.db",
                    paths.data_dir / "daruv_bot.db",
                )
                if f.is_file() and f.resolve() != paths.db_path
            )
        )
    )
    if len(candidates) > 1:
        raise StorageError("Ambiguous legacy databases")
    if candidates:
        validate_database(candidates[0])
        return "Проверена старая база. При запуске будет создана её копия для Daruv."
    if paths.require_existing or env.get("DARUV_ALLOW_NEW_DATABASE") != "1":
        raise StorageError("No database")
    return "Разрешено первое создание пустой базы. Проверка не создаёт её."


def preflight(env=None, project: Path | None = None) -> int:
    env = os.environ if env is None else env
    project = project or Path(__file__).resolve().parent
    issues, tips = [], []
    if sys.version_info < (3, 11):
        issues.append("Нужен Python 3.11 или новее.")
    try:
        if not (3, 34, 0) <= tuple(map(int, version("aiogram").split(".")[:3])) < (4,):
            raise ValueError
    except (ValueError, PackageNotFoundError):
        issues.append("Установи aiogram из requirements.txt.")
    missing = []
    for package in (
        "Pillow",
        "gTTS",
        "deep-translator",
        "SpeechRecognition",
        "imageio-ffmpeg",
        "yt-dlp",
    ):
        try:
            version(package)
        except PackageNotFoundError:
            missing.append(package)
    if missing:
        tips.append("Для всех медиафункций установи " + ", ".join(missing) + ".")
    if not re.fullmatch(
        r"[1-9][0-9]{3,19}:[a-zA-Z0-9_-]{20,128}", env.get("BOT_TOKEN", "").strip()
    ):
        issues.append("Добавь BOT_TOKEN в секреты хостинга.")
    try:
        require_owner(env.get("BOT_USERNAME", "daruv_bot"), env)
        if not env.get("DARUV_ADMIN_ID", "").strip():
            tips.append(
                "Используется администратор исходного Daruv. Рекомендуется задать DARUV_ADMIN_ID явно."
            )
    except (ValueError, RuntimeError) as err:
        issues.append(str(err))
    url = env.get("MINIAPP_URL", env.get("PUBLIC_BASE_URL", "")).strip()
    if url and not https_base(url):
        issues.append(
            "MINIAPP_URL должен быть публичным HTTPS-адресом без логина, параметров и фрагмента."
        )
    if not url:
        tips.append("Без MINIAPP_URL не будет кнопок Mini App в Telegram.")
    if (
        not re.fullmatch(r"[1-9][0-9]{0,4}", env.get("PORT", "3000"))
        or int(env.get("PORT", "3000")) > 65535
    ):
        issues.append("Выбери PORT от 1 до 65535.")
    if not (env.get("DARUV_DATA_DIR", "").strip() or env.get("DATA_DIR", "").strip()):
        tips.append("Проверь, что каталог data находится на постоянном диске.")
    if (
        env.get("DARUV_REQUIRE_EXISTING_DB")
        == env.get("DARUV_ALLOW_NEW_DATABASE")
        == "1"
    ):
        tips.append(
            "DARUV_REQUIRE_EXISTING_DB имеет приоритет. Создание новой базы запрещено."
        )
    try:
        print(check_storage(env, project))
    except (StorageError, OSError, sqlite3.Error, ValueError):
        issues.append(
            "Проверь DARUV_DATA_DIR, DB_PATH и резервную копию. Только для новой установки разреши DARUV_ALLOW_NEW_DATABASE=1."
        )
    for tip in tips:
        print("• " + tip)
    for issue in issues:
        print("✕ " + issue)
    if not issues:
        print(
            "Настройки прошли локальную проверку. Telegram и доступность HTTPS не проверялись."
        )
    return int(bool(issues))
