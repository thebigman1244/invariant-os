"""Session data, size limits and file handling; no Qt or running desktop required."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from sessionkit import (MAX_BYTES, MAX_NOTES, atomic_write, backup_kit, decode_kit,
                        encode_kit, read_kit, validate_notes, validate_settings)


def settings():
    return {"theme": "dark", "show_on_login": True,
            "workspaces": {"Develop": ["terminal", "editor"]}, "notes": "Hello, café\nA second line."}


class SessionKitTests(unittest.TestCase):
    def raw(self):
        return encode_kit(settings(), "0.3.0-alpha1")

    def altered(self, key, value):
        data = json.loads(self.raw())
        data[key] = value
        return json.dumps(data).encode()

    def test_roundtrip(self):
        self.assertEqual(decode_kit(self.raw())["settings"], settings())

    def test_empty_notes(self):
        data = settings(); data["notes"] = ""
        self.assertEqual(validate_settings(data)["notes"], "")

    def test_no_hidden_extra_fields(self):
        self.assertEqual(set(decode_kit(self.raw())), {"format", "schema", "created_utc", "source_version", "settings"})

    def test_unknown_schema(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("schema", 2))

    def test_bool_is_not_schema(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("schema", True))

    def test_float_is_not_schema(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("schema", 1.0))

    def test_other_format(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("format", "full-system-backup"))

    def test_unknown_root_field(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("files", {"/etc/shadow": "no"}))

    def test_unknown_setting_field(self):
        data = settings(); data["startup_command"] = "touch /tmp/not-allowed"
        with self.assertRaises(ValueError): validate_settings(data)

    def test_arbitrary_command_in_workspace(self):
        data = settings(); data["workspaces"] = {"Bad": ["sh -c arbitrary"]}
        with self.assertRaises(ValueError): validate_settings(data)

    def test_nested_workspace_data(self):
        data = settings(); data["workspaces"] = {"Bad": [{"command": "rm"}]}
        with self.assertRaises(ValueError): validate_settings(data)

    def test_duplicate_target(self):
        data = settings(); data["workspaces"] = {"Bad": ["browser", "browser"]}
        with self.assertRaises(ValueError): validate_settings(data)

    def test_empty_workspaces(self):
        data = settings(); data["workspaces"] = {}
        self.assertEqual(validate_settings(data)["workspaces"], {})

    def test_cannot_nest_center_instances_in_groups(self):
        data = settings(); data["workspaces"] = {"Bad": ["center"]}
        with self.assertRaises(ValueError): validate_settings(data)

    def test_duplicate_json_key(self):
        raw = self.raw().replace(b'"schema": 1,', b'"schema": 1, "schema": 1,')
        with self.assertRaises(ValueError): decode_kit(raw)

    def test_missing_settings(self):
        data = json.loads(self.raw()); del data["settings"]
        with self.assertRaises(ValueError): decode_kit(json.dumps(data).encode())

    def test_not_json(self):
        with self.assertRaises(ValueError): decode_kit(b'not JSON')

    def test_not_utf8(self):
        with self.assertRaises(ValueError): decode_kit(b'\xff')

    def test_oversized_file(self):
        with self.assertRaises(ValueError): decode_kit(b' ' * (MAX_BYTES + 1))

    def test_not_bytes(self):
        with self.assertRaises(ValueError): decode_kit("{}")

    def test_invalid_notes_types(self):
        for value in (None, 12, {}, []):
            with self.subTest(value=value), self.assertRaises(ValueError): validate_notes(value)

    def test_note_length_cap(self):
        self.assertEqual(len(validate_notes("a" * MAX_NOTES)), MAX_NOTES)
        with self.assertRaises(ValueError): validate_notes("a" * (MAX_NOTES + 1))

    def test_null_and_surrogate_rejected(self):
        for value in ("before\x00after", "\ud800"):
            with self.subTest(value=repr(value)), self.assertRaises(ValueError): validate_notes(value)

    def test_literal_commands_in_notes_are_just_text(self):
        data = settings(); data["notes"] = '$(touch /tmp/no-run)\n<script>alert(1)</script>'
        self.assertEqual(decode_kit(encode_kit(data, "0.3.0-alpha1"))["settings"]["notes"], data["notes"])

    def test_login_setting_is_boolean(self):
        for value in (1, "true", None):
            data = settings(); data["show_on_login"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): validate_settings(data)

    def test_light_theme(self):
        data = settings(); data["theme"] = "light"
        self.assertEqual(validate_settings(data)["theme"], "light")

    def test_unknown_theme(self):
        data = settings(); data["theme"] = "load-script"
        with self.assertRaises(ValueError): validate_settings(data)

    def test_invalid_version(self):
        with self.assertRaises(ValueError): decode_kit(self.altered("source_version", "../../config"))

    def test_invalid_timestamp(self):
        for value in ("tomorrow", "2026-99-99T00:00:00Z", None):
            with self.subTest(value=value), self.assertRaises(ValueError): decode_kit(self.altered("created_utc", value))

    def test_deep_nesting_rejected_cleanly(self):
        with self.assertRaises(ValueError): decode_kit(("[" * 5000 + "]" * 5000).encode())

    def test_nan_rejected(self):
        with self.assertRaises(ValueError): decode_kit(self.raw().replace(b'"schema": 1', b'"schema": NaN'))

    def test_validation_copies_workspace_lists(self):
        original = settings(); normalized = validate_settings(original)
        normalized["workspaces"]["Develop"].append("browser")
        self.assertEqual(original["workspaces"]["Develop"], ["terminal", "editor"])

    def test_atomic_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "kit.json"
            atomic_write(path, self.raw())
            self.assertEqual(read_kit(path)["settings"], settings())
            atomic_write(path, self.raw())
            self.assertEqual(len(list(Path(temp).iterdir())), 1)

    @unittest.skipIf(os.name == "nt", "POSIX file permissions")
    def test_exports_owner_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "kit.json"; atomic_write(path, self.raw())
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_atomic_failure_keeps_original(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "kit.json"; path.write_bytes(b"original")
            with patch("sessionkit.os.replace", side_effect=OSError("full")):
                with self.assertRaises(OSError): atomic_write(path, self.raw())
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(len(list(Path(temp).iterdir())), 1)

    def test_directory_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError): atomic_write(Path(temp), b"no")

    @unittest.skipIf(os.name == "nt", "symlink permissions differ on Windows")
    def test_symlink_not_followed_on_write(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original"; path.write_text("untouched")
            link = Path(temp) / "link"; link.symlink_to(path)
            with self.assertRaises(ValueError): atomic_write(link, b"changed")
            self.assertEqual(path.read_text(), "untouched")

    @unittest.skipIf(os.name == "nt", "POSIX pipes")
    def test_named_pipe_read_does_not_block(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "pipe"; os.mkfifo(path)
            with self.assertRaises(ValueError): read_kit(path)

    def test_backup_is_unique_and_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            first = backup_kit(Path(temp) / "backup", self.raw())
            second = backup_kit(Path(temp) / "backup", self.raw())
            self.assertNotEqual(first, second)
            self.assertEqual(read_kit(first)["settings"], settings())
            self.assertEqual(read_kit(second)["settings"], settings())

    def test_invalid_backup_not_written(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "backup"
            with self.assertRaises(ValueError): backup_kit(path, b"invalid")
            self.assertFalse(path.exists())

    def test_regular_file_limit_on_read(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "large.json"; path.write_bytes(b"x" * (MAX_BYTES + 2))
            with self.assertRaises(ValueError): read_kit(path)
