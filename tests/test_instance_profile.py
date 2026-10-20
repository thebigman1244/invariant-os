"""Check actual filesystem identities used for empty private service directories."""
from pathlib import Path
import platform
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from instance_profile import _private_empty_directory, _private_tmpfs_mounts, _read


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

    def test_host_tmpfs_mounts_cannot_qualify_as_private_instance_filesystems(self):
        self.assertEqual(_private_tmpfs_mounts(Path('/proc/self')), set())

    def test_copied_host_mount_records_cannot_authorize_a_host_bind(self):
        (self.root/'mountinfo').write_bytes(Path('/proc/self/mountinfo').read_bytes())
        self.assertEqual(_private_tmpfs_mounts(self.root), set())

    def test_proc_mount_table_is_read_to_eof_with_a_bound(self):
        path = Path('/proc/self/mountinfo')
        self.assertEqual(_read(path, 512*1024), path.read_bytes())
