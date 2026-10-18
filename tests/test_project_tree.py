"""Durable project-tree mutations, actual displaced entries and narrow scopes."""
import errno
import hashlib
import os
from pathlib import Path
import platform
import secrets
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = os.environ.get('INVARIANT_REQUIRE_PROJECT_TREE_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
LINUX = platform.system() == 'Linux' and hasattr(os, 'getuid') and os.getuid() != 0
if LINUX:
    import project_store as storage
    from project_store import ProjectStore, ProjectStoreError, ProjectConflict, ProjectLimits, RECOVERY


@unittest.skipUnless(LINUX, 'ordinary Linux user and real POSIX filesystem required')
class ProjectTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)
        if INSTALLED:
            path = LIBRARY/'project_store.py'
            info = path.stat()
            if (info.st_uid != 0 or info.st_mode & 0o022 or Path(storage.__file__) != path
                    or hashlib.sha256(path.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app/project_store.py').read_bytes()).digest()):
                raise RuntimeError('The installed tree store differs from verified source.')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base/'project'
        (self.root/'src').mkdir(parents=True)
        (self.root/'empty').mkdir()
        self.source = self.root/'src/main.iv'
        self.source.write_bytes(b'print(42);\n')
        self.source.chmod(0o640)
        self.workspace = tempfile.TemporaryDirectory(prefix='invariant-tree-test-', dir='/dev/shm')
        self.addCleanup(self.workspace.cleanup)
        self.workspace_fd = os.open(self.workspace.name, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        self.addCleanup(os.close, self.workspace_fd)
        self.store = self.enterContext(ProjectStore(self.root, writable=True))
        self.store.copy_to(self.workspace_fd)
        self.revision = self.store.revision_for('src/main.iv')

    def test_nested_binary_rename_remove_folder_and_future_save(self):
        first = self.store.create_directory('new', secrets.token_hex(32))
        self.assertEqual(first.revision, self.store.revision_for('new'))
        self.store.create_directory('new/nested', secrets.token_hex(32))
        data = b'\0\xffbinary'*1024
        self.store.save_file('new/nested/data.bin', data, None, secrets.token_hex(32), mode=0o640)
        self.store.save_file('new/renamed.iv', self.source.read_bytes(), None, secrets.token_hex(32), mode=0o750)
        removed = self.store.remove_entry('src/main.iv', self.revision, secrets.token_hex(32))
        self.assertIsNone(removed.revision)
        self.assertEqual((self.root/RECOVERY/('version-'+removed.recovery_id)).read_bytes(), b'print(42);\n')
        original_folder = (self.root/'src').stat()
        folder = self.store.remove_entry('src', self.store.revision_for('src'), secrets.token_hex(32), folder=True)
        retained = self.root/RECOVERY/('version-'+folder.recovery_id)
        self.assertTrue(retained.is_dir())
        self.assertEqual((retained.stat().st_dev, retained.stat().st_ino), (original_folder.st_dev, original_folder.st_ino))
        self.assertEqual(list(retained.iterdir()), [])
        self.assertIsNone(self.store.revision_for('src'))
        self.assertIsNone(self.store.revision_for('src/main.iv'))
        # Retained empty directories do not block all later project saves.
        self.store.save_file('another.iv', b'print(99);\n', None, secrets.token_hex(32))
        self.assertEqual((self.root/'new/nested/data.bin').read_bytes(), data)
        self.assertEqual(stat.S_IMODE((self.root/'new/renamed.iv').stat().st_mode), 0o750)
        self.assertFalse(self.source.exists())
        self.assertFalse((self.root/'src').exists())

    def test_outside_edit_and_new_destination_refuse_without_overwrite(self):
        self.source.write_bytes(b'another editor')
        with self.assertRaises(ProjectConflict):
            self.store.remove_entry('src/main.iv', self.revision, secrets.token_hex(32))
        with self.assertRaises(FileExistsError):
            self.store.create_directory('src', secrets.token_hex(32))
        self.assertEqual(self.source.read_bytes(), b'another editor')
        self.assertEqual(set(p.name for p in (self.root/RECOVERY).iterdir()), {'.gitignore'})

    def test_racing_file_writer_actual_inode_is_retained(self):
        move = storage._move_new
        request = secrets.token_hex(32)
        def racing(*arguments):
            self.source.write_bytes(b'racing writer')
            return move(*arguments)
        with patch('project_store._move_new', side_effect=racing):
            with self.assertRaises(ProjectConflict) as caught:
                self.store.remove_entry('src/main.iv', self.revision, request)
        self.assertEqual(caught.exception.recovery_id, request)
        self.assertEqual((self.root/RECOVERY/('version-'+request)).read_bytes(), b'racing writer')
        self.assertFalse(self.source.exists())

    def test_racing_recreation_after_move_is_kept_and_not_rolled_back(self):
        move = storage._move_new
        request = secrets.token_hex(32)
        def recreate(*arguments):
            move(*arguments)
            self.source.write_bytes(b'new entry after deletion')
        with patch('project_store._move_new', side_effect=recreate):
            with self.assertRaises(ProjectConflict):
                self.store.remove_entry('src/main.iv', self.revision, request)
        self.assertEqual(self.source.read_bytes(), b'new entry after deletion')
        self.assertEqual((self.root/RECOVERY/('version-'+request)).read_bytes(), b'print(42);\n')

    def test_nonempty_folder_and_raced_folder_children_are_preserved(self):
        with self.assertRaises(ProjectConflict):
            self.store.remove_entry('src', self.store.revision_for('src'), secrets.token_hex(32), folder=True)
        request, move = secrets.token_hex(32), storage._move_new
        def swap(*arguments):
            (self.root/'empty').rename(self.base/'original-empty')
            (self.root/'empty').mkdir()
            (self.root/'empty/important').write_bytes(b'never remove these children')
            move(*arguments)
        with patch('project_store._move_new', side_effect=swap):
            with self.assertRaises(ProjectConflict) as caught:
                self.store.remove_entry('empty', self.store.revision_for('empty'), request, folder=True)
        self.assertEqual(caught.exception.recovery_id, request)
        self.assertEqual((self.root/RECOVERY/('version-'+request)/'important').read_bytes(), b'never remove these children')
        self.assertTrue((self.base/'original-empty').is_dir())
        with self.assertRaisesRegex(ProjectStoreError, 'recovery folder'):
            self.store.save_file('later', b'new', None, secrets.token_hex(32))

    def test_record_and_version_collisions_never_delete_existing_recovery(self):
        for prefix in ('record-', 'version-'):
            request = secrets.token_hex(32)
            name = prefix+request+('.json' if prefix == 'record-' else '')
            collision = self.root/RECOVERY/name
            collision.write_bytes(b'existing retained entry')
            with self.assertRaises(FileExistsError):
                self.store.remove_entry('src/main.iv', self.revision, request)
            self.assertEqual(collision.read_bytes(), b'existing retained entry')
            self.assertEqual(self.source.read_bytes(), b'print(42);\n')
        request = secrets.token_hex(32)
        record = self.root/RECOVERY/('record-'+request+'.json')
        record.write_bytes(b'keep mkdir record')
        with self.assertRaises(FileExistsError):
            self.store.create_directory('never-created', request)
        self.assertEqual(record.read_bytes(), b'keep mkdir record')
        self.assertFalse((self.root/'never-created').exists())

    def test_explicit_normal_modes_and_request_replay(self):
        request = secrets.token_hex(32)
        receipt = self.store.save_file('src/main.iv', b'print(42);\n', self.revision, request, mode=0o750)
        self.assertEqual(stat.S_IMODE(self.source.stat().st_mode), 0o750)
        self.assertEqual(stat.S_IMODE((self.root/RECOVERY/('version-'+receipt.recovery_id)).stat().st_mode), 0o640)
        self.assertEqual(self.store.save_file('src/main.iv', b'print(42);\n', self.revision, request, mode=0o750), receipt)
        with self.assertRaises(ProjectStoreError):
            self.store.save_file('src/main.iv', b'print(42);\n', self.revision, request, mode=0o640)
        for mode in (0o4755, 0o2750, -1, True, 0):
            with self.assertRaises(ProjectStoreError):
                self.store.save_file('src/main.iv', b'bad', receipt.revision, secrets.token_hex(32), mode=mode)
        created_id = secrets.token_hex(32)
        created = self.store.create_directory('once', created_id)
        self.assertEqual(self.store.create_directory('once', created_id), created)
        with self.assertRaises(ProjectStoreError):
            self.store.remove_entry('src/main.iv', receipt.revision, created_id)
        removed_id = secrets.token_hex(32)
        removed = self.store.remove_entry('src/main.iv', receipt.revision, removed_id)
        self.assertEqual(self.store.remove_entry('src/main.iv', receipt.revision, removed_id), removed)

    def test_sync_failure_after_removal_retains_version_without_receipt(self):
        request, move, sync = secrets.token_hex(32), storage._move_new, os.fsync
        moved = []
        def publish(*arguments):
            move(*arguments)
            moved.append(True)
        def fail_sync(descriptor):
            if moved:
                raise OSError(errno.EIO, 'injected directory sync failure')
            sync(descriptor)
        with patch('project_store._move_new', side_effect=publish), patch('project_store.os.fsync', side_effect=fail_sync):
            with self.assertRaises(OSError):
                self.store.remove_entry('src/main.iv', self.revision, request)
        self.assertNotIn(request, self.store._receipts)
        self.assertFalse(self.source.exists())
        self.assertEqual((self.root/RECOVERY/('version-'+request)).read_bytes(), b'print(42);\n')
        self.assertTrue((self.root/RECOVERY/('record-'+request+'.json')).exists())

    def test_readonly_unknown_revision_and_unsupported_move_have_no_fallback(self):
        with ProjectStore(self.root) as readonly:
            for operation in (lambda: readonly.create_directory('no', secrets.token_hex(32)),
                              lambda: readonly.remove_entry('src/main.iv', self.revision, secrets.token_hex(32))):
                with self.assertRaises(ProjectStoreError):
                    operation()
        with self.assertRaises(ProjectConflict):
            self.store.remove_entry('src/main.iv', secrets.token_hex(32), secrets.token_hex(32))
        with patch('project_store._move_new', side_effect=OSError(errno.ENOSYS, 'no safe move')):
            with self.assertRaises(OSError):
                self.store.remove_entry('src/main.iv', self.revision, secrets.token_hex(32))
        self.assertEqual(self.source.read_bytes(), b'print(42);\n')
        self.assertEqual(set(p.name for p in (self.root/RECOVERY).iterdir()), {'.gitignore'})

    def test_actual_owned_worker_creates_uploads_removes_and_cleans_scope(self):
        from project_worker_host import ProjectWorker
        from project_channel import ProjectRequest
        from sandbox import memory_file, seal
        from isolation_scope import populated
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if not fixture and not INSTALLED:
            self.skipTest('root-owned worker fixture required')
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix='invariant-tree-worker-', dir='/dev/shm'))
        fds = [os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC) for path in (self.root, temporary)]
        self.addCleanup(lambda: [os.close(descriptor) for descriptor in fds])
        source = patch('project_worker_host.LIBRARY', Path(fixture)) if fixture else patch.dict(os.environ, {})
        with source, ProjectWorker(*fds, editable=True) as worker:
            worker.copy()
            def request(operation, name, revision=None):
                with ProjectRequest(operation, name, secrets.token_hex(32), revision) as message:
                    result = worker.request(message)
                self.assertTrue(result['ok'], result)
                return result
            original = request('revision', 'src/main.iv')['revision']
            folder = request('revision', 'src')['revision']
            request('mkdir', 'created')
            binary = memory_file('tree-worker-binary')
            os.write(binary, b'\0\xffactual binary')
            seal(binary)
            with ProjectRequest('save','created/output.bin',secrets.token_hex(32),None,15,binary,0o750) as message:
                saved = worker.request(message)
            self.assertTrue(saved['ok'], saved)
            removed = request('remove', 'src/main.iv', original)
            request('rmdir', 'src', folder)
            group = worker.lease.group
        self.assertFalse(populated(group))
        self.assertEqual((self.root/'created/output.bin').read_bytes(), b'\0\xffactual binary')
        self.assertEqual(stat.S_IMODE((self.root/'created/output.bin').stat().st_mode), 0o750)
        self.assertEqual((self.root/RECOVERY/('version-'+removed['recovery'])).read_bytes(), b'print(42);\n')
        self.assertFalse((self.root/'src').exists())


if __name__ == '__main__':
    unittest.main()
