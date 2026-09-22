import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import storage

@unittest.skipUnless(os.name == "posix", "POSIX descriptor traversal")
class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
    def tearDown(self):
        self.temporary.cleanup()
    def test_empty(self):
        result = storage.scan_folder(self.root)
        self.assertEqual(result.total_bytes, 0)
        self.assertFalse(result.partial)
    def test_sizes_and_groups(self):
        (self.root / "root.txt").write_bytes(b"a" * 3)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "report.txt").write_bytes(b"b" * 11)
        result = storage.scan_folder(self.root)
        self.assertEqual((result.total_bytes, result.files, result.folders), (14, 2, 1))
        self.assertEqual(result.groups[0], ("docs/", 11))
        self.assertEqual(result.largest[0], ("docs/report.txt", 11))
    def test_no_deletion_or_content_changes(self):
        target = self.root / "data"
        target.write_bytes(b"keep this content")
        before = target.stat().st_mtime_ns
        storage.scan_folder(self.root)
        self.assertEqual(target.read_bytes(), b"keep this content")
        self.assertEqual(target.stat().st_mtime_ns, before)
    def test_hidden_is_opt_in(self):
        (self.root / ".hidden").write_bytes(b"secret")
        self.assertEqual(storage.scan_folder(self.root).total_bytes, 0)
        self.assertEqual(storage.scan_folder(self.root, include_hidden=True).total_bytes, 6)
    def test_hidden_directory_is_opt_in(self):
        (self.root / ".config").mkdir()
        (self.root / ".config" / "data").write_bytes(b"hello")
        result = storage.scan_folder(self.root)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(result.files, 0)
    def test_symlink_file_is_not_followed(self):
        (self.root / "real").write_bytes(b"12345")
        (self.root / "link").symlink_to(self.root / "real")
        result = storage.scan_folder(self.root)
        self.assertEqual(result.total_bytes, 5)
        self.assertEqual(result.skipped, 1)
    def test_symlink_loop_is_not_followed(self):
        (self.root / "loop").symlink_to(self.root, target_is_directory=True)
        result = storage.scan_folder(self.root)
        self.assertEqual(result.files, 0)
        self.assertEqual(result.skipped, 1)
    def test_hardlinks_counted_once(self):
        (self.root / "one").write_bytes(b"1234")
        os.link(self.root / "one", self.root / "two")
        result = storage.scan_folder(self.root)
        self.assertEqual(result.total_bytes, 4)
        self.assertEqual(result.files, 1)
        self.assertEqual(result.skipped, 1)
    def test_entry_limit(self):
        for i in range(5):
            (self.root / str(i)).write_text("abc")
        result = storage.scan_folder(self.root, max_entries=2)
        self.assertTrue(result.partial)
        self.assertEqual(result.entries, 2)
        self.assertIn("Entry limit", result.reason)
    def test_cancellation(self):
        result = storage.scan_folder(self.root, cancelled=lambda: True)
        self.assertTrue(result.partial)
        self.assertIn("Cancelled", result.reason)
    def test_time_limit(self):
        with patch("storage.time.monotonic", side_effect=[0.0, 50.0]):
            result = storage.scan_folder(self.root, max_seconds=1.0)
        self.assertIn("Time limit", result.reason)
    def test_limit_validation(self):
        with self.assertRaises(ValueError):
            storage.scan_folder(self.root, max_entries=0)
        with self.assertRaises(ValueError):
            storage.scan_folder(self.root, max_seconds=0)
    def test_missing_folder(self):
        with self.assertRaises(FileNotFoundError):
            storage.scan_folder(self.root / "missing")
    def test_file_not_directory(self):
        (self.root / "data").write_text("test")
        with self.assertRaises(NotADirectoryError):
            storage.scan_folder(self.root / "data")
    def test_no_pseudo_filesystems(self):
        for path in ("/", "/proc", "/sys", "/dev", "/run"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                storage.scan_folder(Path(path))
    def test_top_25_bounded_and_ordered(self):
        for i in range(40):
            (self.root / str(i)).write_bytes(b"x" * i)
        result = storage.scan_folder(self.root)
        self.assertEqual(len(result.largest), 25)
        self.assertEqual(result.largest[0][1], 39)
        self.assertEqual(result.largest[-1][1], 15)
    def test_json_serializable(self):
        json.dumps(storage.scan_folder(self.root).to_dict())
    def test_stat_failure_reported(self):
        (self.root / "data").write_text("test")
        actual = storage.os.stat
        def fail(path, *args, **kwargs):
            if path == "data" and "dir_fd" in kwargs:
                raise PermissionError("test")
            return actual(path, *args, **kwargs)
        with patch("storage.os.stat", side_effect=fail):
            result = storage.scan_folder(self.root)
        self.assertEqual(result.errors, 1)
        self.assertEqual(result.files, 0)
    def test_special_file_skipped(self):
        os.mkfifo(self.root / "pipe")
        result = storage.scan_folder(self.root)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(result.files, 0)
    def test_reported_root(self):
        self.assertEqual(storage.scan_folder(self.root).path, str(self.root.resolve()))
