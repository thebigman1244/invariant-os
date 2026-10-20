"""Source regression tests for a VM-first preset, not VM runtime tests."""
import configparser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import core


class VMCompatibilityTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(json.loads((ROOT / "release.json").read_text())["version"], "0.5.0-alpha8")

    def test_browser_policy_only_changes_acceleration(self):
        policy = json.loads((ROOT / "packaging/root/etc/firefox/policies/policies.json").read_text())
        self.assertEqual(policy, {"policies": {"HardwareAcceleration": False}})

    def test_x11_compositing_default(self):
        config = configparser.ConfigParser()
        config.read(ROOT / "packaging/root/etc/skel/.config/kwinrc")
        self.assertFalse(config.getboolean("Compositing", "Enabled"))

    def test_required_packages_explicit(self):
        package_names = set()
        for source in (ROOT / "live/config/package-lists").glob("*.list.chroot"):
            for line in source.read_text().splitlines():
                value = line.partition("#")[0].strip()
                if value:
                    package_names.add(value)
        for name in ("user-setup", "firefox-esr", "libgl1-mesa-dri", "ark", "unzip", "dosfstools"):
            self.assertIn(name, package_names)

    def test_live_autologin_uses_the_explicit_session_policy(self):
        source = (ROOT / "packaging/root/usr/lib/invariant/live-session.sh").read_text()
        self.assertIn("exec /usr/bin/python3 /usr/lib/invariant/live_session.py", source)
        service = (ROOT / "packaging/root/usr/lib/systemd/system/invariant-live-session.service").read_text()
        self.assertIn("ConditionKernelCommandLine=boot=live", service)
        self.assertIn("Before=display-manager.service", service)
        hook = (ROOT / "live/config/hooks/live/010-invariant.hook.chroot").read_text()
        self.assertIn("ln -s /run/invariant/sddm-live.conf", hook)

    def test_live_config_cannot_replace_runtime_session(self):
        # live-config 11 maps startplasma-x11 to plasma.desktop, which is now
        # Wayland. It writes /etc/sddm.conf, overriding all drop-in settings.
        config = (ROOT / "live/auto/config").read_text()
        self.assertIn("live-config.nocomponents=sddm,xinit", config)
        self.assertNotIn("boot=live components ", config)
        overlay = ROOT / "packaging/root"
        self.assertFalse((overlay / "etc/sddm.conf").exists())

    def test_normal_and_failsafe_entries_keep_the_live_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            lb = directory / 'lb'
            lb.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > "$INVARIANT_TEST_ARGS"\n')
            lb.chmod(0o755)
            destination = directory / 'arguments'
            env = dict(os.environ, PATH=str(directory)+os.pathsep+os.environ['PATH'],
                       INVARIANT_TEST_ARGS=str(destination))
            subprocess.run(['sh', str(ROOT/'live/auto/config')], cwd=directory, env=env, check=True)
            arguments = destination.read_bytes().decode().rstrip('\0').split('\0')
            for option in ('--bootappend-live', '--bootappend-live-failsafe'):
                value = arguments[arguments.index(option)+1].split()
                for required in ('boot=live', 'username=live', 'live-config.nocomponents=sddm,xinit',
                                 'console=ttyS0,115200n8'):
                    self.assertIn(required, value, option)
                self.assertNotIn('components', value, option)
            failsafe = arguments[arguments.index('--bootappend-live-failsafe')+1].split()
            self.assertIn('noapic', failsafe)
            self.assertIn('nosmp', failsafe)
            self.assertIn('invariant.session=x11', failsafe)

    def test_guide_packaged(self):
        self.assertTrue((ROOT / "docs/VM-COMPATIBILITY-0.2.1.md").is_file())
        self.assertIn('documentation / "VM-COMPATIBILITY-0.2.1.md"', (ROOT / "scripts/make-deb.py").read_text())

    def test_recovery_does_not_erase_profile(self):
        action = next(a for a in core.ACTIONS if a.key == "browser-recovery")
        self.assertEqual(action.command, ("firefox-esr", "-safe-mode"))

    @patch("core.shutil.which", return_value="/usr/bin/firefox-esr")
    def test_recovery_argument_array(self, _which):
        self.assertEqual(core.resolve_action("browser-recovery"), ["/usr/bin/firefox-esr", "-safe-mode"])

    def test_guide_opens_without_a_browser(self):
        action = next(a for a in core.ACTIONS if a.key == "vm-guide")
        self.assertEqual(action.command, ("kate", "/usr/share/doc/invariant-desktop/VM-COMPATIBILITY-0.2.1.md"))

    def test_archives_action(self):
        action = next(a for a in core.ACTIONS if a.key == "archives")
        self.assertEqual(action.command, ("ark",))

    def test_image_hook_checks_packages(self):
        source = (ROOT / "live/config/hooks/live/020-vm-compatibility.hook.chroot").read_text()
        self.assertIn("dpkg-query", source)
        self.assertIn("install ok installed", source)
        self.assertIn("plasmax11.desktop", source)

    def test_no_sandbox_bypass(self):
        runtime_paths = [ROOT / "app/core.py", ROOT / "live/config/hooks/live/020-vm-compatibility.hook.chroot"]
        for source in runtime_paths:
            content = source.read_text()
            for forbidden in ("MOZ_DISABLE_CONTENT_SANDBOX", "--no-sandbox", "security.sandbox.content.level", "MOZ_DISABLE_RDD_SANDBOX"):
                self.assertNotIn(forbidden, content)


if __name__ == "__main__":
    unittest.main()
