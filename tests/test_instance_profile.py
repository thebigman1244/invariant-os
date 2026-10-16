"""Check actual filesystem identities used for empty private service directories."""
from pathlib import Path
import platform
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from instance_profile import _private_empty_directory


@unittest.skipUnless(platform.system() == 'Linux', 'Linux filesystem profile required')
class PrivateDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.private, self.host = self.root/'private', self.root/'host'
        self.private.mkdir()
        self.host.mkdir()

    def test_empty_private_directory_does_not_grant_a_host_service(self):
        self.assertTrue(_private_empty_directory(self.private, self.root, self.host))

    def test_empty_host_directory_is_still_refused(self):
        self.assertFalse(_private_empty_directory(self.host, self.root, self.host))

    def test_populated_or_symlink_directory_is_refused(self):
        (self.private/'X0').write_text('endpoint')
        self.assertFalse(_private_empty_directory(self.private, self.root, self.host))
        link = self.root/'alias'
        link.symlink_to(self.host)
        self.assertFalse(_private_empty_directory(link, self.root, self.host))

    def test_directory_on_another_filesystem_is_refused(self):
        self.assertFalse(_private_empty_directory(self.private, Path('/proc'), self.host))
