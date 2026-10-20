import platform
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from security_baseline import fixed_flatpak_version


@unittest.skipUnless(platform.system() == 'Linux' and Path('/usr/bin/dpkg').is_file(), 'Debian version comparator required')
class SecurityVersionTests(unittest.TestCase):
    def test_vulnerable_stable_and_numerically_newer_upstream_are_refused(self):
        for version in ('1.14.10-1~deb12u2', '1.16.6-1~deb13u2', '1.17.4', '1.18.0-1'):
            with self.subTest(version=version):
                self.assertFalse(fixed_flatpak_version(version))

    def test_reviewed_debian_backport_and_fixed_upstream_are_accepted(self):
        for version in ('1.16.6-1~deb13u3', '1.16.6-1~deb13u4', '0:1.16.6-1~deb13u3',
                        '1.18.1', '1.18.4-1'):
            with self.subTest(version=version):
                self.assertTrue(fixed_flatpak_version(version))

    def test_unknown_epoch_and_malformed_versions_fail_closed(self):
        for version in ('1:1.16.6-1~deb13u2', '', '--configure', '1.18.1\n', None):
            with self.subTest(version=version):
                self.assertFalse(fixed_flatpak_version(version))
