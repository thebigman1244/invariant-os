import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from workspaces import (DEFAULT_WORKSPACES, decode_workspaces, encode_workspaces,
                        validate_name, validate_workspaces)

class WorkspaceTests(unittest.TestCase):
    def test_default_roundtrip(self):
        self.assertEqual(decode_workspaces(encode_workspaces(DEFAULT_WORKSPACES)), DEFAULT_WORKSPACES)
    def test_empty_dictionary_allowed(self):
        self.assertEqual(decode_workspaces("{}"), {})
    def test_name_trim(self):
        self.assertEqual(validate_name("  Research  "), "Research")
    def test_unicode_name(self):
        self.assertEqual(validate_name("Café"), "Café")
    def test_bad_names(self):
        for name in ("", " ", "a" * 41, "hello\nthere", None, 4):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_name(name)
    def test_no_arbitrary_commands(self):
        with self.assertRaises(ValueError):
            validate_workspaces({"Test": ["sh -c bad"]})
    def test_no_setting_targets(self):
        with self.assertRaises(ValueError):
            validate_workspaces({"Test": ["feedback"]})
    def test_no_duplicate_apps(self):
        with self.assertRaises(ValueError):
            validate_workspaces({"Test": ["terminal", "terminal"]})
    def test_workspace_count_bound(self):
        with self.assertRaises(ValueError):
            validate_workspaces({str(i): ["terminal"] for i in range(21)})
    def test_app_count_bound(self):
        with self.assertRaises(ValueError):
            validate_workspaces({"Test": []})
    def test_bad_json(self):
        for raw in ("oops", "null", "[]", '"hi"', "{" * 16001):
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                decode_workspaces(raw)
    def test_copied_not_aliased(self):
        source = {"Test": ["terminal"]}
        result = validate_workspaces(source)
        result["Test"].append("editor")
        self.assertEqual(source, {"Test": ["terminal"]})
    def test_names_in_saved_data_are_normalized(self):
        with self.assertRaises(ValueError):
            validate_workspaces({" Test ": ["terminal"]})
    def test_nonstring_key(self):
        with self.assertRaises(ValueError):
            validate_workspaces({5: ["terminal"]})
    def test_nonstring_app(self):
        with self.assertRaises(ValueError):
            validate_workspaces({"Test": [[]]})
