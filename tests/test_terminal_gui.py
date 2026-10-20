"""Real Qt menus, fonts and PTYs for the programming workflow."""
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
HAVE_QT = False
if platform.system() == 'Linux':
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtGui import QFont, QFontInfo, QFontMetricsF
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox
        from terminal import INPUT_BYTES, REPLY_BYTES, Terminal, TerminalView
        from ivproject import create_project
        HAVE_QT = True
    except ImportError:
        pass

NATIVE = platform.machine().lower() in ('x86_64', 'amd64')


@unittest.skipUnless(HAVE_QT, 'Linux, PySide6 and pyte required')
class TerminalGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['invariant-terminal-tests'])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.project = create_project(Path(self.temporary.name) / 'hello project $ example', name='hello')
        self.window = Terminal(self.project.root, ['/bin/sh', '-c', 'sleep 30'])
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        views = [self.window.tabs.widget(i) for i in range(self.window.tabs.count())]
        self.window.close()
        self.app.processEvents()
        for view in views:
            self.assertTrue(view.session.closed)
            self.assertIsNotNone(view.session.status)
        self.temporary.cleanup()

    def finish(self, view):
        deadline = time.monotonic() + 8
        while not view.session.closed and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(view.session.closed, 'project command did not finish')
        return '\n'.join(view.screen.display)

    def test_exposure_check_waits_for_actual_queued_window_show(self):
        from programming_check import wait_for_window_exposed
        self.window.hide()
        self.app.processEvents()
        self.assertFalse(self.window.isVisible())
        QTimer.singleShot(30, self.window.show)
        wait_for_window_exposed(self.window)
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.windowHandle().isExposed())

    def test_exposure_check_refuses_window_that_remains_hidden(self):
        from programming_check import wait_for_window_exposed
        self.window.hide()
        self.app.processEvents()
        with self.assertRaisesRegex(RuntimeError, 'still hidden'):
            wait_for_window_exposed(self.window, 'still hidden', timeout=.05)
        self.assertFalse(self.window.isVisible())

    def test_project_menu_checks_builds_and_keeps_error_output(self):
        self.assertIn('hello', self.window.windowTitle())
        self.assertTrue(all(action.isEnabled() for action in self.window.project_actions.values()))
        self.window.project_actions['check'].trigger()
        view = self.window.tabs.currentWidget()
        self.assertIn('valid high program', self.finish(view))
        self.assertEqual(view.session.status, 0)
        self.window.project_actions['build'].trigger()
        view = self.window.tabs.currentWidget()
        self.assertIn('build/hello', self.finish(view))
        self.assertEqual(view.session.status, 0)
        binary = self.project.output_path().read_bytes()
        self.project.source.write_text('print(missing);')
        self.window.project_actions['build'].trigger()
        failed = self.window.tabs.currentWidget()
        self.assertIn('unknown variable', self.finish(failed))
        self.assertEqual(failed.session.status, 1)
        self.assertEqual(self.project.output_path().read_bytes(), binary)
        # The original shell and earlier output tabs remain independent.
        self.assertFalse(self.window.tabs.widget(0).session.closed)
        self.assertEqual(self.window.tabs.count(), 4)

    def test_flooding_tab_yields_to_gui_timers_and_another_tab(self):
        from PySide6.QtCore import QTimer
        view = TerminalView([sys.executable, '-c',
                             'import os\nwhile True: os.write(1, b"x" * 4096)'])
        self.window.tabs.addTab(view, 'Noisy process')
        ticks = []
        timer = QTimer(self.window)
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start(10)
        try:
            deadline = time.monotonic() + 5
            while len(ticks) < 3 and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(.005)
            self.assertGreaterEqual(len(ticks), 3, 'output starved GUI timers')
            self.assertFalse(view.session.closed)
            self.window.set_project(self.project)
            self.assertIn('hello', self.window.windowTitle())
        finally:
            timer.stop()
            view.shutdown()

    def test_unread_device_replies_and_input_cannot_grow_the_host_queue(self):
        view = self.window.tabs.widget(0)
        with patch.object(view.session, 'write', return_value=0):
            view.stream.feed(b'\x1b[6n' * 20000)
            self.assertLessEqual(len(view.pending), REPLY_BYTES)
            self.assertGreater(len(view.pending), REPLY_BYTES - 32)
            original = bytes(view.pending)
            self.assertFalse(view.send(b'x' * (INPUT_BYTES + 1)))
            self.assertEqual(bytes(view.pending), original)
            self.assertTrue(view.send(b'user input'))

    def test_final_output_is_drained_and_partial_controls_cannot_hide_exit(self):
        for tail in (b'TAIL_MARKER', b'\x1b]2;unfinished'):
            with self.subTest(tail=tail):
                code = 'import os; os.write(1, b"x" * 65536 + ' + repr(tail) + ')'
                view = TerminalView([sys.executable, '-c', code])
                self.window.tabs.addTab(view, 'Final output')
                output = self.finish(view)
                self.assertIn('[process exited: 0]', output)
                if tail == b'TAIL_MARKER':
                    self.assertIn('TAIL_MARKER', output)

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 required')
    def test_run_menu_executes_both_languages_in_real_terminal_tabs(self):
        for language in ('high', 'low'):
            project = create_project(Path(self.temporary.name) / language, language)
            self.window.set_project(project)
            self.window.project_actions['run'].trigger()
            view = self.window.tabs.currentWidget()
            text = self.finish(view)
            greeting = 'Hello from Invariant Low' if language == 'low' else 'Hello from Invariant'
            self.assertIn(greeting, text)
            self.assertIn('42', text)
            self.assertEqual(view.session.status, 0)
            self.assertIn(b'42\n', subprocess.check_output([str(project.output_path())], timeout=3))

    def test_real_programming_entry_reports_its_own_and_waited_child_resources(self):
        import json,re
        result=subprocess.run([sys.executable,str(ROOT/'app/terminal.py'),'--smoke-test','--programming-test'],
            capture_output=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        self.assertIn(b'Invariant Terminal Qt/PTY smoke test passed.',result.stdout)
        self.assertIn(b'Managed native function call checks passed for both languages.',result.stdout)
        matches=re.findall(rb'(?m)^INVARIANT_TERMINAL_RESOURCES (\{[^\r\n]*\})$',result.stdout)
        self.assertEqual(len(matches),1,result.stdout)
        report=json.loads(matches[0])
        self.assertEqual(report['format'],1)
        for field in ('self_cpu_ms','waited_child_cpu_ms','self_max_rss_kib','waited_child_max_rss_kib'):
            self.assertGreater(report[field],0)

    def test_explicit_editor_startup_opens_existing_source_and_preserves_it(self):
        before = self.project.source.read_bytes()
        result = subprocess.run([sys.executable, str(ROOT/'app/terminal.py'),
            '--directory', str(self.project.root), '--open-editor', '--smoke-test'],
            capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertIn(b'Invariant Editor startup opened.', result.stdout)
        self.assertEqual(self.project.source.read_bytes(), before)

    def test_maintenance_role_stays_visible_after_switching_projects(self):
        window = Terminal(self.project.root, ['/bin/sh', '-c', 'sleep 30'], system_session=True)
        try:
            self.assertIn('System Terminal', window.windowTitle())
            window.set_project(create_project(Path(self.temporary.name)/'second', name='second'))
            self.assertIn('System Terminal', window.windowTitle())
        finally:
            window.close()

    def test_editor_opens_edits_saves_and_reuses_the_project_source_window(self):
        self.window.project_actions['edit'].trigger()
        self.app.processEvents()
        self.assertEqual(len(self.window.editors), 1)
        editor = self.window.editors[0]
        self.assertEqual(editor.path, self.project.source.resolve())
        self.window.project_actions['edit'].trigger()
        self.assertEqual(self.window.editors, [editor])
        editor.text.setPlainText('print("edited from Terminal");\n')
        self.assertTrue(editor.save())
        self.assertEqual(self.project.source.read_text(), 'print("edited from Terminal");\n')
        self.window.project_actions['run'].trigger()
        output = self.finish(self.window.tabs.currentWidget())
        self.assertIn('edited from Terminal', output)
        self.assertEqual(self.window.tabs.currentWidget().session.status, 0)
        editor.close()
        self.assertEqual(self.window.editors, [])
        self.window.project_actions['edit'].trigger()
        self.assertEqual(len(self.window.editors), 1)
        self.assertIsNot(self.window.editors[0], editor)
        self.assertTrue(self.window.editors[0].isVisible())

    def test_terminal_close_respects_unsaved_editor_cancel(self):
        self.window.project_actions['edit'].trigger()
        editor = self.window.editors[0]
        editor.text.insertPlainText('// unsaved change\n')
        with patch('editor.QMessageBox.question', return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.window.close())
            self.window.close_tab(0)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.tabs.count(), 1)
        self.assertFalse(self.window.tabs.currentWidget().session.closed)
        editor.text.document().setModified(False)

    def test_invalid_editor_document_reports_a_message_and_keeps_the_shell(self):
        self.project.source.write_bytes(b'not text\x00binary')
        tabs = self.window.tabs.count()
        with patch('terminal.QMessageBox.warning') as warning:
            self.window.project_actions['edit'].trigger()
        warning.assert_called_once()
        self.assertIn('binary data', warning.call_args.args[2])
        self.assertEqual(self.window.editors, [])
        self.assertEqual(self.window.tabs.count(), tabs)
        self.assertFalse(self.window.tabs.currentWidget().session.closed)
        self.assertEqual(self.project.source.read_bytes(), b'not text\x00binary')

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 required')
    def test_isolated_run_uses_the_boundary_or_reports_a_hard_failure(self):
        from sandbox import SandboxError, run_isolated
        refusal = None
        try:
            probe = run_isolated(Path('/usr/bin/true'), timeout=3, capture_output=True)
        except (SandboxError, OSError) as error:
            probe, refusal = None, str(error)
        if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS') == '1':
            self.assertIsNone(refusal, refusal)
            self.assertEqual(probe.returncode, 0, probe.stderr.decode(errors='replace'))
        self.window.project_actions['isolated'].trigger()
        view = self.window.tabs.currentWidget()
        text = self.finish(view)
        if refusal is not None:
            self.assertEqual(view.session.status, 1, text)
            # Terminal wrapping must not hide the actual setup refusal.
            self.assertIn(''.join(refusal.split()), ''.join(text.split()))
            self.assertNotIn('Hello from Invariant', text)
        elif probe.returncode == 0:
            self.assertEqual(view.session.status, 0, text)
            self.assertIn('Hello from Invariant', text)
            self.assertIn('42', text)
        else:
            self.assertEqual(view.session.status, probe.returncode, text)
            self.assertNotIn('Hello from Invariant', text)

    def test_invalid_project_selection_preserves_the_current_project(self):
        tabs = self.window.tabs.count()
        with patch('terminal.QFileDialog.getExistingDirectory', return_value=self.temporary.name):
            with patch('terminal.QMessageBox.warning') as warning:
                self.window.choose_project()
        warning.assert_called_once()
        self.assertEqual(self.window.project, self.project)
        self.assertEqual(self.window.tabs.count(), tabs)

    def test_font_changes_reflow_the_screen_and_the_real_pty(self):
        view = self.window.tabs.currentWidget()
        self.assertTrue(QFontInfo(view.font()).fixedPitch(), QFontInfo(view.font()).family())
        metrics = QFontMetricsF(view.font(), view)
        self.assertAlmostEqual(metrics.horizontalAdvance('i'), metrics.horizontalAdvance('M'))
        width, columns = view.cell_width, view.screen.columns
        font = QFont(view.font())
        font.setPointSize(font.pointSize() + 5)
        view.setFont(font)
        self.app.processEvents()
        self.assertGreater(view.cell_width, width)
        self.assertLess(view.screen.columns, columns)
        self.assertAlmostEqual(view.cell_width, QFontMetricsF(view.font(), view).horizontalAdvance('M'))
        self.window.new_tab(['/bin/sh', '-c', 'read ready; stty size'], 'Size check')
        sized = self.window.tabs.currentWidget()
        sized.setFont(font)
        self.app.processEvents()
        sized.send(b'go\n')
        self.assertIn(f'{sized.screen.lines} {sized.screen.columns}', self.finish(sized))
