"""Real retained-version preview and non-replacing copy publication."""
import hashlib
import array
import json
import os
from pathlib import Path
import platform
import secrets
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = os.environ.get('INVARIANT_REQUIRE_RECOVERY_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
LINUX = platform.system() == 'Linux' and os.getuid() != 0 if hasattr(os, 'getuid') else False
HAVE_QT = False
if LINUX:
    from project_store import ProjectStore, ProjectStoreError, RECOVERY
    from project_channel import ProjectChannelError
    from recovery_io import RecoveryCatalog, export_copy
    from project_worker_host import ProjectWorker, MODULES
    from isolation_scope import populated
    from launch_peer import LaunchPeer
    from sandbox import memory_file, seal
    try:
        from PySide6.QtWidgets import QApplication
        from recovery import RecoveryWindow
        HAVE_QT = True
    except ImportError:
        pass


@unittest.skipUnless(LINUX, 'ordinary Linux user required')
class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)
        if INSTALLED:
            for name in (*MODULES, 'project_worker_host.py'):
                path = LIBRARY/name
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                        or hashlib.sha256(path.read_bytes()).digest()
                           != hashlib.sha256((ROOT/'app'/name).read_bytes()).digest()):
                    raise RuntimeError('Installed recovery code differs from verified source: '+name)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.project, self.target = self.base/'project', self.base/'copies'
        self.project.mkdir()
        self.target.mkdir()
        (self.project/'main.iv').write_bytes(b'print(41);\n')
        self.fds = [os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                    for path in (self.project, self.target)]
        self.addCleanup(lambda: [os.close(fd) for fd in self.fds])
        with ProjectStore.from_directory_fd(self.fds[0], writable=True) as store:
            revision = store.read_file('main.iv').revision
            self.key = store.save_file('main.iv', b'print(42);\n', revision, secrets.token_hex(32)).recovery_id
        self.version = self.project/RECOVERY/('version-'+self.key)
        self.catalog = self.enterContext(RecoveryCatalog(self.fds[0]))

    def test_real_retained_version_preview_and_exact_copy(self):
        row = self.catalog.page()['items'][0]
        self.assertEqual((row['key'], row['label'], row['kind']), (self.key, 'main.iv', 'file'))
        with self.catalog.snapshot(self.key) as preview:
            self.assertEqual(os.pread(preview.descriptor, 100, 0), b'print(41);\n')
            # An outside writer changes the retained inode after preview.
            self.version.write_bytes(b'changed after preview')
            digest = export_copy(self.fds[1], 'main-recovered.iv', preview.descriptor, preview.size)
            self.assertEqual(digest, preview.sha256)
        self.assertEqual((self.target/'main-recovered.iv').read_bytes(), b'print(41);\n')
        self.assertEqual(stat.S_IMODE((self.target/'main-recovered.iv').stat().st_mode), 0o600)
        self.assertEqual(self.version.read_bytes(), b'changed after preview')
        self.assertEqual((self.project/'main.iv').read_bytes(), b'print(42);\n')

    def test_existing_file_and_symlink_are_never_replaced(self):
        original = self.base/'outside'
        original.write_bytes(b'keep this')
        (self.target/'exists').write_bytes(b'also keep this')
        (self.target/'link').symlink_to(original)
        with self.catalog.snapshot(self.key) as preview:
            for name in ('exists', 'link'):
                with self.assertRaises(FileExistsError):
                    export_copy(self.fds[1], name, preview.descriptor, preview.size)
        self.assertEqual(original.read_bytes(), b'keep this')
        self.assertEqual((self.target/'exists').read_bytes(), b'also keep this')
        self.assertTrue((self.target/'link').is_symlink())
        self.assertEqual(len(list(self.target.iterdir())), 2)

    def test_retained_link_fifo_and_folder_are_listed_but_never_opened(self):
        for kind in ('link', 'fifo', 'folder'):
            key = secrets.token_hex(32)
            name = self.project/RECOVERY/('version-'+key)
            if kind == 'link':
                name.symlink_to('/etc/passwd')
            elif kind == 'fifo':
                os.mkfifo(name)
            else:
                name.mkdir()
            row = next(row for row in self.catalog.page()['items'] if row['key'] == key)
            self.assertEqual(row['kind'], 'unsupported')
            with self.assertRaises(ProjectStoreError):
                self.catalog.snapshot(key)
        # Recovery is available even when the project itself contains a FIFO.
        os.mkfifo(self.project/'unrelated-pipe')
        with self.catalog.snapshot(self.key) as preview:
            self.assertEqual(preview.size, 11)

    def test_record_paths_are_labels_only_and_duplicate_fields_fall_back(self):
        record = self.project/RECOVERY/('record-'+self.key+'.json')
        record.write_text(json.dumps({'format': 1, 'request_id': self.key,
                                     'path': '../../<script>\u202efake\n'}))
        row = self.catalog.page()['items'][0]
        self.assertEqual(row['label'], '../../<script>\ufffdfake\ufffd')
        with self.catalog.snapshot(self.key) as preview:
            self.assertEqual(os.pread(preview.descriptor, 100, 0), b'print(41);\n')
        record.write_text('{"format":1,"format":1}')
        self.assertEqual(self.catalog.page()['items'][0]['label'], 'Retained copy')
        record.write_bytes(b' ' * 32769)
        self.assertEqual(self.catalog.page()['items'][0]['label'], 'Retained copy')

    def test_absent_recovery_creates_no_state(self):
        with RecoveryCatalog(self.fds[1]) as empty:
            self.assertEqual(empty.page(), {'items': [], 'next': None})
            with self.assertRaises(ProjectStoreError):
                empty.snapshot(self.key)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_bad_keys_names_and_unsafe_recovery_folder_are_refused(self):
        with self.catalog.snapshot(self.key) as preview:
            for name in ('../escape', '/absolute', '', '.', '..', 'a\\b', 'nul\0x', RECOVERY):
                with self.assertRaises(ProjectStoreError):
                    export_copy(self.fds[1], name, preview.descriptor, preview.size)
        for key in ('../main.iv', self.key.upper(), None):
            with self.assertRaises(ProjectStoreError):
                self.catalog.snapshot(key)
        (self.project/RECOVERY).chmod(0o755)
        with self.assertRaises(ProjectStoreError):
            self.catalog.page()
        self.assertEqual(list(self.target.iterdir()), [])

    def test_paged_catalog_and_bounded_review(self):
        recovery = self.project/RECOVERY
        for _ in range(8):
            (recovery/('version-'+secrets.token_hex(32))).write_bytes(b'x')
        seen, offset = [], 0
        while offset is not None:
            page = self.catalog.page(offset)
            self.assertLessEqual(len(page['items']), 4)
            seen.extend(row['key'] for row in page['items'])
            offset = page['next']
        self.assertEqual(len(set(seen)), 9)
        for number in range(513):
            (recovery/('extra-'+str(number))).touch()
        with self.assertRaisesRegex(ProjectStoreError, '512-entry'):
            self.catalog.page()

    def test_write_or_sync_failure_keeps_original_and_never_reports_success(self):
        with self.catalog.snapshot(self.key) as preview:
            with patch('recovery_io._write_all', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    export_copy(self.fds[1], 'failed.iv', preview.descriptor, preview.size)
            self.assertEqual(list(self.target.iterdir()), [])
            real_sync = os.fsync
            def fail_directory(descriptor):
                if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                    raise OSError('directory sync failed')
                real_sync(descriptor)
            with patch('recovery_io.os.fsync', side_effect=fail_directory):
                with self.assertRaises(OSError):
                    export_copy(self.fds[1], 'unconfirmed.iv', preview.descriptor, preview.size)
        self.assertEqual(self.version.read_bytes(), b'print(41);\n')
        self.assertEqual((self.target/'unconfirmed.iv').read_bytes(), b'print(41);\n')

    def test_actual_recovery_and_export_workers_with_separate_grants(self):
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if not INSTALLED and not fixture:
            self.skipTest('root-owned actual worker fixture required')
        replacement = patch('project_worker_host.LIBRARY', Path(fixture)) if fixture else patch.dict(os.environ, {})
        with replacement:
            with ProjectWorker(self.fds[0], purpose='recovery') as reader:
                reader_proof = reader.resource_evidence()
                self.assertEqual(reader.recovery_page()['items'][0]['key'], self.key)
                self.assertTrue(os.statvfs(reader.peer.proc/'root/project').f_flag & os.ST_RDONLY)
                self.assertFalse((reader.peer.proc/'root/workspace').exists())
                with self.assertRaises(ProjectChannelError):
                    reader.copy()
                with reader.recovery_preview(self.key) as preview:
                    self.version.write_bytes(b'outside mutation after snapshot')
                    with ProjectWorker(self.fds[1], purpose='export', editable=True) as writer:
                        writer_proof = writer.resource_evidence()
                        self.assertEqual(writer_proof['group'], reader_proof['group'])
                        self.assertEqual(writer.lease.group.parent, reader.lease.group.parent)
                        self.assertTrue(reader_proof['verified'] and writer_proof['verified'])
                        self.assertEqual(writer.export_copy('recovered.iv', preview), preview.sha256)
                        with self.assertRaises(ProjectStoreError):
                            writer.export_copy('recovered.iv', preview)
                        with self.assertRaises(ProjectChannelError):
                            writer.recovery_page()
                        writer_group = writer.lease.group
                reader_group = reader.lease.group
            self.assertFalse(populated(reader_group))
            self.assertFalse(populated(writer_group))
        self.assertEqual((self.target/'recovered.iv').read_bytes(), b'print(41);\n')
        self.assertEqual((self.project/'main.iv').read_bytes(), b'print(42);\n')

    def test_bad_preview_handles_are_refused_and_imports_are_closed(self):
        worker = ProjectWorker(self.fds[0], purpose='recovery')
        self.addCleanup(worker.close)
        worker.peer = LaunchPeer(os.getpid(), os.pidfd_open(os.getpid()))
        worker.channel, sender = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(sender.close)
        worker.channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        worker.channel.settimeout(1)
        sealed, unsealed = memory_file('sealed-preview-test'), memory_file('unsealed-preview-test')
        self.addCleanup(os.close, sealed)
        self.addCleanup(os.close, unsealed)
        seal(sealed)
        baseline = len(os.listdir('/proc/self/fd'))
        for size, ok, handles in ((0, True, []), (0, True, [unsealed]),
                (1, True, [sealed]), (False, True, [sealed]),
                (0, False, [sealed]), (0, True, [sealed, sealed])):
            reply = {'v': 1, 'id': self.key, 'ok': ok, 'size': size, 'sha256': '0'*64}
            ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', handles))] if handles else []
            sender.sendmsg([json.dumps(reply).encode()], ancillary)
            with self.assertRaises(ProjectChannelError):
                worker._receive(contents=True)
            self.assertEqual(len(os.listdir('/proc/self/fd')), baseline)


@unittest.skipUnless(LINUX and HAVE_QT, 'ordinary Linux user and Qt required')
class RecoveryWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if fixture:
            replacement = patch('project_worker_host.LIBRARY', Path(fixture))
            replacement.start()
            cls.addClassCleanup(replacement.stop)
        elif not INSTALLED:
            raise unittest.SkipTest('root-owned actual worker fixture required')
        if INSTALLED:
            for name in ('recovery.py', 'recovery_io.py'):
                path = LIBRARY/name
                if (path.stat().st_uid != 0 or path.stat().st_mode & 0o022
                        or hashlib.sha256(path.read_bytes()).digest()
                           != hashlib.sha256((ROOT/'app'/name).read_bytes()).digest()):
                    raise RuntimeError('The installed recovery UI differs from source: '+name)
        cls.app = QApplication.instance() or QApplication(['invariant-recovery-tests'])

    def setUp(self):
        RecoveryTests.setUp(self)
        self.groups = []
        start = ProjectWorker.start
        def observe(worker):
            result = start(worker)
            self.groups.append(worker.lease.group)
            return result
        self.enterContext(patch('project_worker_host.ProjectWorker.start', observe))
        self.window = RecoveryWindow(self.project)
        self.window.show()
        self.addCleanup(self.finish)
        self.until(lambda: not self.window.busy)

    def until(self, condition):
        deadline = time.monotonic()+15
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(condition(), self.window.status.text())

    def finish(self):
        self.window.close()
        self.until(lambda: not self.window.io.isRunning())
        self.app.processEvents()
        self.assertTrue(self.window.io.cleanup_complete)
        self.assertTrue(all(not populated(group) for group in self.groups))
        # Dispose owned windows while QApplication is alive, rather than
        # leaving Python/Qt cycles for Qt6.12's interpreter cleanup visitor.
        from PySide6.QtCore import QCoreApplication,QEvent
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)

    def test_actual_window_preview_and_save_copy_keep_originals(self):
        self.assertEqual(self.window.candidates.count(), 1)
        self.assertFalse(self.window.save.isEnabled())
        self.window.candidates.setCurrentRow(0)
        self.until(lambda: not self.window.busy)
        self.assertTrue(self.window.save.isEnabled())
        self.assertEqual(self.window.preview.toPlainText(), 'print(41);\n')
        screenshot = os.environ.get('INVARIANT_RECOVERY_SCREENSHOT')
        if screenshot:
            self.assertTrue(self.window.grab().save(screenshot))
        self.version.write_bytes(b'changed after the preview')
        path = self.target/'restored.iv'
        self.window.save_to(path)
        self.until(lambda: not self.window.busy)
        self.assertEqual(path.read_bytes(), b'print(41);\n')
        self.assertIn('Saved restored.iv', self.window.status.text())
        self.window.save_to(path)
        self.until(lambda: not self.window.busy)
        self.assertIn('not confirmed', self.window.status.text())
        self.assertTrue(self.window.save.isEnabled())
        self.assertEqual(path.read_bytes(), b'print(41);\n')
        self.assertEqual(self.version.read_bytes(), b'changed after the preview')
        self.assertEqual((self.project/'main.iv').read_bytes(), b'print(42);\n')
        proofs = self.window.io.resource_proofs
        self.assertEqual(set(proofs), {'reader', 'export'})
        self.assertEqual(proofs['reader']['group'], proofs['export']['group'])
        self.assertTrue(all(proof['verified'] for proof in proofs.values()))

    def test_refused_shared_policy_releases_ui_without_starting_a_scope(self):
        from isolation_scope import ScopeError
        self.finish()
        count = len(self.groups)
        with patch('project_worker_host.prepare_programming_group', side_effect=ScopeError('policy refused')), \
                patch('project_worker_host.ScopeLease') as lease:
            self.window = RecoveryWindow(self.project)
            self.window.show()
            self.until(lambda: not self.window.busy)
            lease.assert_not_called()
            self.assertEqual(len(self.groups), count)
            self.assertEqual(self.window.io.resource_proofs, {})
            self.assertIn('could not be confirmed', self.window.status.text())
            self.assertTrue(self.window.refresh.isEnabled())
            self.assertFalse(self.window.save.isEnabled())
        self.assertEqual((self.project/'main.iv').read_bytes(), b'print(42);\n')

    def test_actual_unsaved_draft_is_labeled_previewed_and_exported_without_replacing_source(self):
        from project_store import DraftStore
        data=b'print("unsaved recovery");\n'
        with ProjectStore(self.project,writable=True) as store:
            receipt=DraftStore(store,secrets.token_hex(32)).save('main.iv',data,1,secrets.token_hex(32),hashlib.sha256(data).hexdigest())
        self.window.load(0)
        self.until(lambda: not self.window.busy)
        selected=None
        for index in range(self.window.candidates.count()):
            item=self.window.candidates.item(index)
            if 'Unsaved draft' in item.text():
                selected=item
                break
        self.assertIsNotNone(selected)
        self.window.candidates.setCurrentItem(selected)
        self.until(lambda: not self.window.busy)
        self.assertEqual(self.window.current_key,(receipt.key,True))
        self.assertEqual(self.window.preview.toPlainText(),data.decode())
        path=self.target/'recovered-draft.iv'
        self.window.save_to(path)
        self.until(lambda: not self.window.busy)
        self.assertEqual(path.read_bytes(),data)
        self.assertEqual((self.project/'main.iv').read_bytes(),b'print(42);\n')
        self.assertEqual((self.project/RECOVERY/('draft-'+receipt.key)).read_bytes(),data)

    def test_draft_recovery_acceptance_helper_uses_the_actual_window_and_workers(self):
        from draft_flow import exercise_draft_recovery_window
        from programming_check import draft_crash_source
        from project_store import DraftStore
        data=draft_crash_source('kill').encode('utf-8')
        original=(self.project/'main.iv').read_bytes()
        with ProjectStore(self.project,writable=True) as store:
            receipt=DraftStore(store,secrets.token_hex(32)).save('main.iv',data,1,secrets.token_hex(32),hashlib.sha256(data).hexdigest())
        proof=exercise_draft_recovery_window(self.app,{'project':str(self.project),'key':receipt.key,
            'mode':'kill','source_sha256':hashlib.sha256(original).hexdigest()})
        for name,value in proof['checks'].items():
            self.assertEqual(value,self.app.platformName()=='wayland' if name=='draft_recovery_native_wayland' else True)
        self.assertTrue(proof['frame']['sha256'])

    def test_close_waits_for_pending_preview_and_verified_worker_cleanup(self):
        entered, release = threading.Event(), threading.Event()
        preview = ProjectWorker.recovery_preview
        def held(worker, key):
            entered.set()
            if not release.wait(8):
                raise TimeoutError('test did not release preview')
            return preview(worker, key)
        with patch('project_worker_host.ProjectWorker.recovery_preview', held):
            self.window.candidates.setCurrentRow(0)
            self.until(entered.is_set)
            self.window.close()
            try:
                self.assertTrue(self.window.isVisible())
                self.assertTrue(self.window.io.isRunning())
                self.assertFalse(self.window.save.isEnabled())
            finally:
                release.set()
            self.until(lambda: not self.window.io.isRunning())
            self.app.processEvents()
            self.assertFalse(self.window.isVisible())
        self.assertTrue(all(not populated(group) for group in self.groups))


if __name__ == '__main__':
    unittest.main()
