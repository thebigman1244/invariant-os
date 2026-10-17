import configparser
import shlex
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ProjectTests(unittest.TestCase):
    def test_interactive_live_installer(self):
        content = (ROOT / "live/auto/config").read_text()
        self.assertIn("--debian-installer live", content)
        self.assertIn("--debian-installer-gui true", content)
        self.assertIn("--apt-secure true", content)

    def test_no_base_identity_replacement(self):
        overlay = ROOT / "packaging/root"
        self.assertFalse((overlay / "etc/os-release").exists())
        self.assertFalse((overlay / "usr/lib/os-release").exists())

    def test_desktop_entries(self):
        entries = list((ROOT / "packaging/root").rglob("*.desktop"))
        self.assertEqual(len(entries), 6)
        for path in entries:
            config = configparser.ConfigParser(interpolation=None)
            config.read(path)
            entry = config["Desktop Entry"]
            self.assertEqual(entry["Type"], "Application")
            self.assertTrue(entry["Exec"].startswith("invariant-"))
            self.assertEqual(entry["Terminal"], "false")
            command = shlex.split(entry['Exec'])[0]
            self.assertTrue((ROOT/'packaging/root/usr/bin'/command).is_file(), path.name)

    def test_no_partition_commands_in_build_scripts(self):
        forbidden = ("mkfs.", "wipefs", "sgdisk", "parted ", "grub-install ", "dd if=")
        for path in (ROOT / "scripts/build-iso.sh", ROOT / "live/config/hooks/live/010-invariant.hook.chroot"):
            text = path.read_text()
            for fragment in forbidden:
                self.assertNotIn(fragment, text)

    def test_live_account_dependency_explicit(self):
        packages = set()
        for source in (ROOT / "live/config/package-lists").glob("*.list.chroot"):
            packages.update(line.partition("#")[0].strip() for line in source.read_text().splitlines())
        self.assertIn("user-setup", packages)

    def test_new_app_modules_packaged(self):
        content = (ROOT / "scripts/make-deb.py").read_text()
        for name in ("storage.py", "workspaces.py", "style-light.qss"):
            self.assertIn(name, content)

    def test_no_ssh_server_or_installer_in_package_list(self):
        content = (ROOT / "live/config/package-lists/desktop.list.chroot").read_text()
        packages = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
        self.assertNotIn("openssh-server", packages)
        self.assertNotIn("calamares", packages)
        self.assertEqual(len(packages), len(set(packages)))


if __name__ == "__main__":
    unittest.main()
