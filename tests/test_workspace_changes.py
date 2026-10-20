"""Real private-workspace diffs and immutable review-to-upload snapshots."""
import hashlib
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = os.environ.get('INVARIANT_REQUIRE_WORKSPACE_CHANGE_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
if platform.system() == 'Linux':
    import fcntl
    import workspace_changes as workspace_module
    from workspace_changes import (WorkspaceReview, WorkspaceError, ReviewCancelled,
                                   ReviewLimits, changes)


@unittest.skipUnless(platform.system() == 'Linux', 'Linux descriptor and seal support required')
class WorkspaceChangesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if INSTALLED:
            path = LIBRARY/'workspace_changes.py'
            info = path.lstat()
            if (info.st_uid != 0 or info.st_mode & 0o022 or Path(workspace_module.__file__) != path
                    or hashlib.sha256(path.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app'/path.name).read_bytes()).digest()):
                raise RuntimeError('The installed workspace review differs from verified source.')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base/'workspace'
        self.root.mkdir(mode=0o700)
        (self.root/'src').mkdir()
        (self.root/'src/main.iv').write_bytes(b'print(41);\n')
        (self.root/'removed').write_bytes(b'remove this')
        (self.root/'moved').write_bytes(b'move this')
        (self.root/'script.sh').write_bytes(b'#!/bin/sh\nexit 0\n')
        (self.root/'script.sh').chmod(0o600)
        self.review = self.enterContext(WorkspaceReview(self.root))
        self.before = self.review.scan()

    def test_shell_add_edit_remove_rename_and_permission_changes(self):
        (self.root/'src/main.iv').write_bytes(b'print(42);\n')
        (self.root/'created.bin').write_bytes(b'\0\xff\x80binary')
        (self.root/'removed').unlink()
        (self.root/'moved').rename(self.root/'renamed')
        (self.root/'script.sh').chmod(0o700)
        (self.root/'new-folder').mkdir()
        (self.root/'new-folder/child').write_bytes(b'new nested file')
        rows = {row.path: row for row in changes(self.before, self.review.scan())}
        self.assertEqual({path:row.kind for path,row in rows.items()}, {
            'src/main.iv':'modified','created.bin':'added','removed':'removed',
            'renamed':'renamed','script.sh':'permissions','new-folder':'added','new-folder/child':'added'})
        self.assertEqual(rows['renamed'].previous_path, 'moved')
        self.assertEqual(rows['created.bin'].after.sha256, hashlib.sha256(b'\0\xff\x80binary').hexdigest())

    def test_identical_replacement_inode_is_not_an_edit_and_ambiguous_rename_is_not_guessed(self):
        replacement = self.root/'replacement'
        replacement.write_bytes((self.root/'src/main.iv').read_bytes())
        replacement.chmod(self.before.files['src/main.iv'].mode)
        replacement.replace(self.root/'src/main.iv')
        self.assertEqual(changes(self.before, self.review.scan()), ())
        (self.root/'removed').unlink()
        (self.root/'copy-one').write_bytes(b'remove this')
        (self.root/'copy-two').write_bytes(b'remove this')
        rows = {row.path:row.kind for row in changes(self.before, self.review.scan())}
        self.assertEqual(rows, {'removed':'removed','copy-one':'added','copy-two':'added'})

    def test_file_replaced_by_folder_is_explicit(self):
        (self.root/'removed').unlink()
        (self.root/'removed').mkdir()
        row = next(row for row in changes(self.before, self.review.scan()) if row.path == 'removed')
        self.assertEqual((row.kind, row.entry_type), ('type_changed','folder'))

    def test_links_fifo_socket_and_reserved_recovery_are_reported_without_following(self):
        outside = self.base/'outside'
        outside.write_bytes(b'private outside contents')
        (self.root/'outside-link').symlink_to(outside)
        os.mkfifo(self.root/'pipe')
        connection = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        connection.bind(str(self.root/'socket'))
        recovery = self.root/'.INVARIANT-RECOVERY'
        recovery.mkdir()
        os.mkfifo(recovery/'never-open')
        started = time.monotonic()
        after = self.review.scan()
        self.assertLess(time.monotonic()-started, 2)
        self.assertEqual(set(after.unsupported), {'outside-link','pipe','socket','.INVARIANT-RECOVERY'})
        self.assertNotIn('outside-link', after.files)
        self.assertFalse(any('never-open' in path for path in after.files))
        self.assertEqual(outside.read_bytes(), b'private outside contents')

    def test_binary_upload_seals_exact_reviewed_bytes_independently_of_later_edits(self):
        data = b'\x00\xffbinary\x80'*10000
        (self.root/'new.bin').write_bytes(data)
        after = self.review.scan()
        with self.review.upload('new.bin', after.files['new.bin']) as upload:
            (self.root/'new.bin').write_bytes(b'newer edit')
            self.assertEqual(os.pread(upload.descriptor, len(data)+1, 0), data)
            self.assertEqual(os.fstat(upload.descriptor).st_size, len(data))
            self.assertEqual(upload.state.sha256, hashlib.sha256(data).hexdigest())
            with self.assertRaises(PermissionError):
                os.pwrite(upload.descriptor, b'overwrite', 0)
            required = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
            self.assertEqual(fcntl.fcntl(upload.descriptor, fcntl.F_GET_SEALS) & required, required)
        self.assertEqual(upload.descriptor, -1)

    def test_post_review_change_and_file_or_parent_symlink_swap_refuse_upload(self):
        baseline = len(os.listdir('/proc/self/fd'))
        (self.root/'src/main.iv').write_bytes(b'changed after review')
        with self.assertRaisesRegex(WorkspaceError, 'after review'):
            self.review.upload('src/main.iv', self.before.files['src/main.iv'])
        (self.root/'src').rename(self.root/'original-src')
        outside = self.base/'outside-folder'
        outside.mkdir()
        (outside/'main.iv').write_bytes(b'secret')
        (self.root/'src').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(WorkspaceError):
            self.review.upload('src/main.iv', self.before.files['src/main.iv'])
        self.assertEqual(len(os.listdir('/proc/self/fd')), baseline)
        self.assertEqual((outside/'main.iv').read_bytes(), b'secret')

    def test_empty_file_upload_and_path_validation(self):
        (self.root/'empty').touch()
        state = self.review.scan().files['empty']
        with self.review.upload('empty', state) as upload:
            self.assertEqual(os.fstat(upload.descriptor).st_size, 0)
        for path in ('../outside','/etc/passwd','src/../removed','./removed','src\\main.iv','x\0y'):
            with self.assertRaises(WorkspaceError):
                self.review.upload(path, state)

    def test_renamed_root_stays_pinned_when_old_name_becomes_symlink(self):
        moved = self.base/'original-workspace'
        self.root.rename(moved)
        outside = self.base/'outside-folder'
        outside.mkdir()
        (outside/'secret').write_bytes(b'private')
        self.root.symlink_to(outside, target_is_directory=True)
        after = self.review.scan()
        self.assertEqual(changes(self.before, after), ())
        self.assertNotIn('secret', after.files)

    def test_limits_and_cancellation_never_prepare_an_upload(self):
        with WorkspaceReview(self.root, limits=ReviewLimits(entries=2)) as bounded:
            with self.assertRaisesRegex(WorkspaceError, 'too many entries'):
                bounded.scan()
        with WorkspaceReview(self.root, limits=ReviewLimits(total_bytes=2)) as bounded:
            with self.assertRaisesRegex(WorkspaceError, 'total review size'):
                bounded.scan()
        with WorkspaceReview(self.root, limits=ReviewLimits(file_bytes=2)) as bounded:
            self.assertIn('removed', bounded.scan().unsupported)
        stop = threading.Event()
        with WorkspaceReview(self.root, cancelled=stop) as cancellable:
            stop.set()
            with self.assertRaises(ReviewCancelled):
                cancellable.scan()
            with self.assertRaises(ReviewCancelled):
                cancellable.upload('removed', self.before.files['removed'])
        self.assertEqual(changes(self.before, self.review.scan()), ())

    def test_changed_contents_during_scan_are_not_presented_as_a_stable_version(self):
        path = self.root/'changing.bin'
        path.write_bytes(b'a'*131072)
        inode, changed = path.stat().st_ino, []
        read = os.read
        def racing_read(descriptor, maximum):
            piece = read(descriptor, maximum)
            if piece and not changed and os.fstat(descriptor).st_ino == inode:
                path.write_bytes(b'b'*131072)
                changed.append(True)
            return piece
        with patch('workspace_changes.os.read', side_effect=racing_read):
            with self.assertRaisesRegex(WorkspaceError, 'changed during review'):
                self.review.scan()
        self.assertTrue(changed)
        self.assertEqual(self.review.scan().files['changing.bin'].sha256, hashlib.sha256(b'b'*131072).hexdigest())

    def test_large_review_streams_and_cancellation_during_upload_closes_staging(self):
        path = self.root/'large.bin'
        path.write_bytes(b'a'*(4*1024*1024))
        tracemalloc.start()
        try:
            after = self.review.scan()
            with self.review.upload('large.bin', after.files['large.bin']) as upload:
                self.assertEqual(os.fstat(upload.descriptor).st_size, 4*1024*1024)
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1024*1024)  # Python allocations, not process/kernel RAM.
        stop, read = threading.Event(), os.read
        with WorkspaceReview(self.root, cancelled=stop) as review:
            baseline = len(os.listdir('/proc/self/fd'))
            def cancel_after_first_piece(descriptor, maximum):
                piece = read(descriptor, maximum)
                if piece:
                    stop.set()
                return piece
            with patch('workspace_changes.os.read', side_effect=cancel_after_first_piece):
                with self.assertRaises(ReviewCancelled):
                    review.upload('large.bin', after.files['large.bin'])
            self.assertEqual(len(os.listdir('/proc/self/fd')), baseline)

    @unittest.skipUnless(Path('/usr/bin/bwrap').is_file(), 'real bubblewrap mount setup required')
    def test_same_filesystem_bind_is_refused_before_reading_outside_contents(self):
        outside = self.base/'outside-folder'
        outside.mkdir()
        (outside/'secret').write_bytes(b'outside contents')
        code = ('import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
                'from workspace_changes import WorkspaceReview,WorkspaceError;'
                'root=Path(sys.argv[2]);assert root.stat().st_dev==(root/"src").stat().st_dev;'
                '\ntry:\n with WorkspaceReview(root) as review: review.scan()'
                '\nexcept WorkspaceError: print("BIND_REFUSED")'
                '\nelse: raise AssertionError("same-filesystem bind accepted")')
        command = ['/usr/bin/bwrap','--bind','/','/','--dev','/dev','--unshare-user',
            '--uid',str(os.getuid()),'--gid',str(os.getgid()),'--cap-drop','ALL',
            '--bind',str(outside),str(self.root/'src'),'--',sys.executable,
            '-c',code,str(LIBRARY),str(self.root)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('BIND_REFUSED', result.stdout)


if __name__ == '__main__':
    unittest.main()
