"""Real Qt saves through kernel-authenticated messages and the private IO worker.

Adapter acceptance; actual managed app/profile acceptance is a separate gate.
"""
import json
import hashlib
import os
from pathlib import Path
import platform
import secrets
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_PROJECT_EDITOR_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
HAVE_QT = False
if platform.system() == 'Linux':
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMessageBox
        from PySide6.QtCore import Qt
        from editor import Editor
        from project_client import ProjectClient, ProjectConnection
        from project_channel import receive_request, ProjectChannelClosed
        from project_worker_host import ProjectWorker
        from launch_peer import LaunchPeer, open_launch_listener
        from isolation_scope import populated
        from managed_launch import _reply_project
        from project_review import ProjectReview
        HAVE_QT = True
    except ImportError:
        pass


@unittest.skipUnless(HAVE_QT and hasattr(os, 'getuid') and os.getuid() != 0,
                     'ordinary Linux user and real Qt required')
class ProjectEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if fixture:
            replacement = patch('project_worker_host.LIBRARY', Path(fixture))
            replacement.start()
            cls.addClassCleanup(replacement.stop)
        elif not REQUIRE_INSTALLED:
            raise unittest.SkipTest('actual root-owned worker fixture required')
        if REQUIRE_INSTALLED:
            for name in ('editor', 'editor_files', 'project_client', 'project_review', 'workspace_changes'):
                path = LIBRARY/(name+'.py')
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                        or Path(sys.modules[name].__file__) != path
                        or hashlib.sha256(path.read_bytes()).digest()
                           != hashlib.sha256((ROOT/'app'/path.name).read_bytes()).digest()):
                    raise RuntimeError('The installed persistent Editor module differs from verified source: '+name)
        cls.app = QApplication.instance() or QApplication(['invariant-project-editor-tests'])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.host = Path(self.temporary.name)
        (self.host/'main.iv').write_bytes(b'print(42);\n')
        if self._testMethodName == 'test_programming_review_acceptance_helper_real_pty':
            fixture = self.host/'session-work'
            (fixture/'empty').mkdir(parents=True)
            (fixture/'to-move').write_bytes(b'move this file\n')
            (fixture/'to-remove').write_bytes(b'remove this file\n')
        self.runtime = tempfile.TemporaryDirectory(prefix='invariant-launch-', dir='/run/user/'+str(os.getuid()))
        self.addCleanup(self.runtime.cleanup)
        self.workspace = Path(self.runtime.name)/'workspace'
        self.workspace.mkdir(mode=0o700)
        self.fds = tuple(os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC) for path in (self.host, self.workspace))
        self.addCleanup(lambda: [os.close(fd) for fd in self.fds])
        self.ready, self.allow_save, self.request_arrived = threading.Event(), threading.Event(), threading.Event()
        self.reply_ready, self.allow_reply = threading.Event(), threading.Event()
        self.errors = []
        self.worker = self.client = self.editor = None
        self.bad_receipt = False
        self.hold_reply = False
        self.hold_draft = False
        self.operations = []
        self.draft_arrived, self.allow_draft = threading.Event(), threading.Event()
        self.receipt_disconnected = False
        self.token = secrets.token_hex(32)
        self.listener, self.endpoint = self.enterContext(open_launch_listener(sender_credentials=True))
        self.peer = self.enterContext(LaunchPeer(os.getpid(), os.pidfd_open(os.getpid())))
        self.server = threading.Thread(target=self.serve, daemon=True)
        self.server.start()
        self.addCleanup(self.finish)
        if not self.ready.wait(10):
            self.fail('The actual IO worker did not become ready.')
        if self.errors:
            raise self.errors[0]
        connection = ProjectConnection(self.endpoint, self.token, self.workspace, 'Example project', True)
        self.client = ProjectClient(connection)
        self.editor = Editor(self.workspace/'main.iv', project_client=self.client)
        self.editor.show()
        self.app.processEvents()

    def serve(self):
        try:
            with ProjectWorker(*self.fds, editable=True) as worker:
                self.worker = worker
                worker.copy()
                self.ready.set()
                with self.listener.accept()[0] as connection:
                    connection.settimeout(8)
                    with receive_request(connection, self.peer, ready=True) as request:
                        if request.request_id != self.token:
                            raise ValueError('The adapter handshake did not match.')
                    self.listener.close()
                    connection.send(b'G')
                    while True:
                        try:
                            with receive_request(connection, self.peer) as request:
                                self.operations.append(request.operation)
                                if request.operation == 'save':
                                    self.request_arrived.set()
                                    if not self.allow_save.wait(8):
                                        raise TimeoutError('The test did not release its held save.')
                                if request.operation == 'quiesce':
                                    from project_channel import ProjectChannelError
                                    with self.assertRaises(ProjectChannelError):
                                        worker.request(request)
                                    reply = {'v':1,'id':request.request_id,'ok':False,'error':'unavailable'}
                                else:
                                    reply = worker.request(request)
                                if request.operation == 'draft' and self.hold_draft:
                                    self.draft_arrived.set()
                                    if not self.allow_draft.wait(8):
                                        raise TimeoutError('The test did not release its held draft receipt.')
                                if self.bad_receipt and request.operation == 'save':
                                    reply['id'] = '0'*64
                                if self.hold_reply and request.operation == 'save':
                                    self.reply_ready.set()
                                    if not self.allow_reply.wait(8):
                                        raise TimeoutError('The test did not release its held receipt.')
                                if not _reply_project(connection, reply):
                                    self.receipt_disconnected = True
                                    break
                        except ProjectChannelClosed:
                            break
        except BaseException as error:
            self.errors.append(error)
            self.ready.set()

    def finish(self):
        self.allow_save.set()
        self.allow_reply.set()
        self.allow_draft.set()
        if self.editor is not None and self.editor._drafting:
            self.until(lambda: not self.editor._drafting)
        if self.client is not None:
            self.assertTrue(self.client.close())
        if self.editor is not None:
            self.editor.text.document().setModified(False)
            self.editor.close()
            self.app.processEvents()
        self.server.join(10)
        self.assertFalse(self.server.is_alive(), 'The saving server did not stop.')
        self.assertEqual(self.errors, [])
        if self.worker is not None:
            self.assertFalse(populated(self.worker.lease.group))

    def wait_save(self):
        deadline = time.monotonic()+5
        while self.editor.saving and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertFalse(self.editor.saving, 'The editor save did not finish.')

    def edit(self, contents):
        self.editor.text.selectAll()
        self.editor.text.insertPlainText(contents)

    def until(self, condition, message='The project review did not finish.'):
        deadline = time.monotonic()+10
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(condition(), message)

    def review_window(self):
        dialog = ProjectReview(self.client,self.editor)
        dialog.show()
        def finish_review():
            self.allow_save.set()
            self.allow_reply.set()
            dialog.close()
            self.until(lambda: not dialog.io.isRunning())
            self.app.processEvents()
            self.assertIsNone(self.client.review_owner)
        self.addCleanup(finish_review)
        self.until(lambda: not dialog.busy)
        return dialog

    def test_actual_pty_tree_changes_are_reviewed_and_kept_through_authenticated_worker(self):
        from terminal import TerminalView
        terminal = TerminalView(['/bin/sh','-c',
            "mkdir -p nested/deeper; mv main.iv renamed.iv; printf '\\000\\377binary' > nested/deeper/data.bin; chmod 750 renamed.iv"], self.workspace)
        self.addCleanup(terminal.shutdown)
        self.until(lambda: terminal.session.closed)
        self.assertEqual(terminal.session.status, 0)
        dialog = self.review_window()
        self.allow_save.set()
        self.assertGreaterEqual(dialog.tree.topLevelItemCount(), 4)
        dialog.select_all()
        dialog.keep_selected()
        self.until(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        self.assertEqual(dialog.tree.topLevelItemCount(), 0, dialog.status.text())
        self.assertEqual((self.host/'renamed.iv').read_bytes(), b'print(42);\n')
        self.assertEqual((self.host/'renamed.iv').stat().st_mode & 0o777, 0o750)
        self.assertEqual((self.host/'nested/deeper/data.bin').read_bytes(), b'\0\xffbinary')
        self.assertFalse((self.host/'main.iv').exists())
        versions = list((self.host/'.invariant-recovery').glob('version-*'))
        self.assertTrue(any(path.is_file() and path.read_bytes() == b'print(42);\n' for path in versions))
        removal = TerminalView(['/bin/sh','-c','rm -rf -- nested'],self.workspace)
        self.addCleanup(removal.shutdown)
        self.until(lambda: removal.session.closed)
        self.assertEqual(removal.session.status, 0)
        dialog.refresh()
        self.until(lambda: not dialog.busy)
        # Selecting the removed parent includes its removed descendants.
        for index in range(dialog.tree.topLevelItemCount()):
            item = dialog.tree.topLevelItem(index)
            if item.data(0,Qt.ItemDataRole.UserRole).path == 'nested':
                item.setCheckState(0,Qt.CheckState.Checked)
        dialog.keep_selected()
        self.until(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        self.assertEqual(dialog.tree.topLevelItemCount(), 0, dialog.status.text())
        self.assertFalse((self.host/'nested').exists())
        versions = list((self.host/'.invariant-recovery').glob('version-*'))
        self.assertTrue(any(path.is_file() and path.read_bytes() == b'\0\xffbinary' for path in versions))
        self.assertGreaterEqual(len([path for path in versions if path.is_dir()]), 2)

    def test_review_keeps_exact_preview_and_leaves_later_private_edits_unkept(self):
        (self.workspace/'main.iv').write_bytes(b'print(50);\n')
        dialog = self.review_window()
        self.assertEqual(dialog.tree.topLevelItemCount(), 1)
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))
        self.until(lambda: not dialog.busy)
        self.assertEqual(dialog.preview.toPlainText(), 'print(50);\n')
        screenshot = os.environ.get('INVARIANT_REVIEW_SCREENSHOT')
        if screenshot:
            self.assertTrue(dialog.grab().save(screenshot))
        (self.workspace/'main.iv').write_bytes(b'print(60);\n')
        self.allow_save.set()
        dialog.select_all()
        dialog.keep_selected()
        self.until(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(50);\n')
        self.assertEqual((self.workspace/'main.iv').read_bytes(), b'print(60);\n')
        self.assertEqual(dialog.tree.topLevelItemCount(), 1)
        self.assertEqual(dialog.tree.topLevelItem(0).data(0,Qt.ItemDataRole.UserRole).kind, 'modified')

    def test_review_cancel_waits_for_pending_durable_change_before_releasing_ownership(self):
        (self.workspace/'main.iv').write_bytes(b'print(80);\n')
        dialog = self.review_window()
        dialog.select_all()
        dialog.keep_selected()
        self.until(self.request_arrived.is_set)
        dialog.reject()  # Escape must follow the same cleanup path as Close.
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertIs(self.client.review_owner, dialog)
        self.allow_save.set()
        self.until(lambda: not dialog.io.isRunning() and not dialog.awaiting)
        self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(self.client.review_owner)
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(80);\n')

    def test_review_host_conflict_keeps_private_and_host_versions(self):
        (self.workspace/'main.iv').write_bytes(b'print(70);\n')
        (self.host/'main.iv').write_bytes(b'another editor changed the host')
        dialog = self.review_window()
        self.allow_save.set()
        dialog.select_all()
        dialog.keep_selected()
        self.until(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        self.assertIn('not confirmed',dialog.status.text())
        self.assertEqual((self.workspace/'main.iv').read_bytes(),b'print(70);\n')
        self.assertEqual((self.host/'main.iv').read_bytes(),b'another editor changed the host')
        self.assertEqual(self.client.baseline.files['main.iv'].sha256,hashlib.sha256(b'print(42);\n').hexdigest())

    def test_cancelling_queued_sealed_uploads_closes_owned_duplicates(self):
        from workspace_changes import WorkspaceReview
        uploads = []
        with WorkspaceReview(self.workspace) as review:
            for index in range(3):
                name = 'queued-'+str(index)
                (self.workspace/name).write_bytes(bytes([index])*100)
                state = review.scan().files[name]
                upload = review.upload(name,state)
                uploads.append(upload)
                self.addCleanup(upload.close)
                self.client.save_upload(self.workspace/name,upload,lambda _reply: None)
        self.assertTrue(self.request_arrived.wait(3))
        self.assertTrue(self.client.close())
        self.allow_save.set()
        self.server.join(5)
        self.assertFalse(self.server.is_alive())
        self.assertEqual(self.errors,[])
        # After server cleanup, only the three original preview handles remain.
        held = []
        for entry in Path('/proc/self/fd').iterdir():
            try:
                if 'memfd:invariant-workspace-upload' in os.readlink(entry):
                    held.append(int(entry.name))
            except FileNotFoundError:
                pass
        self.assertEqual(set(held),{upload.descriptor for upload in uploads})
        self.assertEqual(self.client.callbacks,{})

    def test_programming_review_acceptance_helper_real_pty(self):
        from terminal import Terminal
        from programming_check import check_project_review, session_binary
        window = Terminal(self.workspace,['/bin/sh','-c','exit 0'],project_client=self.client)
        window.development_close = True
        window.show()
        self.addCleanup(window.close)
        self.allow_save.set()
        screenshot = os.environ.get('INVARIANT_REVIEW_FLOW_SCREENSHOT')
        check_project_review(window,Path(screenshot) if screenshot else None)
        self.assertEqual((self.host/'session-work/deep/data.bin').read_bytes(),session_binary())
        self.assertEqual((self.host/'session-work/moved.txt').read_bytes(),b'move this file\n')
        self.assertFalse((self.host/'session-work/to-remove').exists())
        self.assertFalse((self.host/'session-work/empty').exists())

    def test_terminal_close_cancel_keeps_workspace_and_saving_connection_alive(self):
        from terminal import Terminal
        window = Terminal(self.workspace,['/bin/sh','-c','exit 0'],project_client=self.client)
        window.show()
        def finish_terminal():
            window.development_close = True
            window.close()
        self.addCleanup(finish_terminal)
        (self.workspace/'unkept.iv').write_bytes(b'print(123);\n')
        with patch('terminal.QMessageBox.exec',return_value=0):
            self.assertFalse(window.close())
        self.assertTrue(window.isVisible())
        self.assertFalse(self.client.connection.closed)
        self.assertEqual((self.workspace/'unkept.iv').read_bytes(),b'print(123);\n')
        self.assertFalse((self.host/'unkept.iv').exists())

    def test_final_review_refusal_cannot_scan_keep_close_or_change_the_baseline(self):
        (self.workspace/'main.iv').write_bytes(b'print(99);\n')
        baseline = self.client.baseline
        dialog = ProjectReview(self.client,self.editor,final=True)
        dialog.show()
        self.addCleanup(dialog.close)
        self.until(lambda: not dialog.awaiting)
        self.assertFalse(dialog.quiesced)
        self.assertIsNone(dialog.current)
        self.assertFalse(dialog.finish_button.isEnabled())
        self.assertFalse(dialog.keep_button.isEnabled())
        dialog.refresh()
        dialog.finish_project()
        self.app.processEvents()
        self.assertIs(self.client.baseline,baseline)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.accepted_close)
        self.assertFalse(self.client.connection.closed)
        self.assertEqual((self.host/'main.iv').read_bytes(),b'print(42);\n')
        dialog.close()
        self.until(lambda: not dialog.io.isRunning())
        self.app.processEvents()
        self.assertIsNone(self.client.review_owner)

    def test_recovery_receipt_preserves_modified_state_baseline_and_original_source(self):
        baseline = self.client.baseline
        self.edit('print(101);\n')
        self.editor.recover_draft()
        self.until(lambda: not self.editor._drafting)
        self.assertEqual(self.editor.recovery_status.text(),'Recovery copy saved')
        self.assertTrue(self.editor.text.document().isModified())
        self.assertIs(self.client.baseline,baseline)
        self.assertEqual((self.host/'main.iv').read_bytes(),b'print(42);\n')
        drafts=list((self.host/'.invariant-recovery').glob('draft-*'))
        self.assertEqual([path.read_bytes() for path in drafts if not path.name.startswith('draft-record-')],[b'print(101);\n'])
        self.assertEqual((self.workspace/'main.iv').read_bytes(),b'print(42);\n')

    def test_normal_typing_debounces_into_an_acknowledged_draft_without_pressing_save(self):
        self.edit('print(106);\n')
        self.until(lambda: self.editor.recovery_status.text()=='Recovery copy saved')
        self.assertTrue(self.editor.text.document().isModified())
        self.assertEqual(self.operations,['draft'])
        self.assertEqual((self.host/'main.iv').read_bytes(),b'print(42);\n')
        self.editor.recover_draft()
        self.assertFalse(self.editor._drafting)
        self.assertEqual(self.operations,['draft'])

    def test_explicit_save_is_served_before_an_already_queued_recovery_copy(self):
        self.hold_draft = True
        self.edit('print(107);\n')
        self.editor.recover_draft()
        self.assertTrue(self.draft_arrived.wait(3))
        self.client.draft(self.workspace/'other.iv',b'other unsaved text',lambda _reply: None)
        self.allow_save.set()
        self.editor.save()
        self.allow_draft.set()
        self.until(lambda: not self.editor.saving and not self.client.callbacks)
        self.assertEqual(self.operations,['draft','revision','save','draft'])
        self.assertFalse(self.editor.text.document().isModified())
        self.assertEqual((self.host/'main.iv').read_bytes(),b'print(107);\n')
        self.assertNotIn('other.iv',self.client.baseline.files)

    def test_typing_during_delayed_draft_receipt_coalesces_newest_text_without_acknowledging_it_early(self):
        self.hold_draft = True
        self.edit('print(102);\n')
        self.editor.recover_draft()
        self.assertTrue(self.draft_arrived.wait(3))
        self.edit('print(103);\n')
        self.editor.draft_timer.stop()
        self.allow_draft.set()
        self.until(lambda: not self.editor._drafting)
        self.assertEqual(self.editor.recovery_status.text(),'Recovery pending')
        self.assertTrue(self.editor.text.document().isModified())
        self.editor.recover_draft()
        self.until(lambda: not self.editor._drafting)
        self.assertEqual(self.editor.recovery_status.text(),'Recovery copy saved')
        drafts=[path for path in (self.host/'.invariant-recovery').glob('draft-*') if not path.name.startswith('draft-record-')]
        self.assertEqual(len(drafts),1)
        self.assertEqual(drafts[0].read_bytes(),b'print(103);\n')
        self.assertEqual((self.host/'main.iv').read_bytes(),b'print(42);\n')

    def test_close_during_draft_waits_then_keeps_the_normal_unsaved_prompt(self):
        self.hold_draft = True
        self.edit('print(104);\n')
        self.editor.recover_draft()
        self.assertTrue(self.draft_arrived.wait(3))
        self.assertFalse(self.editor.close())
        self.assertTrue(self.editor.isVisible())
        self.allow_draft.set()
        with patch('editor.QMessageBox.question',return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.until(lambda: not self.editor._drafting)
            self.app.processEvents()
        prompt.assert_called_once()
        self.assertTrue(self.editor.isVisible())
        self.assertTrue(self.editor.text.document().isModified())

    def test_unknown_draft_completion_keeps_text_modified_and_disables_automatic_retry(self):
        self.hold_draft = True
        self.edit('print(105);\n')
        self.editor.recover_draft()
        self.assertTrue(self.draft_arrived.wait(3))
        self.client.connection.close()
        self.until(lambda: not self.editor._drafting)
        self.assertTrue(self.editor._draft_failed)
        self.assertTrue(self.editor.text.document().isModified())
        self.assertIn('not confirmed',self.editor.recovery_status.text())
        self.editor.recover_draft()
        self.assertFalse(self.editor._drafting)
        self.assertTrue(self.editor.isVisible())

    def test_durable_receipt_does_not_clear_edits_made_during_save(self):
        self.edit('print(7);\n')
        self.assertFalse(self.editor.save())
        self.assertTrue(self.editor.saving)
        self.assertTrue(self.editor.text.document().isModified())
        self.assertTrue(self.request_arrived.wait(3))
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(42);\n')
        self.edit('print(9);\n')
        self.allow_save.set()
        self.wait_save()
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(7);\n')
        self.assertTrue(self.editor.text.document().isModified())
        self.assertEqual(self.editor.text.toPlainText(), 'print(9);\n')
        self.editor.save_action.trigger()
        self.wait_save()
        self.assertFalse(self.editor.text.document().isModified())
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(9);\n')
        self.assertNotIn('/run/', self.editor.statusBar().currentMessage())

    def test_outside_change_keeps_host_version_and_private_draft_modified(self):
        (self.host/'main.iv').write_bytes(b'outside edit')
        self.allow_save.set()
        self.edit('print(8);\n')
        with patch('editor.QMessageBox.warning') as warning:
            self.editor.save_action.trigger()
            self.wait_save()
        self.assertTrue(self.editor.text.document().isModified())
        self.assertEqual((self.host/'main.iv').read_bytes(), b'outside edit')
        self.assertEqual((self.workspace/'main.iv').read_bytes(), b'print(8);\n')
        self.assertIn('keep both versions', warning.call_args.args[2])

    def test_mismatched_receipt_never_acknowledges_a_possibly_published_save(self):
        self.bad_receipt = True
        self.allow_save.set()
        self.edit('print(17);\n')
        with patch('editor.QMessageBox.warning') as warning:
            self.editor.save_action.trigger()
            self.wait_save()
        self.assertTrue(self.editor.text.document().isModified())
        self.assertTrue(self.client.connection.closed)
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(17);\n')
        self.assertIn('not confirmed', warning.call_args.args[2])

    def test_close_waits_for_durable_save_and_only_then_closes_the_editor(self):
        self.edit('print(18);\n')
        with patch('editor.QMessageBox.question', return_value=QMessageBox.StandardButton.Save):
            self.assertFalse(self.editor.close())
        self.assertTrue(self.editor.isVisible())
        self.assertTrue(self.editor.saving)
        self.allow_save.set()
        self.wait_save()
        self.app.processEvents()
        self.assertFalse(self.editor.isVisible())
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(18);\n')

    def test_disconnection_before_late_receipt_keeps_unconfirmed_draft_available(self):
        self.hold_reply = True
        self.allow_save.set()
        self.edit('print(23);\n')
        self.editor.save_action.trigger()
        self.assertTrue(self.reply_ready.wait(3))
        # Publication really happened, but no receipt reached the editor.
        self.assertEqual((self.host/'main.iv').read_bytes(), b'print(23);\n')
        with patch('editor.QMessageBox.warning') as warning:
            self.client.connection.close()
            self.wait_save()
        self.assertTrue(self.editor.text.document().isModified())
        self.assertTrue(self.editor.isVisible())
        self.assertEqual(self.editor.text.toPlainText(), 'print(23);\n')
        self.allow_reply.set()
        self.server.join(5)
        self.assertFalse(self.server.is_alive())
        self.assertTrue(self.receipt_disconnected)
        self.assertEqual(self.errors, [])
        self.assertTrue(self.editor.isVisible())
        self.assertIn('not confirmed', warning.call_args.args[2])
        self.assertFalse(populated(self.worker.lease.group))
