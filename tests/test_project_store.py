"""Actual scoped filesystem writes, races, recovery and special-file refusal."""
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_PROJECT_STORE_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
import project_store as storage
from project_store import ProjectConflict, ProjectLimits, ProjectStore, ProjectStoreError, RECOVERY


@unittest.skipUnless(platform.system() == 'Linux' and hasattr(os, 'getuid') and os.getuid() != 0,
                     'ordinary Linux user and real POSIX filesystem required')
class ProjectStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if REQUIRE_INSTALLED:
            installed = LIBRARY/'project_store.py'
            info = installed.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                    or Path(storage.__file__) != installed
                    or hashlib.sha256(installed.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app/project_store.py').read_bytes()).digest()):
                raise RuntimeError('The installed OS-owned storage core does not match the verified source.')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base/'project'
        (self.root/'src').mkdir(parents=True)
        self.path = self.root/'src/main.iv'
        self.path.write_bytes(b'print(42);\n')
        self.path.chmod(0o640)

    def open(self, **options):
        return self.enterContext(ProjectStore(self.root, **options))

    def save(self, store, data=b'print(99);\n', revision=None, request=None, name='src/main.iv'):
        if revision is None:
            revision = store.read_file(name).revision
        return store.save_file(name, data, revision, request or secrets.token_hex(32))

    def test_real_save_retains_displaced_version_and_reopens_durable_contents(self):
        with ProjectStore(self.root, writable=True) as store:
            before = store.read_file('src/main.iv')
            receipt = self.save(store, revision=before.revision)
            self.assertNotEqual(receipt.revision, before.revision)
            self.assertEqual(store.read_file('src/main.iv').revision, receipt.revision)
            self.assertEqual((self.root/RECOVERY/('version-'+receipt.recovery_id)).read_bytes(), before.data)
            record = json.loads((self.root/RECOVERY/('record-'+receipt.recovery_id+'.json')).read_text())
            self.assertEqual(record['path'], 'src/main.iv')
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        with ProjectStore(self.root) as fresh:
            self.assertEqual(fresh.read_file('src/main.iv').data, b'print(99);\n')
        self.assertEqual(stat.S_IMODE((self.root/RECOVERY).stat().st_mode), 0o700)

    def test_read_only_grant_never_creates_host_state_or_writes(self):
        with ProjectStore(self.root) as store:
            revision = store.read_file('src/main.iv').revision
            with self.assertRaisesRegex(ProjectStoreError, 'reading only'):
                store.save_file('src/main.iv', b'changed', revision, secrets.token_hex(32))
        self.assertFalse((self.root/RECOVERY).exists())
        self.assertEqual(self.path.read_bytes(), b'print(42);\n')

    def test_directory_handle_owns_its_reference_after_picker_close_and_root_rename(self):
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            store = self.enterContext(ProjectStore.from_directory_fd(descriptor, writable=True))
        finally:
            os.close(descriptor)
        renamed = self.base/'selected-project'
        self.root.rename(renamed)
        self.root.mkdir()
        (self.root/'unselected').write_bytes(b'keep')
        revision = store.read_file('src/main.iv').revision
        self.save(store, revision=revision)
        self.assertEqual((renamed/'src/main.iv').read_bytes(), b'print(99);\n')
        self.assertEqual((self.root/'unselected').read_bytes(), b'keep')
        self.assertFalse((self.root/RECOVERY).exists())

    def test_reserved_recovery_case_variants_cannot_be_read_or_exported(self):
        hidden = self.root/RECOVERY.upper()
        hidden.mkdir()
        (hidden/'private').write_bytes(b'not a project file')
        with ProjectStore(self.root) as store:
            for name in (RECOVERY.upper()+'/private', '.Invariant-Recovery/private'):
                with self.subTest(name=name), self.assertRaises(ProjectStoreError):
                    store.read_file(name)
            self.assertEqual(store._scan(), (2, len(b'print(42);\n')))
            with tempfile.TemporaryDirectory(dir='/dev/shm') as destination:
                descriptor = os.open(destination, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                try:
                    store.copy_to(descriptor)
                finally:
                    os.close(descriptor)
                self.assertEqual((Path(destination)/'src/main.iv').read_bytes(), b'print(42);\n')
                self.assertFalse((Path(destination)/hidden.name).exists())

    def test_new_file_publication_is_private_and_never_replaces_an_existing_name(self):
        store = self.open(writable=True)
        receipt = store.save_file('new.iv', b'print(7);\n', None, secrets.token_hex(32))
        self.assertIsNone(receipt.recovery_id)
        self.assertEqual(stat.S_IMODE((self.root/'new.iv').stat().st_mode), 0o600)
        with self.assertRaises(ProjectConflict):
            store.save_file('new.iv', b'overwrite', None, secrets.token_hex(32))
        self.assertEqual((self.root/'new.iv').read_bytes(), b'print(7);\n')
        self.assertEqual([item.name for item in (self.root/RECOVERY).iterdir()], ['.gitignore'])

    def test_outside_change_and_unknown_revisions_are_refused_before_publication(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        self.path.write_bytes(b'outside version')
        for expected in (revision, '0'*64):
            with self.assertRaises(ProjectConflict):
                self.save(store, revision=expected)
        self.assertEqual(self.path.read_bytes(), b'outside version')
        self.assertFalse(list((self.root/RECOVERY).glob('version-*')))

    def test_racing_writer_actual_displaced_inode_is_preserved_and_conflict_reported(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        exchange = storage._exchange

        def race(*arguments):
            self.path.write_bytes(b'writer in final publication window')
            exchange(*arguments)

        with patch('project_store._exchange', side_effect=race), self.assertRaises(ProjectConflict) as failure:
            self.save(store, revision=revision)
        self.assertEqual(self.path.read_bytes(), b'print(99);\n')
        self.assertEqual((self.root/RECOVERY/('version-'+failure.exception.recovery_id)).read_bytes(),
                         b'writer in final publication window')

    def test_symlink_swap_at_publication_does_not_write_through_to_outside_file(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        outside = self.base/'outside'
        outside.write_bytes(b'outside must stay unchanged')
        exchange = storage._exchange

        def race(*arguments):
            self.path.unlink()
            self.path.symlink_to(outside)
            exchange(*arguments)

        with patch('project_store._exchange', side_effect=race), self.assertRaises(ProjectConflict) as failure:
            self.save(store, revision=revision)
        self.assertEqual(outside.read_bytes(), b'outside must stay unchanged')
        displaced = self.root/RECOVERY/('version-'+failure.exception.recovery_id)
        self.assertTrue(displaced.is_symlink())
        self.assertFalse(self.path.is_symlink())
        with self.assertRaises(ProjectStoreError):
            self.save(store)

    def test_directory_swap_at_publication_keeps_every_displaced_child(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        exchange = storage._exchange

        def race(*arguments):
            self.path.unlink()
            self.path.mkdir()
            (self.path/'other-writer.txt').write_bytes(b'preserve this whole directory')
            exchange(*arguments)

        with patch('project_store._exchange', side_effect=race), self.assertRaises(ProjectConflict) as failure:
            self.save(store, revision=revision)
        displaced = self.root/RECOVERY/('version-'+failure.exception.recovery_id)
        self.assertEqual((displaced/'other-writer.txt').read_bytes(), b'preserve this whole directory')
        self.assertEqual(self.path.read_bytes(), b'print(99);\n')
        with self.assertRaisesRegex(ProjectStoreError, 'recovery folder'):
            self.save(store)

    def test_parent_symlink_and_path_traversal_cannot_escape_the_selected_root(self):
        store = self.open(writable=True)
        outside = self.base/'outside'
        outside.mkdir()
        (outside/'keep').write_bytes(b'keep')
        (self.root/'link').symlink_to(outside, target_is_directory=True)
        for name in ('../outside/keep', '/etc/passwd', './src/main.iv', 'src//main.iv',
                     'src/../main.iv', 'link/keep', RECOVERY+'/.gitignore', 'src\\main.iv', 'bad\nname', ''):
            with self.subTest(name=name), self.assertRaises((ProjectStoreError, OSError)):
                store.read_file(name)
        self.assertEqual((outside/'keep').read_bytes(), b'keep')

    def test_renamed_root_keeps_the_selected_directory_identity(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        renamed = self.base/'selected-inode'
        self.root.rename(renamed)
        outside = self.base/'unrelated'
        (outside/'src').mkdir(parents=True)
        (outside/'src/main.iv').write_bytes(b'unrelated')
        self.root.symlink_to(outside, target_is_directory=True)
        self.save(store, revision=revision)
        self.assertEqual((renamed/'src/main.iv').read_bytes(), b'print(99);\n')
        self.assertEqual((outside/'src/main.iv').read_bytes(), b'unrelated')

    def test_new_name_race_uses_atomic_no_replace_publication(self):
        store = self.open(writable=True)
        link = storage.os.link

        def race(*arguments, **options):
            (self.root/'new.iv').write_bytes(b'concurrent creator')
            return link(*arguments, **options)

        with patch('project_store.os.link', side_effect=race), self.assertRaises(FileExistsError):
            store.save_file('new.iv', b'private draft', None, secrets.token_hex(32))
        self.assertEqual((self.root/'new.iv').read_bytes(), b'concurrent creator')
        self.assertFalse(list((self.root/RECOVERY).glob('version-*')))

    def test_staging_disk_failure_keeps_original_and_cleans_private_temporaries(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        with patch('project_store._write_all', side_effect=OSError(errno.ENOSPC, 'disk full')):
            with self.assertRaises(OSError):
                self.save(store, revision=revision)
        self.assertEqual(self.path.read_bytes(), b'print(42);\n')
        self.assertEqual([item.name for item in (self.root/RECOVERY).iterdir()], ['.gitignore'])

    def test_post_publication_durability_failure_retains_both_versions_without_acknowledging(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        exchange = storage._exchange
        sync = storage.os.fsync
        published = False

        def publish(*arguments):
            nonlocal published
            exchange(*arguments)
            published = True

        def fail_after(descriptor):
            if published:
                raise OSError(errno.EIO, 'injected directory synchronization failure')
            return sync(descriptor)

        with patch('project_store._exchange', side_effect=publish), patch('project_store.os.fsync', side_effect=fail_after):
            with self.assertRaises(OSError):
                self.save(store, revision=revision)
        self.assertEqual(self.path.read_bytes(), b'print(99);\n')
        self.assertEqual([path.read_bytes() for path in (self.root/RECOVERY).glob('version-*')], [b'print(42);\n'])
        self.assertEqual(store._receipts, {})

    def test_save_checks_stream_large_versions_without_duplicate_python_buffers(self):
        original, replacement = b'a'*(4*1024*1024), b'b'*(4*1024*1024)
        self.path.write_bytes(original)
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        tracemalloc.start()
        try:
            receipt = self.save(store, replacement, revision=revision)
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        # Count extra Python allocations after the input buffer already exists;
        # this is not a process-RAM, page-cache or whole-desktop measurement.
        self.assertLess(peak, 1024*1024, f'save verification allocated {peak} extra bytes')
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertEqual((self.root/RECOVERY/('version-'+receipt.recovery_id)).read_bytes(), original)

    def test_unsupported_atomic_exchange_has_no_unsafe_replace_fallback(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        with patch('project_store._exchange', side_effect=OSError(errno.ENOSYS, 'unsupported')):
            with self.assertRaises(OSError):
                self.save(store, revision=revision)
        self.assertEqual(self.path.read_bytes(), b'print(42);\n')
        self.assertFalse(list((self.root/RECOVERY).glob('version-*')))

    def test_successful_retry_is_idempotent_but_changed_request_replay_is_refused(self):
        store = self.open(writable=True)
        revision = store.read_file('src/main.iv').revision
        identity = secrets.token_hex(32)
        first = self.save(store, revision=revision, request=identity)
        self.assertEqual(self.save(store, revision=revision, request=identity), first)
        self.assertEqual(len(list((self.root/RECOVERY).glob('version-*'))), 1)
        with self.assertRaisesRegex(ProjectStoreError, 'reused'):
            self.save(store, b'different request', revision=revision, request=identity)

    def test_hardlink_alias_content_is_preserved_and_elevated_bits_are_not_imported(self):
        outside = self.base/'outside-hardlink'
        os.link(self.path, outside)
        self.path.chmod(0o4640)
        store = self.open(writable=True)
        self.save(store)
        self.assertEqual(outside.read_bytes(), b'print(42);\n')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)

    def test_special_files_are_refused_without_opening_a_blocking_fifo(self):
        for kind in ('fifo', 'socket', 'symlink'):
            path = self.root/'unsupported'
            connection = None
            if kind == 'fifo':
                os.mkfifo(path)
            elif kind == 'socket':
                connection = socket.socket(socket.AF_UNIX)
                connection.bind(str(path))
            else:
                path.symlink_to(self.path)
            try:
                with self.subTest(kind=kind), self.assertRaises(ProjectStoreError):
                    ProjectStore(self.root, writable=True)
                self.assertFalse((self.root/RECOVERY).exists())
            finally:
                if connection:
                    connection.close()
                path.unlink()

    def test_special_file_replacement_after_open_is_refused_by_the_pinned_inode(self):
        store = self.open()
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ProjectStoreError):
            store.read_file('src/main.iv')
        self.path.unlink()
        outside = self.base/'outside-secret'
        outside.write_bytes(b'outside')
        self.path.symlink_to(outside)
        with self.assertRaises(ProjectStoreError):
            store.read_file('src/main.iv')
        self.assertEqual(outside.read_bytes(), b'outside')

    def test_source_and_recovery_quota_failures_do_not_publish(self):
        with self.assertRaises(ProjectStoreError):
            ProjectStore(self.root, limits=ProjectLimits(file_bytes=4))
        store = self.open(writable=True, limits=ProjectLimits(recovery_bytes=8))
        with self.assertRaisesRegex(ProjectStoreError, 'recovery storage'):
            self.save(store)
        self.assertEqual(self.path.read_bytes(), b'print(42);\n')

    def test_project_quotas_still_apply_after_earlier_directory_scans(self):
        for limits in (ProjectLimits(entries=2), ProjectLimits(project_bytes=12)):
            with self.subTest(limits=limits), ProjectStore(self.root, writable=True, limits=limits) as store:
                # Constructor and earlier inspections must not leave a shared
                # directory cursor at EOF and turn later totals into zero.
                store.read_file('src/main.iv')
                with self.assertRaisesRegex(ProjectStoreError, 'size limit'):
                    store.save_file('new.iv', b'too much', None, secrets.token_hex(32))
                self.assertFalse((self.root/'new.iv').exists())

    def test_recovery_entry_quota_remains_enforced_across_multiple_saves(self):
        store = self.open(writable=True, limits=ProjectLimits(recovery_entries=5))
        self.save(store, b'first')
        self.save(store, b'second')
        with self.assertRaisesRegex(ProjectStoreError, 'recovery storage'):
            self.save(store, b'third')
        self.assertEqual(self.path.read_bytes(), b'second')
        self.assertEqual(len(list((self.root/RECOVERY).glob('version-*'))), 2)

    def test_invalid_requests_and_closed_sessions_leave_descriptors_balanced(self):
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(10):
            with ProjectStore(self.root, writable=True) as store:
                revision = store.read_file('src/main.iv').revision
                for bad in (42, [], True):
                    with self.assertRaises(ProjectStoreError):
                        store.save_file('src/main.iv', b'no', bad, secrets.token_hex(32))
                with self.assertRaises(ProjectStoreError):
                    store.read_file([])
            store.close()
            with self.assertRaises(ProjectStoreError):
                store.read_file('src/main.iv')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_process_crashes_before_and_after_exchange_keep_both_contents(self):
        for phase in ('before', 'after'):
            self.path.write_bytes(b'original')
            code = '''import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import project_store as storage
store=storage.ProjectStore(Path(sys.argv[2]),writable=True)
revision=store.read_file('src/main.iv').revision
exchange=storage._exchange
def crash(*arguments):
    if sys.argv[3]=='after': exchange(*arguments)
    os._exit(75)
storage._exchange=crash
store.save_file('src/main.iv',b'private draft',revision,sys.argv[4])
raise AssertionError('save must not acknowledge after a crash')
'''
            identity = secrets.token_hex(32)
            result = subprocess.run([sys.executable, '-c', code, str(LIBRARY), str(self.root), phase, identity],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 75, result.stderr)
            recovery = self.root/RECOVERY/('version-'+identity)
            if phase == 'before':
                self.assertEqual((self.path.read_bytes(), recovery.read_bytes()), (b'original', b'private draft'))
            else:
                self.assertEqual((self.path.read_bytes(), recovery.read_bytes()), (b'private draft', b'original'))
            with ProjectStore(self.root) as reopened:
                self.assertEqual(reopened.read_file('src/main.iv').data, self.path.read_bytes())

    def test_workspace_copy_refuses_the_project_filesystem(self):
        store = self.open()
        destination = self.base/'ordinary-host-directory'
        destination.mkdir(mode=0o700)
        descriptor = os.open(destination, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            with self.assertRaisesRegex(ProjectStoreError, 'separate private filesystem'):
                store.copy_to(descriptor)
        finally:
            os.close(descriptor)
        self.assertEqual(list(destination.iterdir()), [])

    @unittest.skipUnless(shutil.which('bwrap'), 'real private workspace mount required')
    def test_real_private_workspace_excludes_recovery_and_keeps_outside_edit_conflicts(self):
        with ProjectStore(self.root, writable=True) as store:
            self.save(store)
        destination = self.base/'private-mount'
        destination.mkdir(mode=0o700)
        code = '''import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from project_store import ProjectStore,ProjectConflict,RECOVERY
root,destination=Path(sys.argv[2]),Path(sys.argv[3])
with ProjectStore(root,writable=True) as store:
    descriptor=os.open(destination,os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    try: copied=store.copy_to(descriptor)
    finally: os.close(descriptor)
    assert copied.files==1 and copied.bytes==11
    assert (destination/'src/main.iv').read_bytes()==b'print(99);\\n'
    assert not (destination/RECOVERY).exists()
    revision=store.revision_for('src/main.iv')
    assert revision is not None
    (root/'src/main.iv').write_bytes(b'outside edit after copy')
    assert store.revision_for('src/main.iv')==revision
    try: store.save_file('src/main.iv',b'private change',revision,'1'*64)
    except ProjectConflict: pass
    else: raise AssertionError('outside edit was silently overwritten')
    assert (root/'src/main.iv').read_bytes()==b'outside edit after copy'
print('PRIVATE_COPY_PASSED')
'''
        command = ['/usr/bin/bwrap', '--bind', '/', '/', '--dev', '/dev', '--unshare-user',
                   '--uid', str(os.getuid()), '--gid', str(os.getgid()), '--cap-drop', 'ALL',
                   '--perms', '0700', '--size', '16777216', '--tmpfs', str(destination), '--',
                   sys.executable, '-c', code, str(LIBRARY), str(self.root), str(destination)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PRIVATE_COPY_PASSED', result.stdout)
        self.assertEqual(list(destination.iterdir()), [])

    @unittest.skipUnless(shutil.which('bwrap'), 'real unprivileged mount namespaces required')
    def test_same_filesystem_bind_mounts_are_refused_by_mount_identity(self):
        outside = self.base/'outside'
        outside.mkdir()
        (outside/'data').write_bytes(b'not part of selected tree')
        code = ('import os,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
                'from project_store import ProjectStore,ProjectStoreError;'
                'root=Path(sys.argv[2]);assert root.stat().st_dev==(root/"src").stat().st_dev;'
                '\ntry: ProjectStore(root)\nexcept ProjectStoreError: print("BIND_REFUSED")'
                '\nelse: raise AssertionError("same-filesystem bind was accepted")')
        command = ['/usr/bin/bwrap', '--bind', '/', '/', '--dev', '/dev', '--unshare-user',
                   '--uid', str(os.getuid()), '--gid', str(os.getgid()), '--cap-drop', 'ALL',
                   '--bind', str(outside), str(self.root/'src'), '--', sys.executable,
                   '-c', code, str(LIBRARY), str(self.root)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('BIND_REFUSED', result.stdout)

    @unittest.skipUnless(shutil.which('git'), 'actual Git ignore behavior required')
    def test_recovery_versions_are_not_accidentally_added_by_git(self):
        store = self.open(writable=True)
        self.save(store)
        subprocess.run(['/usr/bin/git', 'init', str(self.root)], check=True, capture_output=True)
        subprocess.run(['/usr/bin/git', '-C', str(self.root), 'add', '.'], check=True, capture_output=True)
        listed = subprocess.check_output(['/usr/bin/git', '-C', str(self.root), 'ls-files'], text=True)
        self.assertIn('src/main.iv', listed)
        self.assertNotIn(RECOVERY, listed)
