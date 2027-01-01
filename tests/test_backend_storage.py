"""Offline exercises for initial setup, backups, recovery and concurrent writes."""

import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import daruv_storage as storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.paths = self.paths_for("live")
        self.db = storage.connect_database(self.paths, allow_create=True)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE users (user_id INTEGER PRIMARY KEY, plus_until INTEGER);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO users VALUES (1, -1);
        """)
        storage.mark_database_ready(self.paths)

    def paths_for(self, name):
        return storage.resolve_storage_paths(project_dir=self.root, environ={"DATA_DIR": name})

    def test_live_backup_restores_wal_and_assets_without_staging_copies(self):
        media = self.paths.media_dir / "nested" / "аватар.png"
        media.parent.mkdir(parents=True)
        media.write_bytes(b"placeholder")
        music = storage.commit_music_upload(self.paths, b"ID3demo", "audio/mpeg", "Test", 222)
        with self.db:
            self.db.execute("INSERT INTO users VALUES(2, 123)")
            self.db.execute("INSERT INTO settings VALUES ('photo_menu','one')")
            self.db.execute("INSERT INTO settings VALUES ('menu_photo_id','two')")
        self.assertTrue(Path(str(self.paths.db_path) + "-wal").is_file())
        with patch.object(storage, "_copy_assets", side_effect=AssertionError("assets must stream")):
            backup = storage.create_backup(self.paths)
        self.assertIsNotNone(backup)
        self.assertIsNone(storage.create_backup(self.paths))
        self.assertTrue(storage.is_backup_filename(backup.name))
        with zipfile.ZipFile(backup) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(zf.read("media/nested/аватар.png"), b"placeholder")
            self.assertEqual(len(json.loads(zf.read("manifest.json"))["files"]), 3)
        restored = self.paths_for("restored")
        storage.restore_backup(restored, backup)
        with closing(storage.connect_database(restored)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
            restored_music = storage.music_metadata(restored, conn=db)
            self.assertEqual(restored_music["path"].name, music["path"].name)
            self.assertEqual(restored_music["path"].read_bytes(), b"ID3demo")
        self.assertEqual((restored.media_dir / "nested" / "аватар.png").read_bytes(), b"placeholder")
        status = storage.storage_status(self.paths)
        self.assertEqual(status["integrity"], "ok")
        self.assertEqual(status["active_subscriptions"], 1)
        self.assertEqual(status["custom_photos"], 1)
        self.assertTrue(status["music"])
        self.assertFalse(status["needs_backup"])
        if os.name == "posix":
            for private_file in (self.paths.db_path, backup, restored.db_path, restored_music["path"]):
                self.assertEqual(private_file.stat().st_mode & 0o077, 0)
        with self.assertRaises(storage.StorageError):
            storage.restore_backup(restored, backup)

    def test_retention_preserves_new_archive_even_when_old_clock_is_ahead(self):
        old = storage.create_backup(self.paths)
        os.utime(old, (2_200_000_000, 2_200_000_000))
        latest = storage.create_backup(self.paths, retain=1)
        self.assertIsNotNone(latest)
        self.assertTrue(latest.is_file())
        self.assertFalse(old.exists())
        self.assertEqual(len(storage.list_backups(self.paths)), 1)

    def test_unrestorable_backups_never_rotate_valid_files(self):
        valid = storage.create_backup(self.paths)
        for key, limit in (("BACKUP_MAX_ENTRIES", 1), ("BACKUP_MAX_BYTES", 10), ("BACKUP_MAX_MANIFEST", 8)):
            with (
                self.subTest(key=key),
                patch.object(storage, key, limit),
                self.assertRaises(storage.StorageError),
            ):
                storage.create_backup(self.paths, force=True, retain=1)
        self.assertTrue(valid.is_file())
        self.assertEqual([x["name"] for x in storage.list_backups(self.paths)], [valid.name])

    def test_nonempty_target_and_orphaned_sidecars_are_never_overwritten(self):
        valid = storage.create_backup(self.paths)
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(suffix=suffix):
                dest = self.paths_for("orphan" + suffix)
                dest.data_dir.mkdir()
                orphan = Path(str(dest.db_path) + suffix)
                orphan.write_bytes(b"old data")
                with self.assertRaises(storage.StorageError):
                    storage.prepare_storage(dest, allow_create=True)
                with self.assertRaises(storage.StorageError):
                    storage.connect_database(dest, allow_create=True)
                with self.assertRaises(storage.StorageError):
                    storage.restore_backup(dest, valid)
                self.assertEqual(orphan.read_bytes(), b"old data")
                self.assertFalse(dest.db_path.exists())

    def test_existing_storage_never_silently_reinitialized(self):
        dest = self.paths_for("established")
        dest.data_dir.mkdir()
        (dest.data_dir / storage.MARKER).write_text("{}")
        with self.assertRaises(storage.StorageError):
            storage.prepare_storage(dest, allow_create=True)
        with self.assertRaises(storage.StorageError):
            storage.connect_database(dest, allow_create=True)
        self.assertFalse(dest.db_path.exists())
        for value in ("uploads/db.sqlite", "media/db", "daruv_music/db", "../other/db", "backups"):
            with self.subTest(value=value), self.assertRaises(storage.StorageError):
                storage.resolve_storage_paths(
                    project_dir=self.root, environ={"DATA_DIR": "live", "DB_PATH": value}
                )

    def test_database_deadline_respects_caller(self):
        with closing(storage.connect_database(self.paths, timeout=1.25)) as conn:
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 1250)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2)

    def test_failed_and_repeated_music_uploads_preserve_atomicity(self):
        previous = storage.commit_music_upload(self.paths, b"ID3one", "audio/mpeg", "One", 900)
        with (
            patch.object(storage, "connect_database", side_effect=sqlite3.OperationalError("unavailable")),
            self.assertRaises(sqlite3.OperationalError),
        ):
            storage.commit_music_upload(self.paths, b"ID3lost", "audio/mpeg", "Lost", 901)
        self.assertEqual(storage.music_metadata(self.paths), previous)
        current = storage.commit_music_upload(self.paths, b"ID3two", "audio/mpeg", "Two", 899)
        self.assertEqual(current["v"], 901)
        self.assertEqual(len(list(self.paths.music_dir.iterdir())), 2)
        storage.delete_music_upload(self.paths)
        self.assertIsNone(storage.music_metadata(self.paths))
        self.assertFalse(any(self.paths.music_dir.iterdir()))

    @unittest.skipUnless(os.name == "posix", "requires file symlinks")
    def test_migration_and_music_do_not_follow_asset_symlinks(self):
        other = self.root / "outside"
        other.mkdir()
        (other / "track.bin").write_bytes(b"private")
        self.paths.music_dir.symlink_to(other, target_is_directory=True)
        with self.assertRaises(storage.StorageError):
            storage.commit_music_upload(self.paths, b"ID3", "audio/mpeg", "One", 15)
        with self.assertRaises(storage.StorageError):
            storage.create_backup(self.paths)
        storage.delete_music_upload(self.paths)
        self.assertEqual((other / "track.bin").read_bytes(), b"private")
        self.paths.music_dir.unlink()
        self.paths.media_dir.mkdir()
        (self.paths.media_dir / "record").write_bytes(b"test")
        dest = self.paths_for("destination")
        dest.data_dir.mkdir()
        dest.media_dir.symlink_to(other, target_is_directory=True)
        with self.assertRaises(storage.StorageError):
            storage.migrate_database(dest, self.paths.db_path)
        self.assertFalse((other / "record").exists())
        self.assertFalse(dest.db_path.exists())

    def test_tampered_and_malformed_manifests_do_not_publish_data(self):
        original = storage.create_backup(self.paths)
        with zipfile.ZipFile(original) as archive:
            contents = archive.read("database.sqlite3")
            manifest = json.loads(archive.read("manifest.json"))
        entry = manifest["files"][0]
        bad_manifests = [
            [],
            {},
            {"files": {}},
            {**manifest, "files": [None]},
            {**manifest, "files": [entry, entry]},
            {**manifest, "files": [{**entry, "size": 1}]},
            {**manifest, "files": [{**entry, "sha256": "0" * 64}]},
        ]
        for i, bad in enumerate(bad_manifests):
            invalid = self.root / f"bad-{i}.zip"
            with zipfile.ZipFile(invalid, "w") as zf:
                zf.writestr("database.sqlite3", contents)
                zf.writestr("manifest.json", json.dumps(bad))
            dest = self.paths_for(f"recovery-{i}")
            with self.subTest(case=i), self.assertRaises(storage.StorageError):
                storage.restore_backup(dest, invalid)
            self.assertFalse(dest.db_path.exists())
            self.assertFalse((dest.data_dir / storage.MARKER).exists())

    def test_asset_paths_require_canonical_members(self):
        for name in (
            "/uploads/data",
            "uploads/../x",
            "media//bad",
            "media/./bad",
            ".",
            "uploads",
            "media/x:y",
            "media\\x",
            "database.sqlite3/other",
        ):
            with self.subTest(name=name), self.assertRaises(storage.StorageError):
                storage._backup_member(name)


if __name__ == "__main__":
    unittest.main()
