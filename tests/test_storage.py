"""Storage regression tests use synthetic data only; no Telegram/network calls."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from daruv_storage import (
    MARKER, StorageError, commit_music_upload, connect_database, create_backup,
    delete_music_upload, list_backups, music_metadata,
    mark_database_ready, migrate_database, prepare_storage, resolve_storage_paths,
    restore_backup, storage_lock, storage_status,
)


def make_database(path: Path, *, wal: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.executescript("""
        CREATE TABLE users(user_id INTEGER PRIMARY KEY, plus_until INTEGER, balance INTEGER);
        CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE cached_messages(message_id INTEGER PRIMARY KEY, file_id TEXT);
        INSERT INTO users VALUES (8716189150, -1, 120), (9876543210, 4102444800, 42);
        INSERT INTO settings VALUES ('photo_menu', 'telegram-file-id-unchanged'),
            ('photo_mute', 'mute-file-id-unchanged'), ('music_name', 'first track');
        INSERT INTO cached_messages VALUES (123, 'telegram-cached-photo');
    """)
    conn.commit()
    return conn


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "checkout"
        self.project.mkdir()
        self.data = self.root / "persistent"
        self.paths = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.data)})

    def fixture(self):
        conn = make_database(self.paths.db_path)
        conn.execute("INSERT INTO settings VALUES ('music_type', 'audio/mpeg')")
        conn.commit()
        conn.close()
        self.paths.music_dir.mkdir()
        (self.paths.music_dir / "track.bin").write_bytes(b"complete-music-file")
        mark_database_ready(self.paths)

    def check_data(self, path):
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute("SELECT plus_until,balance FROM users WHERE user_id=8716189150").fetchone(), (-1, 120))
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='photo_menu'").fetchone()[0], "telegram-file-id-unchanged")
            self.assertEqual(conn.execute("SELECT file_id FROM cached_messages").fetchone()[0], "telegram-cached-photo")

    def test_relative_paths_use_one_persistent_directory(self):
        paths = resolve_storage_paths(project_dir=self.project, environ={
            "DATA_DIR": str(self.data), "DB_PATH": "daruv.db", "BACKUP_DIR": "snapshots"})
        self.assertEqual(paths.db_path, self.data / "daruv.db")
        self.assertEqual(paths.backup_dir, self.data / "snapshots")
        with self.assertRaises(StorageError):
            resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.data), "DB_PATH": str(self.project / "daruv.db")})
        unsafe = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.data),
            "DB_PATH": str(self.project / "daruv.db"), "DARUV_ALLOW_EPHEMERAL_DB": "1"})
        self.assertFalse(storage_status(unsafe)["configured_for_persistence"])

    def test_missing_existing_installation_never_becomes_empty(self):
        with self.assertRaises(StorageError):
            prepare_storage(self.paths)
        with self.assertRaises(StorageError):
            connect_database(self.paths)
        self.assertFalse(self.paths.db_path.exists())
        prepare_storage(self.paths, allow_create=True)
        make_database(self.paths.db_path).close()
        mark_database_ready(self.paths)
        self.paths.db_path.unlink()
        with self.assertRaises(StorageError):
            prepare_storage(self.paths, allow_create=True)
        self.assertFalse(self.paths.db_path.exists())

    def test_strict_flag_beats_new_install_flag(self):
        paths = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.data), "DARUV_REQUIRE_EXISTING_DB": "1"})
        with self.assertRaises(StorageError):
            prepare_storage(paths, allow_create=True)

    def test_legacy_migration_preserves_wal_users_photos_and_music(self):
        source = self.project / "daruv.db"
        conn = make_database(source, wal=True)
        self.addCleanup(conn.close)
        conn.execute("INSERT INTO users VALUES (99, 4102444800, 999)")
        conn.commit()
        (self.project / "daruv_music").mkdir()
        (self.project / "daruv_music" / "track.bin").write_bytes(b"legacy-song")
        prepare_storage(self.paths)
        self.check_data(self.paths.db_path)
        with sqlite3.connect(self.paths.db_path) as restored:
            self.assertEqual(restored.execute("SELECT balance FROM users WHERE user_id=99").fetchone()[0], 999)
        self.assertEqual((self.paths.music_dir / "track.bin").read_bytes(), b"legacy-song")
        self.assertTrue(source.is_file())
        self.assertTrue((self.data / MARKER).is_file())

    def test_existing_database_wins_never_overwritten(self):
        self.fixture()
        source = self.project / "daruv.db"
        make_database(source).close()
        with sqlite3.connect(self.paths.db_path) as conn:
            conn.execute("UPDATE users SET balance=777 WHERE user_id=8716189150")
        prepare_storage(self.paths)
        with self.assertRaises(StorageError):
            migrate_database(self.paths, source)
        with sqlite3.connect(self.paths.db_path) as conn:
            self.assertEqual(conn.execute("SELECT balance FROM users WHERE user_id=8716189150").fetchone()[0], 777)

    def test_ambiguous_or_invalid_legacy_database_fails_closed(self):
        make_database(self.project / "daruv.db").close()
        make_database(self.project / "daruv_bot.db").close()
        with self.assertRaises(StorageError):
            prepare_storage(self.paths)
        self.assertFalse(self.paths.db_path.exists())
        (self.project / "daruv_bot.db").unlink()
        (self.project / "daruv.db").write_bytes(b"not a SQLite database")
        with self.assertRaises((StorageError, sqlite3.DatabaseError)):
            prepare_storage(self.paths)
        self.assertFalse(self.paths.db_path.exists())

    def test_complete_backup_recovers_after_checkout_removed(self):
        self.fixture()
        archive = create_backup(self.paths, force=True)
        downloaded = self.root / "downloaded.zip"
        shutil.copyfile(archive, downloaded)
        shutil.rmtree(self.project)
        shutil.rmtree(self.data)
        restored = resolve_storage_paths(project_dir=self.root / "new-checkout", environ={"DATA_DIR": str(self.root / "new-volume")})
        restore_backup(restored, downloaded)
        self.check_data(restored.db_path)
        self.assertEqual((restored.music_dir / "track.bin").read_bytes(), b"complete-music-file")
        self.assertEqual(storage_status(restored)["custom_photos"], 2)
        self.assertEqual(storage_status(restored)["active_subscriptions"], 2)

    def test_backup_captures_wal_not_only_main_file(self):
        conn = make_database(self.paths.db_path, wal=True)
        self.addCleanup(conn.close)
        conn.execute("INSERT INTO users VALUES (33,-1,333)")
        conn.commit()
        archive = create_backup(self.paths, force=True)
        restored = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.root / "restored")})
        restore_backup(restored, archive)
        with sqlite3.connect(restored.db_path) as result:
            self.assertEqual(result.execute("SELECT balance FROM users WHERE user_id=33").fetchone()[0], 333)

    def test_restore_refuses_existing_data_and_wal(self):
        self.fixture()
        archive = create_backup(self.paths, force=True)
        with self.assertRaises(StorageError):
            restore_backup(self.paths, archive)
        self.check_data(self.paths.db_path)
        restored = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.root / "restored")})
        restored.data_dir.mkdir()
        Path(str(restored.db_path) + "-wal").write_bytes(b"uncheckpointed-data")
        with self.assertRaises(StorageError):
            restore_backup(restored, archive)
        self.assertFalse(restored.db_path.exists())

    def test_checksum_error_leaves_no_database(self):
        self.fixture()
        archive = create_backup(self.paths, force=True)
        broken = self.root / "broken.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(broken, "w") as dest:
            for name in source.namelist():
                dest.writestr(name, b"tampered" if name == "daruv_music/track.bin" else source.read(name))
        restored = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.root / "restored")})
        with self.assertRaises(StorageError):
            restore_backup(restored, broken)
        self.assertFalse(restored.db_path.exists())
        self.assertFalse((restored.music_dir / "track.bin").exists())

    def test_unsafe_archive_path_cannot_escape_restore_directory(self):
        archive = self.root / "unsafe.zip"
        with zipfile.ZipFile(archive, "w") as out:
            out.writestr("../escape", b"bad")
            out.writestr("manifest.json", json.dumps({"format": "daruv-backup", "version": 1,
                "files": [{"name": "../escape", "size": 3, "sha256": "bad"}]}))
        with self.assertRaises(StorageError):
            restore_backup(self.paths, archive)
        self.assertFalse((self.root / "escape").exists())
        self.assertFalse(self.paths.db_path.exists())

    def test_asset_conflict_stops_migration_without_overwriting(self):
        source = self.project / "daruv.db"
        make_database(source).close()
        (self.project / "daruv_music").mkdir()
        (self.project / "daruv_music" / "track.bin").write_bytes(b"source")
        self.paths.music_dir.mkdir(parents=True)
        target = self.paths.music_dir / "track.bin"
        target.write_bytes(b"current")
        with self.assertRaises(StorageError):
            migrate_database(self.paths, source)
        self.assertEqual(target.read_bytes(), b"current")
        self.assertFalse(self.paths.db_path.exists())

    def test_interrupted_asset_copy_leaves_no_partial_file(self):
        source = self.project / "daruv.db"
        make_database(source).close()
        (self.project / "daruv_music").mkdir()
        (self.project / "daruv_music" / "track.bin").write_bytes(b"complete-song")
        def partial_copy(_source, target):
            target.write(b"partial")
            raise OSError("simulated full disk")
        with patch("daruv_storage.shutil.copyfileobj", side_effect=partial_copy):
            with self.assertRaises(OSError):
                migrate_database(self.paths, source)
        self.assertFalse(self.paths.db_path.exists())
        self.assertFalse((self.paths.music_dir / "track.bin").exists())
        self.assertFalse(list(self.paths.music_dir.glob(".asset-*")))

    def test_custom_photo_status_understands_legacy_keys_once_per_slot(self):
        self.fixture()
        with sqlite3.connect(self.paths.db_path) as conn:
            conn.executemany("INSERT INTO settings VALUES (?,?)", [
                ("menu_photo_id", "same-menu-id"), ("connect_photo_id", "legacy-connect-id")])
        self.assertEqual(storage_status(self.paths)["custom_photos"], 3)

    def test_backup_interval_unique_names_and_retention(self):
        self.fixture()
        first = create_backup(self.paths, force=True, retain=2)
        self.assertIsNone(create_backup(self.paths))
        second = create_backup(self.paths, force=True, retain=2)
        third = create_backup(self.paths, force=True, retain=2)
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual(len(list_backups(self.paths)), 2)
        self.assertTrue(third.exists())

    def test_legacy_sqlite_backup_remains_recoverable(self):
        source = self.root / "old_backup.db"
        make_database(source).close()
        restore_backup(self.paths, source)
        self.check_data(self.paths.db_path)

    def test_music_change_and_backup_are_serialized(self):
        self.fixture()
        started = threading.Event()
        finished = threading.Event()
        result = []

        def backup():
            started.set()
            result.append(create_backup(self.paths, force=True))
            finished.set()

        with storage_lock(self.paths):
            worker = threading.Thread(target=backup)
            worker.start()
            started.wait(timeout=2)
            self.assertFalse(finished.wait(timeout=0.05))
            (self.paths.music_dir / "track.bin").write_bytes(b"second-song")
            with sqlite3.connect(self.paths.db_path) as conn:
                conn.execute("UPDATE settings SET value='second song' WHERE key='music_name'")
        worker.join(timeout=5)
        self.assertTrue(finished.is_set())
        restored = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.root / "restored")})
        restore_backup(restored, result[0])
        with sqlite3.connect(restored.db_path) as conn:
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='music_name'").fetchone()[0], "second song")
        self.assertEqual((restored.music_dir / "track.bin").read_bytes(), b"second-song")

    def deny_commits(self, paths, **kwargs):
        conn = connect_database(paths, **kwargs)
        conn.set_authorizer(lambda action, arg1, _arg2, _database, _trigger:
            sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and arg1 == "COMMIT" else sqlite3.SQLITE_OK)
        return conn

    def test_failed_music_commit_preserves_previous_file_and_metadata(self):
        self.fixture()
        before = music_metadata(self.paths)
        with patch("daruv_storage.connect_database", side_effect=self.deny_commits):
            with self.assertRaises(sqlite3.DatabaseError):
                commit_music_upload(self.paths, b"new-song", "audio/ogg", "new", 123)
        after = music_metadata(self.paths)
        self.assertEqual(after, before)
        self.assertEqual(after["path"].read_bytes(), b"complete-music-file")
        self.assertEqual(list(self.paths.music_dir.iterdir()), [self.paths.music_dir / "track.bin"])

    def test_failed_music_delete_commit_preserves_previous_file_and_metadata(self):
        self.fixture()
        before = music_metadata(self.paths)
        with patch("daruv_storage.connect_database", side_effect=self.deny_commits):
            with self.assertRaises(sqlite3.DatabaseError):
                delete_music_upload(self.paths)
        self.assertEqual(music_metadata(self.paths), before)
        self.assertTrue(before["path"].is_file())

    def test_versioned_music_is_bounded_and_restorable(self):
        self.fixture()
        for i in range(5):
            commit_music_upload(self.paths, f"song-{i}".encode(), "audio/mpeg", f"song {i}", i)
        files = list(self.paths.music_dir.glob("*.bin"))
        self.assertEqual(len(files), 2)
        current = music_metadata(self.paths)
        self.assertEqual((current["name"], current["path"].read_bytes()), ("song 4", b"song-4"))
        self.assertTrue(storage_status(self.paths)["music"])
        archive = create_backup(self.paths, force=True)
        restored = resolve_storage_paths(project_dir=self.project, environ={"DATA_DIR": str(self.root / "restored")})
        restore_backup(restored, archive)
        recovered = music_metadata(restored)
        self.assertEqual((recovered["name"], recovered["path"].read_bytes()), ("song 4", b"song-4"))
        delete_music_upload(self.paths)
        self.assertIsNone(music_metadata(self.paths))
        self.assertEqual(list(self.paths.music_dir.glob("*.bin")), [])


if __name__ == "__main__":
    unittest.main()
