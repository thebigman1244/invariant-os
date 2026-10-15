from __future__ import annotations
import configparser
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import desktop_init

class Desktop03Tests(unittest.TestCase):
    def prepare(self, root):
        config = root / "config"; data = root / "data"
        marker = config / "invariant/desktop-preset.pending"
        marker.parent.mkdir(parents=True); marker.write_text("0.3\n")
        data.mkdir(); (data / "desktop-preset.js").write_text("print('INVARIANT_PRESET_OK')")
        return config, data, marker

    def test_no_marker_no_action(self):
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.subprocess.run") as run:
            self.assertFalse(desktop_init.apply_preset(Path(temp)))
            run.assert_not_called()

    def test_unrecognized_marker_untouched(self):
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.subprocess.run") as run:
            config, data, marker = self.prepare(Path(temp)); marker.write_text("other")
            self.assertFalse(desktop_init.apply_preset(config, data))
            self.assertTrue(marker.exists()); run.assert_not_called()

    def test_success_marks_once(self):
        result = subprocess.CompletedProcess([], 0, "INVARIANT_PRESET_OK\n", "")
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.shutil.which", return_value="/usr/bin/qdbus6"), patch("desktop_init.subprocess.run", return_value=result) as run:
            config, data, marker = self.prepare(Path(temp))
            self.assertTrue(desktop_init.apply_preset(config, data))
            self.assertFalse(marker.exists())
            self.assertTrue((config / "invariant/desktop-preset.applied").exists())
            self.assertFalse(desktop_init.apply_preset(config, data))
            self.assertEqual(run.call_count, 1)
            args = run.call_args.args[0]
            self.assertEqual(args[0], "/usr/bin/qdbus6")
            self.assertNotIn("shell", run.call_args.kwargs)

    def test_existing_configuration_backed_up(self):
        result = subprocess.CompletedProcess([], 0, "INVARIANT_PRESET_OK", "")
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.shutil.which", return_value="/usr/bin/qdbus6"), patch("desktop_init.subprocess.run", return_value=result):
            config, data, marker = self.prepare(Path(temp))
            path = config / "plasmashellrc"; path.write_text("original")
            desktop_init.apply_preset(config, data)
            self.assertEqual((config / "invariant/first-login-backup/plasmashellrc").read_text(), "original")
            self.assertEqual(path.read_text(), "original")

    def test_failure_keeps_marker(self):
        result = subprocess.CompletedProcess([], 1, "", "not ready")
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.shutil.which", return_value="/usr/bin/qdbus6"), patch("desktop_init.subprocess.run", return_value=result), patch("desktop_init.time.sleep"):
            config, data, marker = self.prepare(Path(temp))
            self.assertFalse(desktop_init.apply_preset(config, data, attempts=2))
            self.assertTrue(marker.exists())

    def test_empty_success_reply_is_not_success(self):
        result = subprocess.CompletedProcess([], 0, "", "")
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.shutil.which", return_value="/usr/bin/qdbus6"), patch("desktop_init.subprocess.run", return_value=result):
            config, data, marker = self.prepare(Path(temp))
            self.assertFalse(desktop_init.apply_preset(config, data, attempts=1))
            self.assertTrue(marker.exists())

    def test_timeout_keeps_login_available(self):
        with tempfile.TemporaryDirectory() as temp, patch("desktop_init.shutil.which", return_value="/usr/bin/qdbus6"), patch("desktop_init.subprocess.run", side_effect=subprocess.TimeoutExpired("qdbus6",8)):
            config, data, marker = self.prepare(Path(temp))
            self.assertFalse(desktop_init.apply_preset(config, data, attempts=1))
            self.assertTrue(marker.exists())

    @patch.dict("os.environ", {"XDG_CONFIG_HOME": "relative/path"})
    def test_relative_xdg_home_ignored(self):
        self.assertEqual(desktop_init.config_home(), Path.home() / ".config")

    def test_wallpaper_is_png(self):
        path = ROOT / "packaging/root/usr/share/wallpapers/InvariantField/contents/images/3840x2160.png"
        self.assertEqual(path.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')

    def test_palette_and_marker(self):
        path = ROOT / "packaging/root/etc/skel/.config/kdeglobals"
        config = configparser.ConfigParser(); config.read(path)
        self.assertEqual(config["General"]["ColorScheme"], "InvariantDark")
        self.assertIn("Colors:Window", config)
        marker = ROOT / "packaging/root/etc/skel/.config/invariant/desktop-preset.pending"
        self.assertEqual(marker.read_text().strip(), "0.3")

    def test_preset_has_no_destructive_desktop_reset(self):
        text = (ROOT / "packaging/root/usr/share/invariant/desktop-preset.js").read_text()
        for fragment in (".remove(", "new Panel", "sudo", "kwinrc", "eval("):
            self.assertNotIn(fragment, text)
        self.assertIn("INVARIANT_PRESET_OK", text)

    def test_gui_modules_packaged(self):
        source = (ROOT / "scripts/make-deb.py").read_text()
        for name in ("sessionkit.py", "sessionpane.py", "launchercatalog.py", "quicklaunch.py", "desktop_init.py"):
            self.assertIn('"'+name+'"', source)

    def test_extra_hook_checks_launcher(self):
        source = (ROOT / "live/config/hooks/live/030-desktop-identity.hook.chroot").read_text()
        self.assertIn("invariant-launcher --smoke-test", source)
        self.assertIn("qdbus-qt6", source)

    def test_existing_security_defaults_intact(self):
        policy = json.loads((ROOT / "packaging/root/etc/firefox/policies/policies.json").read_text())
        self.assertEqual(policy, {"policies": {"HardwareAcceleration": False}})
        content = (ROOT / "live/auto/config").read_text()
        self.assertIn("--apt-secure true", content)
        self.assertIn("--debian-installer live", content)
