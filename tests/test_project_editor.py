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
        from editor import Editor
        from project_client import ProjectClient, ProjectConnection
        from project_channel import receive_request, ProjectChannelClosed
        from project_worker_host import ProjectWorker
        from launch_peer import LaunchPeer, open_launch_listener
        from isolation_scope import populated
        from managed_launch import _reply_project
        HAVE_QT = True
    except ImportError:
        pass


@unittest.skipUnless(HAVE_QT and hasattr(os, 'getuid') and os.getuid() != 0,
                     'ordinary Linux user and real Qt required')
class ProjectEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if fixture:
            replacement = patch('project_worker_host.LIBRARY', Path(fixture))
            replacement.start()
            cls.addClassCleanup(replacement.stop)
        elif not REQUIRE_INSTALLED:
            raise unittest.SkipTest('actual root-owned worker fixture required')
        if REQUIRE_INSTALLED:
            for name in ('editor', 'editor_files', 'project_client'):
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
                                if request.operation == 'save':
                                    self.request_arrived.set()
                                    if not self.allow_save.wait(8):
                                        raise TimeoutError('The test did not release its held save.')
                                reply = worker.request(request)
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
