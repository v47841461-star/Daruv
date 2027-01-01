"""Shared, dependency-free storage for the bot and Mini App.

Run ``python daruv_storage.py --help`` for offline migration and recovery.
The host must actually mount DATA_DIR on persistent storage; a directory name
alone is not a durability guarantee. No runtime data belongs in Git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

try:
    import fcntl
except ImportError:  # Development on Windows; BotHost is Linux.
    fcntl = None

logger = logging.getLogger("daruv.storage")
BACKUP_RE = re.compile(r"daruv_\d{8}_\d{6}(?:_[0-9a-f]{8})?\.(?:db|zip)\Z")
MUSIC_RE = re.compile(r"track(?:_[0-9a-f]{32})?\.bin\Z")
MARKER = ".daruv-storage.json"
ASSET_DIRS = ("daruv_music", "media", "uploads")
BACKUP_MAX_ENTRIES = 10_000
BACKUP_MAX_MANIFEST = 4 * 1024 * 1024
BACKUP_MAX_BYTES = 8 * 1024**3
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class StorageError(RuntimeError):
    """Actionable startup or recovery error; never fall back to an empty DB."""


@dataclass(frozen=True)
class StoragePaths:
    project_dir: Path
    data_dir: Path
    db_path: Path
    backup_dir: Path
    configured_for_persistence: bool
    require_existing: bool = False
    legacy_path: Path | None = None

    @property
    def music_dir(self) -> Path:
        return self.data_dir / "daruv_music"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


def _absolute(value: str | Path, relative_to: Path) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else relative_to / path).resolve()


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def resolve_storage_paths(
    *, project_dir: Path | str | None = None, environ: Mapping[str, str] | None = None
) -> StoragePaths:
    """Resolve once in both processes, independently of their working directory.

    Relative DB_PATH/BACKUP_DIR values are relative to the data directory.
    Absolute DB_PATH is accepted, but cannot escape an explicitly configured
    data directory unless DARUV_ALLOW_EPHEMERAL_DB=1 is deliberately set.
    """
    env = os.environ if environ is None else environ
    project = Path(project_dir or Path(__file__).parent).resolve()
    configured = env.get("DARUV_DATA_DIR", "").strip() or env.get("DATA_DIR", "").strip()
    data = _absolute(configured or "data", project)
    database = _absolute(env.get("DB_PATH", "").strip() or "daruv.db", data)
    backups = _absolute(env.get("BACKUP_DIR", "").strip() or "backups", data)
    if any(_inside(path, data / folder) for folder in ASSET_DIRS for path in (backups, database)):
        raise StorageError("DB_PATH and BACKUP_DIR must be outside music/media/uploads")
    if database in (data, backups) or _inside(backups, database):
        raise StorageError("DB_PATH must name a database file separate from the backup directory")
    if configured and not _inside(database, data) and env.get("DARUV_ALLOW_EPHEMERAL_DB") != "1":
        raise StorageError(
            f"DB_PATH points outside persistent DATA_DIR: {database}. "
            f"Before rebuilding, migrate the existing database to {data / 'daruv.db'} "
            "and set DB_PATH=daruv.db. See README.md."
        )
    legacy = env.get("LEGACY_DB_PATH", "").strip()
    return StoragePaths(
        project,
        data,
        database,
        backups,
        bool(configured) and _inside(database, data),
        env.get("DARUV_REQUIRE_EXISTING_DB") == "1",
        _absolute(legacy, project) if legacy else None,
    )


@contextmanager
def storage_lock(paths: StoragePaths):
    """Serialize migration/backup and music+metadata changes; do not nest."""
    paths.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = str(paths.data_dir)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock, open(paths.data_dir / ".storage.lock", "a+b") as handle:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_connection(path: Path) -> sqlite3.Connection:
    if not path.is_file() or path.stat().st_size == 0:
        raise StorageError(f"Database is missing or empty: {path}")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)


def validate_database(path: Path | str) -> None:
    """Validate the actual snapshot, including the minimum Daruv schema."""
    path = Path(path).resolve()
    conn = _read_connection(path)
    try:
        check = conn.execute("PRAGMA integrity_check").fetchall()
        if check != [("ok",)]:
            raise StorageError(f"SQLite integrity check failed: {path}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "settings"}.issubset(tables):
            raise StorageError(f"Not a Daruv database (users/settings tables missing): {path}")
    finally:
        conn.close()


def _snapshot(source: Path, destination: Path) -> None:
    """SQLite online backup includes committed WAL data, unlike copying .db."""
    with (
        closing(_read_connection(source)) as source_conn,
        closing(sqlite3.connect(destination, timeout=30)) as target_conn,
    ):
        os.chmod(destination, 0o600)
        deadline = time.monotonic() + 30

        def progress(_status, _remaining, _total):
            if time.monotonic() > deadline:
                raise StorageError("Database backup timed out; retry after pending writes finish")

        source_conn.backup(target_conn, pages=256, sleep=0.05, progress=progress)
        target_conn.commit()
        # A standalone snapshot must not depend on copied or newly created WAL files.
        target_conn.execute("PRAGMA journal_mode=DELETE")
    validate_database(destination)
    with open(destination, "rb") as handle:
        os.fsync(handle.fileno())


def _fsync_dir(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _publish_new(source: Path, target: Path) -> None:
    """Atomic publication that cannot replace an existing destination."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except FileExistsError as exc:
        raise StorageError(f"Refusing to overwrite existing file: {target}") from exc
    _fsync_dir(target.parent)


def _write_marker(paths: StoragePaths) -> None:
    payload = {
        "version": 1,
        "database": str(paths.db_path),
        "ready_at": datetime.now(UTC).isoformat(),
    }
    fd, name = tempfile.mkstemp(prefix=".marker-", dir=paths.data_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, paths.data_dir / MARKER)
        _fsync_dir(paths.data_dir)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(name)


def mark_database_ready(paths: StoragePaths) -> None:
    validate_database(paths.db_path)
    with storage_lock(paths):
        _write_marker(paths)


def _asset_files(root: Path) -> Iterator[Path]:
    """Only known data subdirectories; no links to files outside storage."""
    for folder in ASSET_DIRS:
        source = root / folder
        if source.is_symlink():
            raise StorageError(f"Runtime asset directory must not be a symlink: {source}")
        if not source.exists():
            continue
        if not source.is_dir():
            raise StorageError(f"Runtime asset path must be a directory: {source}")
        for entry in source.rglob("*"):
            if entry.is_symlink():
                raise StorageError(f"Runtime asset must not be a symlink: {entry}")
            if entry.is_file():
                yield entry


def _copy_assets(source_dir: Path, destination_dir: Path) -> list[Path]:
    """Copy only known runtime assets. Never follow symlinks or overwrite."""
    written: list[Path] = []
    try:
        for entry in _asset_files(source_dir):
            target = destination_dir / entry.relative_to(source_dir)
            if target.resolve() != target:
                raise StorageError(f"Runtime asset destination must not contain symlinks: {target}")
            if target == entry:
                continue
            if target.exists():
                if _digest(entry) == _digest(target):
                    continue
                raise StorageError(f"Different existing asset; migration stopped: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=".asset-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as dst, open(entry, "rb") as src:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
                _publish_new(Path(temp_name), target)
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(temp_name)
            written.append(target)
        return written
    except Exception:
        for path in reversed(written):
            with suppress(FileNotFoundError):
                path.unlink()
        raise


def _assert_fresh_target(paths: StoragePaths) -> None:
    """Don't let SQLite replay journals from a lost DB into a fresh file."""
    if any(os.path.lexists(str(paths.db_path) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise StorageError(
            f"Database or sidecar already exists: {paths.db_path}. Use an empty storage directory."
        )


def _migrate_locked(paths: StoragePaths, source: Path) -> None:
    _assert_fresh_target(paths)
    paths.db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".migrate-", dir=paths.db_path.parent) as temp:
        snapshot = Path(temp) / "database.sqlite3"
        _snapshot(source, snapshot)
        written = _copy_assets(source.parent, paths.data_dir)
        try:
            _publish_new(snapshot, paths.db_path)
        except Exception:
            for asset in reversed(written):
                with suppress(FileNotFoundError):
                    asset.unlink()
            raise
    _write_marker(paths)
    logger.info("Daruv database migrated to %s; source retained", paths.db_path)


def migrate_database(paths: StoragePaths, source: Path | str) -> None:
    """Explicit, non-destructive migration; retain source and refuse overwrite."""
    source = Path(source).resolve()
    if source == paths.db_path:
        mark_database_ready(paths)
        return
    with storage_lock(paths):
        _migrate_locked(paths, source)


def prepare_storage(paths: StoragePaths, *, allow_create: bool = False) -> None:
    """Validate/migrate before application schema initialization.

    Existing destination always wins. Ambiguous source files require an explicit
    LEGACY_DB_PATH. An established installation never silently becomes empty.
    """
    with storage_lock(paths):
        if paths.db_path.exists():
            validate_database(paths.db_path)
            return
        _assert_fresh_target(paths)
        if (paths.data_dir / MARKER).exists():
            raise StorageError(
                "Daruv database disappeared from established storage. Restore a backup; refusing to create an empty database."
            )
        if paths.legacy_path is not None:
            candidates = [paths.legacy_path]
            if not paths.legacy_path.is_file():
                raise StorageError(f"LEGACY_DB_PATH does not exist: {paths.legacy_path}")
        else:
            candidates = list(
                dict.fromkeys(
                    p.resolve()
                    for p in (
                        paths.project_dir / "daruv.db",
                        paths.project_dir / "daruv_bot.db",
                        paths.data_dir / "daruv_bot.db",
                    )
                    if p.is_file() and p.resolve() != paths.db_path
                )
            )
        if len(candidates) > 1:
            raise StorageError(
                "Multiple legacy databases found. Set LEGACY_DB_PATH to the verified live database; no automatic merge was attempted."
            )
        if candidates:
            _migrate_locked(paths, candidates[0])
        elif paths.require_existing or not allow_create:
            raise StorageError(
                f"Existing Daruv database required at {paths.db_path}. Restore or migrate it before starting."
            )
        else:
            paths.db_path.parent.mkdir(parents=True, exist_ok=True)
            logger.warning(
                "New Daruv database will be initialized at %s. For an existing installation set DARUV_REQUIRE_EXISTING_DB=1.",
                paths.db_path,
            )
    if not paths.configured_for_persistence:
        logger.warning(
            "DATA_DIR is not configured. Local directory %s requires a persistent host mount.", paths.data_dir
        )


def connect_database(
    paths: StoragePaths, *, allow_create: bool = False, check_same_thread: bool = True, timeout: float = 30
) -> sqlite3.Connection:
    """Allow a shorter SQLite lock deadline for interactive HTTP requests.

    Explicitly use rw (never rwc) on established installations. A DB disappearing
    between the initial path check and sqlite3.connect must not create a new DB.
    """
    if not paths.db_path.is_file():
        if not allow_create or paths.require_existing or (paths.data_dir / MARKER).exists():
            raise StorageError("Daruv database is unavailable; refusing to create a new empty database")
        _assert_fresh_target(paths)
        paths.db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(paths.db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    mode = "rw"
    conn = sqlite3.connect(
        paths.db_path.as_uri() + "?mode=" + mode,
        uri=True,
        timeout=timeout,
        check_same_thread=check_same_thread,
    )
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        return conn
    except Exception:
        conn.close()
        raise


def music_metadata(paths: StoragePaths, *, conn: sqlite3.Connection | None = None) -> dict | None:
    """One coherent pointer read. Hold storage_lock while opening/reading path.

    Metadata-only callers do not need a lock. Existing track.bin installations
    remain readable until their next upload changes the DB pointer.
    """
    if conn is None:
        with closing(_read_connection(paths.db_path)) as reader:
            return music_metadata(paths, conn=reader)
    values = dict(
        conn.execute(
            "SELECT key,value FROM settings WHERE key IN ('music_type','music_name','music_v','music_file')"
        )
    )
    if not values.get("music_type"):
        return None
    filename = values.get("music_file") or "track.bin"
    if not MUSIC_RE.fullmatch(filename):
        raise StorageError("Invalid music filename in database")
    path = paths.music_dir / filename
    if paths.music_dir.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        version = int(values.get("music_v") or 0)
    except (TypeError, ValueError) as exc:
        raise StorageError("Invalid music version in database") from exc
    return {
        "name": values.get("music_name") or "track",
        "v": version,
        "type": values["music_type"],
        "path": path,
    }


def _prune_music(paths: StoragePaths, keep: set[str]) -> None:
    """Only remove our known immutable files, after the DB commit succeeded."""
    if paths.music_dir.is_symlink() or not paths.music_dir.exists():
        return
    for path in paths.music_dir.iterdir():
        if MUSIC_RE.fullmatch(path.name) and path.name not in keep and not path.is_symlink():
            with suppress(OSError):
                path.unlink()
    _fsync_dir(paths.music_dir)


def commit_music_upload(paths: StoragePaths, data: bytes, content_type: str, name: str, version: int) -> dict:
    """Persist immutable audio first, then switch its DB pointer atomically.

    A failed commit leaves the previous song and metadata intact. A process
    crash before commit can leave an unused file, which the next successful
    upload removes. The current and previous song are retained, at most two.
    """
    with storage_lock(paths):
        if paths.music_dir.is_symlink():
            raise StorageError("Refusing to write music outside the data directory")
        paths.music_dir.mkdir(parents=True, exist_ok=True)
        previous = music_metadata(paths)
        if previous:
            version = max(version, previous["v"] + 1)
        filename = f"track_{uuid.uuid4().hex}.bin"
        path = paths.music_dir / filename
        committed = False
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            _fsync_dir(paths.music_dir)
            conn = connect_database(paths)
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.executemany(
                        "INSERT INTO settings (key,value) VALUES (?,?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        [
                            ("music_type", content_type),
                            ("music_name", name),
                            ("music_v", str(version)),
                            ("music_file", filename),
                        ],
                    )
                committed = True
            finally:
                conn.close()
        except Exception:
            if not committed:
                with suppress(OSError):
                    path.unlink()
            raise
        keep = {filename}
        if previous is not None:
            keep.add(previous["path"].name)
        # A cleanup failure must not report a successfully committed upload as failed.
        try:
            _prune_music(paths, keep)
        except OSError:
            logger.warning("Music committed; old-file cleanup will retry on next upload")
        return {"name": name, "v": int(version), "type": content_type, "path": path}


def delete_music_upload(paths: StoragePaths) -> None:
    """Commit the removal of the pointer before removing any audio file."""
    with storage_lock(paths):
        conn = connect_database(paths)
        try:
            with conn:
                conn.execute(
                    "DELETE FROM settings WHERE key IN ('music_type','music_name','music_v','music_file')"
                )
        finally:
            conn.close()
        try:
            _prune_music(paths, set())
        except OSError:
            logger.warning("Music deleted from catalog; old-file cleanup will retry on next upload")


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_backup_filename(name: str) -> bool:
    return bool(BACKUP_RE.fullmatch(name))


def list_backups(paths: StoragePaths, *, limit: int = 30) -> list[dict]:
    files = []
    if paths.backup_dir.is_dir():
        for path in paths.backup_dir.iterdir():
            if not is_backup_filename(path.name) or not path.is_file() or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                # A concurrent backup may have just rotated this file.
                continue
            files.append(
                {
                    "name": path.name,
                    "size": stat.st_size,
                    "size_mb": round(stat.st_size / 1024 / 1024, 2),
                    "created": datetime.fromtimestamp(stat.st_mtime, UTC).strftime(
                        "%d.%m.%Y %H:%M UTC"
                    ),
                    "timestamp": int(stat.st_mtime),
                    "_mtime_ns": stat.st_mtime_ns,
                    "complete": path.suffix == ".zip",
                }
            )
    files.sort(key=lambda item: (item["_mtime_ns"], item["name"]), reverse=True)
    for entry in files:
        entry.pop("_mtime_ns")
    return files[:limit]


def _backup_member(name: str) -> PurePosixPath:
    """Require a canonical, portable file path in the Daruv backup format."""
    path = PurePosixPath(name)
    if (
        name != path.as_posix()
        or path.is_absolute()
        or ".." in path.parts
        or any(c in name for c in ("\\", ":", "\0"))
        or (name != "database.sqlite3" and (len(path.parts) < 2 or path.parts[0] not in ASSET_DIRS))
    ):
        raise StorageError("Unsafe path in backup")
    return path


def _write_backup(archive: Path, snapshot: Path, root: Path) -> None:
    """Stream each asset once, computing checksums during compression.

    Don't publish or rotate backups if the result would exceed restore limits.
    The SQLite snapshot is the only full-size staged copy.
    """

    def members():
        yield "database.sqlite3", snapshot
        for source in _asset_files(root):
            yield source.relative_to(root).as_posix(), source

    entries = []
    total = 0
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as output:
        for name, source in members():
            _backup_member(name)
            if len(entries) + 2 > BACKUP_MAX_ENTRIES:
                raise StorageError("Too many files to create a restorable backup")
            digest = hashlib.sha256()
            with source.open("rb") as src:
                stat = os.fstat(src.fileno())
                total += stat.st_size
                if total > BACKUP_MAX_BYTES:
                    raise StorageError("Backup exceeds the recovery size limit")
                with output.open(name, "w", force_zip64=stat.st_size >= (1 << 30)) as dst:
                    for chunk in iter(lambda: src.read(1024 * 1024), b""):
                        dst.write(chunk)
                        digest.update(chunk)
                if src.tell() != stat.st_size or os.fstat(src.fileno()).st_mtime_ns != stat.st_mtime_ns:
                    raise StorageError(f"File changed during backup: {source}")
            entries.append({"name": name, "size": stat.st_size, "sha256": digest.hexdigest()})
        manifest = json.dumps(
            {
                "format": "daruv-backup",
                "version": 1,
                "created_at": datetime.now(UTC).isoformat(),
                "files": entries,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        if len(manifest) > BACKUP_MAX_MANIFEST or total + len(manifest) > BACKUP_MAX_BYTES:
            raise StorageError("Backup exceeds the recovery size limit")
        output.writestr("manifest.json", manifest)


def create_backup(
    paths: StoragePaths, *, force: bool = False, interval_seconds: int = 86400, retain: int = 30
) -> Path | None:
    """Snapshot SQLite and runtime assets into one integrity-checked ZIP.

    Music writers must hold storage_lock for their file + metadata transaction.
    Other committed SQLite writes can continue while the online backup runs.
    """
    with storage_lock(paths):
        paths.backup_dir.mkdir(parents=True, exist_ok=True)
        existing = [f for f in list_backups(paths, limit=100000) if f["complete"]]
        if not force and existing and 0 <= time.time() - existing[0]["timestamp"] < interval_seconds:
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        final = paths.backup_dir / f"daruv_{stamp}_{uuid.uuid4().hex[:8]}.zip"
        with tempfile.TemporaryDirectory(prefix=".backup-", dir=paths.backup_dir) as temp:
            stage = Path(temp)
            _snapshot(paths.db_path, stage / "database.sqlite3")
            archive = stage / "bundle.zip"
            _write_backup(archive, stage / "database.sqlite3", paths.data_dir)
            os.chmod(archive, 0o600)
            with open(archive, "rb") as handle:
                os.fsync(handle.fileno())
            _publish_new(archive, final)
        # Delete only old complete archives, after the new archive is safely published.
        # Never prune the newly published file, even on a coarse or skewed clock.
        for entry in existing[max(0, retain - 1) :]:
            with suppress(OSError):
                (paths.backup_dir / entry["name"]).unlink()
        logger.info("Created complete Daruv backup: %s", final.name)
        return final


def _unpack_verified(archive: Path, stage: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        names = source.namelist()
        if len(names) != len(set(names)) or len(names) > BACKUP_MAX_ENTRIES:
            raise StorageError("Duplicate or excessive archive members")
        if "manifest.json" not in names or source.getinfo("manifest.json").file_size > BACKUP_MAX_MANIFEST:
            raise StorageError("Backup manifest missing or too large")
        try:
            manifest = json.loads(source.read("manifest.json"))
        except (ValueError, RecursionError) as exc:
            raise StorageError("Invalid backup manifest") from exc
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != "daruv-backup"
            or manifest.get("version") != 1
        ):
            raise StorageError("Unsupported backup format")
        files = manifest.get("files")
        if (
            not isinstance(files, list)
            or len(files) + 1 != len(names)
            or "database.sqlite3" not in names
            or any(
                not isinstance(e, dict)
                or not isinstance(e.get("name"), str)
                or type(e.get("size")) is not int
                or not isinstance(e.get("sha256"), str)
                for e in files
            )
            or set(names) != {"manifest.json", *(e["name"] for e in files)}
        ):
            raise StorageError("Backup manifest does not match archive")
        if sum(source.getinfo(name).file_size for name in names) > BACKUP_MAX_BYTES:
            raise StorageError("Backup exceeds the recovery size limit")
        for entry in files:
            name = entry["name"]
            path = _backup_member(name)
            if source.getinfo(name).file_size != entry["size"]:
                raise StorageError("Backup size mismatch")
            target = stage.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with source.open(name) as src, open(target, "xb") as dst:
                os.chmod(target, 0o600)
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    dst.write(chunk)
                    digest.update(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            if target.stat().st_size != entry["size"] or digest.hexdigest() != entry["sha256"]:
                raise StorageError("Backup checksum mismatch")
    validate_database(stage / "database.sqlite3")


def restore_backup(paths: StoragePaths, archive: Path | str) -> None:
    """Restore into empty storage only, with the application stopped.

    Existing DB/WAL files or different existing assets are never overwritten.
    A fresh directory is recommended for recovery; switch DATA_DIR afterwards.
    """
    archive = Path(archive).resolve()
    with storage_lock(paths):
        _assert_fresh_target(paths)
        paths.db_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".restore-", dir=paths.db_path.parent) as temp:
            stage = Path(temp)
            if zipfile.is_zipfile(archive):
                _unpack_verified(archive, stage)
            else:  # Legacy SQLite-only backups remain recoverable.
                _snapshot(archive, stage / "database.sqlite3")
            written = _copy_assets(stage, paths.data_dir)
            try:
                _publish_new(stage / "database.sqlite3", paths.db_path)
            except Exception:
                for asset in reversed(written):
                    with suppress(FileNotFoundError):
                        asset.unlink()
                raise
        _write_marker(paths)


def storage_status(paths: StoragePaths) -> dict:
    backups = list_backups(paths, limit=100000)
    complete = next((entry for entry in backups if entry["complete"]), None)
    status = {
        "configured_for_persistence": paths.configured_for_persistence,
        "database_exists": paths.db_path.is_file(),
        "integrity": "missing",
        "users": 0,
        "active_subscriptions": 0,
        "custom_photos": 0,
        "latest_backup": complete["timestamp"] if complete else None,
        "backup_count": len(backups),
        "music": False,
        "needs_backup": not complete or time.time() - complete["timestamp"] > 86400,
        "warning": None,
    }
    if not paths.configured_for_persistence:
        status["warning"] = (
            "Постоянный каталог DATA_DIR не настроен. Копии на диске приложения не защищают от пересборки."
        )
    if paths.db_path.is_file():
        try:
            validate_database(paths.db_path)
            conn = _read_connection(paths.db_path)
            try:
                status["integrity"] = "ok"
                status["users"] = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
                if "plus_until" in columns:
                    status["active_subscriptions"] = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE plus_until=-1 OR plus_until>?", (int(time.time()),)
                    ).fetchone()[0]
                photo_settings = dict(
                    conn.execute(
                        "SELECT key,value FROM settings WHERE value<>'' "
                        "AND (key GLOB 'photo_*' OR key IN ('connect_photo_id','menu_photo_id'))"
                    )
                )
                photo_slots = {key[6:] for key in photo_settings if key.startswith("photo_")}
                if photo_settings.get("connect_photo_id"):
                    photo_slots.add("connect")
                if photo_settings.get("menu_photo_id"):
                    photo_slots.add("menu")
                status["custom_photos"] = len(photo_slots)
            finally:
                conn.close()
            try:
                status["music"] = music_metadata(paths) is not None
            except StorageError:
                status["warning"] = (
                    "Настройки музыки некорректны. База цела; загруженный трек нужно проверить."
                )
        except (sqlite3.Error, StorageError):
            status["integrity"] = "error"
            status["warning"] = "Не удалось подтвердить целостность базы. Нужна проверка до обновления."
    return status


def main() -> None:
    parser = argparse.ArgumentParser(description="Daruv safe storage migration and backup (stdlib only)")
    parser.add_argument("--data-dir", help="Explicit persistent directory, e.g. /app/data")
    parser.add_argument("--db-path", help="Database path relative to data directory")
    parser.add_argument("--backup-dir", help="Backup directory relative to data directory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("backup")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("--source", required=True, help="Current live SQLite database")
    restore = sub.add_parser("restore")
    restore.add_argument("archive", help="Verified complete .zip or legacy .db backup")
    args = parser.parse_args()
    env = dict(os.environ)
    if args.data_dir:
        env["DARUV_DATA_DIR"] = args.data_dir
    if args.db_path:
        env["DB_PATH"] = args.db_path
    if args.backup_dir:
        env["BACKUP_DIR"] = args.backup_dir
    try:
        paths = resolve_storage_paths(environ=env)
        if args.command == "migrate":
            migrate_database(paths, args.source)
        elif args.command == "restore":
            restore_backup(paths, args.archive)
        elif args.command == "backup":
            print(create_backup(paths, force=True))
        else:
            print(
                json.dumps(
                    {
                        "database": str(paths.db_path),
                        "data_dir": str(paths.data_dir),
                        **storage_status(paths),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    except (StorageError, sqlite3.Error, OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Storage error: {exc}\n")


if __name__ == "__main__":
    main()
