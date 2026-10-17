"""Unit tests use local data and mocked application discovery; no network."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import core


class CoreTests(unittest.TestCase):
    def test_release_metadata(self):
        release = core.release_info()
        self.assertEqual(release["name"], "Invariant OS")
        self.assertEqual(release["suite"], "trixie")

    def test_os_release_quotes(self):
        parsed = core.parse_os_release('NAME="Debian GNU/Linux"\nID=debian\n# comment\n')
        self.assertEqual(parsed["NAME"], "Debian GNU/Linux")
        self.assertEqual(parsed["ID"], "debian")

    def test_os_release_never_executes(self):
        self.assertEqual(core.parse_os_release('NAME="$(echo test)"')["NAME"], "$(echo test)")

    def test_os_release_malformed_value(self):
        self.assertEqual(core.parse_os_release('NAME="unfinished')["NAME"], '"unfinished')

    def test_memory(self):
        self.assertEqual(core.memory_bytes("MemTotal: 8192 kB\nMemAvailable: 3072 kB"), (8388608, 5242880))

    def test_memory_unavailable(self):
        self.assertIsNone(core.memory_bytes("not proc data"))

    def test_memory_bounds(self):
        self.assertEqual(core.memory_bytes("MemTotal: 10 kB\nMemAvailable: 99 kB"), (10240, 0))

    def test_memory_free_fallback(self):
        self.assertEqual(core.memory_bytes("MemTotal: 10 kB\nMemFree: 4 kB"), (10240, 6144))

    def test_byte_formatting(self):
        self.assertEqual(core.format_bytes(8 * 1024**3), "8.0 GiB")
        self.assertEqual(core.format_bytes(None), "Unavailable")

    def test_uptime(self):
        self.assertEqual(core.uptime_seconds("1234.56 9000.00"), 1234)

    def test_bad_uptime(self):
        for value in ("", "nan", "inf", "-1", "broken"):
            self.assertIsNone(core.uptime_seconds(value))

    def test_live_detection_exact_token(self):
        self.assertTrue(core.is_live("quiet boot=live components"))
        self.assertFalse(core.is_live("prefixboot=live"))
        self.assertFalse(core.is_live("boot=live-example"))

    def test_welcome_once_and_explicit_login_preferences(self):
        self.assertTrue(core.open_on_login(None, False))
        self.assertFalse(core.open_on_login(None, True))
        for seen in (False, True):
            self.assertTrue(core.open_on_login(True, seen))
            self.assertFalse(core.open_on_login(False, seen))

    def test_empty_search(self):
        self.assertEqual(core.filter_actions(""), core.ACTIONS)

    def test_search_case_and_whitespace(self):
        keys = {action.key for action in core.filter_actions("   CODE   editor  ")}
        self.assertEqual(keys, {"editor"})

    def test_search_no_results(self):
        self.assertEqual(core.filter_actions("zzzzzzz"), ())

    def test_unique_catalog(self):
        self.assertEqual(len(core.ACTIONS), len({action.key for action in core.ACTIONS}))

    @patch("core.shutil.which", side_effect=lambda name: "/usr/bin/"+name)
    def test_action_arguments(self, _which):
        self.assertEqual(core.resolve_action("terminal"), ["/usr/bin/invariant-terminal"])
        self.assertEqual(core.resolve_action("editor"), ["/usr/bin/invariant-terminal", "--editor"])
        self.assertEqual(core.resolve_action("system-terminal"), ["/usr/bin/invariant-system-terminal"])
        self.assertEqual(core.resolve_action("system-editor"), ["/usr/bin/kate"])

    def test_reject_unknown_action(self):
        with self.assertRaises(ValueError):
            core.resolve_action("terminal; echo not-an-action")

    @patch("core.shutil.which", return_value=None)
    def test_missing_application(self, _which):
        with self.assertRaises(FileNotFoundError):
            core.resolve_action("terminal")
        self.assertFalse(any(core.application_status().values()))

    def test_system_info_serializable(self):
        info = core.system_info()
        json.dumps(info)
        self.assertNotIn("username", info)
        self.assertNotIn("hostname", info)
        self.assertNotIn("ip_address", info)


if __name__ == "__main__":
    unittest.main()
