#!/usr/bin/env python3
"""Invariant Terminal: original Qt tabs, keyboard and PTY integration; pyte VT parsing."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

from wcwidth import wcswidth
from PySide6.QtCore import QEvent, QSocketNotifier, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QTabWidget, QWidget

from terminal_pty import PtySession
from terminal_stream import TerminalScreen, TerminalStream
from ivproject import ProjectError, find_project, load_project
from editor import Editor
from editor_files import DocumentError
from frontend_guard import harden_frontend

INPUT_BYTES = 1024 * 1024
REPLY_BYTES = 64 * 1024

PALETTE = {'black': '#161a24', 'red': '#ed6a76', 'green': '#8acb88', 'brown': '#e0ba72',
           'blue': '#80aaff', 'magenta': '#c099ec', 'cyan': '#76cbd2', 'white': '#dce3ef',
           'brightblack': '#7d8799', 'brightred': '#ff8794', 'brightgreen': '#a8eda5',
           'brightbrown': '#ffe09a', 'brightblue': '#a4c5ff', 'brightmagenta': '#debaff',
           'brightcyan': '#a1eff5', 'brightwhite': '#ffffff'}


class TerminalView(QWidget):
    def __init__(self, command: list[str], cwd: Path | None = None):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setFixedPitch(True)
        font.setPointSize(11)
        self.setFont(font)
        self.measure_font()
        self.screen = TerminalScreen(100, 30, history=2000)
        self.session = PtySession(command, cwd)
        # Device-status reports must be sent back to programs running in the PTY.
        self.screen.write_process_input = lambda text: self.send(text.encode(), reply=True)
        self.stream = TerminalStream(self.screen)
        self.pending = bytearray()
        self.eof = False
        self.exit_drain_deadline = None
        self.selection_start = self.selection_end = None
        self.reader = QSocketNotifier(self.session.fd, QSocketNotifier.Type.Read, self)
        self.reader.activated.connect(self.receive)
        self.writer = QSocketNotifier(self.session.fd, QSocketNotifier.Type.Write, self)
        self.writer.setEnabled(False)
        self.writer.activated.connect(self.flush)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_exit)
        self.timer.start(100)

    def measure_font(self):
        # Measure against this widget's paint device, including its DPI.
        metrics = QFontMetricsF(self.font(), self)
        self.cell_width = metrics.horizontalAdvance('M')
        self.cell_height = metrics.height()
        self.ascent = metrics.ascent()

    def resize_terminal(self):
        columns = max(2, int((self.width() - 16) / self.cell_width))
        rows = max(2, int((self.height() - 8) / self.cell_height))
        self.screen.resize(lines=rows, columns=columns)
        self.session.resize(columns, rows)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.FontChange and hasattr(self, 'session'):
            self.measure_font()
            self.selection_start = self.selection_end = None
            self.resize_terminal()
            self.update()
        super().changeEvent(event)

    def resizeEvent(self, event):
        self.resize_terminal()
        super().resizeEvent(event)

    def send(self, data: bytes, *, reply=False):
        if self.session.closed:
            return False
        # An app can request device-status replies without reading its input.
        # Keep room for user input and never grow an unlimited host-side queue.
        limit = REPLY_BYTES if reply else INPUT_BYTES
        if len(self.pending) + len(data) > limit:
            return False
        self.selection_start = self.selection_end = None
        self.pending.extend(data)
        self.flush()
        return True

    def flush(self, *_):
        if self.session.closed:
            return
        try:
            while self.pending:
                count = self.session.write(self.pending)
                if not count:
                    break
                del self.pending[:count]
            self.writer.setEnabled(bool(self.pending))
        except OSError:
            self.shutdown()

    def receive(self, *_):
        # Limit work per event so a noisy process cannot freeze the UI.
        deadline = time.monotonic() + .012
        for _ in range(4):
            try:
                data = self.session.read(4096)
            except OSError:
                data = b''
            if data is None:
                break
            if data == b'':
                self.reader.setEnabled(False)
                self.eof = True
                break
            self.stream.feed(data)
            if time.monotonic() >= deadline:
                break
        self.update()

    def check_exit(self):
        status = self.session.poll()
        if status is not None and not self.session.closed:
            if self.exit_drain_deadline is None:
                self.exit_drain_deadline = time.monotonic() + .5
            self.receive()
            # Drain final output across bounded GUI batches. A background
            # descendant holding the slave open must not keep a dead tab alive.
            if not self.eof and time.monotonic() < self.exit_drain_deadline:
                return
            self.stream.finish()
            self.stream.feed(f'\r\n[process exited: {status}]\r\n'.encode())
            self.shutdown()
            self.update()

    @staticmethod
    def color(value, background=False):
        if value == 'default':
            return QColor('#10141e' if background else '#dce3ef')
        return QColor(PALETTE.get(value, '#' + value if len(value) == 6 else '#dce3ef'))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#10141e'))
        painter.setFont(self.font())
        selected = sorted([self.selection_start, self.selection_end]) if self.selection_start is not None and self.selection_end is not None else None
        for y in range(self.screen.lines):
            row = self.screen.buffer[y]
            for x in range(self.screen.columns):
                cell = row[x]
                if not cell.data:
                    continue  # Continuation cell of a wide glyph drawn at x-1.
                foreground, background = self.color(cell.fg), self.color(cell.bg, True)
                if cell.reverse:
                    foreground, background = background, foreground
                if selected and selected[0] <= (y, x) <= selected[1]:
                    background = QColor('#345578')
                left, top = 8 + x*self.cell_width, 4 + y*self.cell_height
                width = self.cell_width * max(1, wcswidth(cell.data))
                painter.fillRect(int(left), int(top), int(width + 1), int(self.cell_height + 1), background)
                painter.setPen(foreground)
                font = self.font()
                font.setBold(cell.bold)
                font.setItalic(cell.italics)
                font.setUnderline(cell.underscore)
                painter.setFont(font)
                painter.drawText(int(left), int(top + self.ascent), cell.data)
        if self.hasFocus() and not self.session.closed and not self.screen.cursor.hidden:
            cursor = self.screen.cursor
            painter.setPen(QColor('#8fc9ff'))
            painter.drawRect(int(8 + min(cursor.x, self.screen.columns-1)*self.cell_width),
                             int(4 + cursor.y*self.cell_height), int(self.cell_width), int(self.cell_height))

    def keyPressEvent(self, event):
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and shift and event.key() == Qt.Key.Key_C:
            self.copy_selection()
            return
        if ctrl and shift and event.key() == Qt.Key.Key_V:
            self.paste()
            return
        if shift and event.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            (self.screen.prev_page if event.key() == Qt.Key.Key_PageUp else self.screen.next_page)()
            self.update()
            return
        keys = {Qt.Key.Key_Return: b'\r', Qt.Key.Key_Enter: b'\r', Qt.Key.Key_Backspace: b'\x7f',
                Qt.Key.Key_Tab: b'\t', Qt.Key.Key_Backtab: b'\x1b[Z', Qt.Key.Key_Escape: b'\x1b',
                Qt.Key.Key_Up: b'\x1b[A', Qt.Key.Key_Down: b'\x1b[B', Qt.Key.Key_Right: b'\x1b[C',
                Qt.Key.Key_Left: b'\x1b[D', Qt.Key.Key_Home: b'\x1b[H', Qt.Key.Key_End: b'\x1b[F',
                Qt.Key.Key_Delete: b'\x1b[3~', Qt.Key.Key_Insert: b'\x1b[2~',
                Qt.Key.Key_PageUp: b'\x1b[5~', Qt.Key.Key_PageDown: b'\x1b[6~'}
        data = keys.get(event.key())
        if ctrl and Qt.Key.Key_A <= event.key() <= Qt.Key.Key_Z:
            data = bytes([event.key() - Qt.Key.Key_A + 1])
        if data is None:
            data = event.text().encode('utf-8')
        if data:
            if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                data = b'\x1b' + data
            self.send(data)

    def point(self, event):
        return (max(0, min(self.screen.lines-1, int((event.position().y()-4)/self.cell_height))),
                max(0, min(self.screen.columns-1, int((event.position().x()-8)/self.cell_width))))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.selection_start = self.selection_end = self.point(event)
            self.update()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.selection_end = self.point(event)
            self.update()

    def copy_selection(self):
        if self.selection_start is None or self.selection_end is None:
            return
        start, end = sorted([self.selection_start, self.selection_end])
        lines = []
        for y in range(start[0], end[0]+1):
            left, right = start[1] if y == start[0] else 0, end[1]+1 if y == end[0] else self.screen.columns
            lines.append(''.join(self.screen.buffer[y][x].data for x in range(left, right)).rstrip())
        QApplication.clipboard().setText('\n'.join(lines))

    def paste(self):
        text = QApplication.clipboard().text()
        if '\n' in text or '\r' in text or any(ord(c) < 32 and c != '\t' for c in text):
            answer = QMessageBox.question(self, 'Paste into terminal', 'This text contains line breaks or control characters and may execute commands. Paste it?')
            if answer != QMessageBox.StandardButton.Yes:
                return
        if not self.send(text.encode('utf-8')):
            QMessageBox.warning(self, 'Paste into terminal',
                                'The terminal input buffer is full or this paste is too large. Try a smaller selection.')

    def shutdown(self):
        self.reader.setEnabled(False)
        self.writer.setEnabled(False)
        self.timer.stop()
        self.session.close()


class Terminal(QMainWindow):
    def __init__(self, cwd=None, command=None, *, project_client=None, system_session=False):
        super().__init__()
        self.application_title = 'System Terminal' if system_session else 'Invariant Terminal'
        self.setWindowTitle(self.application_title)
        self.setWindowIcon(QIcon.fromTheme('utilities-terminal'))
        self.resize(1050, 680)
        self.cwd = cwd
        self.project_client = project_client
        self._close_after_save = False
        self.development_close = False
        self.final_review = False
        self.project = None
        self.editors = []
        self.command = command or ['/bin/bash', '-i']
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        self.terminal_menu = self.menuBar().addMenu('Terminal')
        for title, shortcut, callback in (
            ('New tab', 'Ctrl+Shift+T', lambda: self.new_tab()), ('Close tab', 'Ctrl+Shift+W', lambda: self.close_tab(self.tabs.currentIndex())),
            ('Copy', 'Ctrl+Shift+C', lambda: self.tabs.currentWidget().copy_selection()),
            ('Paste', 'Ctrl+Shift+V', lambda: self.tabs.currentWidget().paste())):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(callback)
            self.terminal_menu.addAction(action)
        self.project_menu = self.menuBar().addMenu('Project')
        source_action = self.project_menu.addAction('Open source…')
        source_action.setShortcut(QKeySequence('Ctrl+O'))
        source_action.triggered.connect(self.choose_source)
        open_action = self.project_menu.addAction('Open project…')
        open_action.setShortcut(QKeySequence('Ctrl+Shift+O'))
        open_action.triggered.connect(self.choose_project)
        self.review_action = self.project_menu.addAction('Review changes…')
        self.review_action.setEnabled(self.project_client is not None)
        self.review_action.triggered.connect(self.review_changes)
        self.project_actions = {}
        for title, key, shortcut in (('Edit source', 'edit', 'Ctrl+Shift+E'), ('Check', 'check', ''),
                                     ('Build', 'build', 'Ctrl+Shift+B'), ('Run isolated', 'isolated', 'Ctrl+Shift+I'),
                                     ('Run', 'run', 'Ctrl+Shift+R')):
            action = self.project_menu.addAction(title)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.setEnabled(False)
            action.triggered.connect(lambda checked=False, key=key: self.project_action(key))
            self.project_actions[key] = action
        self.statusBar().showMessage('Invariant Terminal alpha · Bash · Ctrl+Shift+T new tab · Shift+PageUp scrollback')
        if system_session:
            self.statusBar().showMessage('System session · Commands have access to your normal account and files.')
        if self.project_client is not None:
            self.setWindowTitle(self.project_client.name+' — '+self.application_title)
            self.statusBar().showMessage('Editor saves are kept. Use Project > Review changes to keep terminal work.'
                if self.project_client.connection.editable else 'Read-only project. Session changes are temporary.')
        if cwd is not None:
            try:
                self.set_project(find_project(Path(cwd)))
            except (ProjectError, OSError, UnicodeError):
                pass  # Any ordinary non-project folder remains a valid terminal cwd.
        self.new_tab()

    def set_project(self, project):
        self.project = project
        self.cwd = project.root
        for action in self.project_actions.values():
            action.setEnabled(True)
        self.setWindowTitle(f'{project.name} — {self.application_title}')
        self.statusBar().showMessage(f'{project.name} · {project.language} · Ctrl+Shift+B build · Ctrl+Shift+R run')
        if self.project_client is not None:
            self.statusBar().showMessage(project.name+' · '+('Editor saves are kept; review terminal changes before closing.'
                if self.project_client.connection.editable else 'Read-only project; session changes are temporary.'))

    def choose_project(self):
        directory = QFileDialog.getExistingDirectory(self, 'Open Invariant project', str(self.cwd or Path.home()))
        if not directory:
            return
        try:
            if self.project_client is not None and not Path(directory).resolve().is_relative_to(self.project_client.root):
                raise ProjectError('Choose a folder inside this project workspace.')
            self.set_project(load_project(Path(directory)))
            self.new_tab()
        except (ProjectError, OSError, UnicodeError) as error:
            QMessageBox.warning(self, 'Open project', str(error))

    def review_changes(self):
        if self.project_client is None:
            return
        from project_review import ProjectReview
        try:
            dialog = ProjectReview(self.project_client,self)
            dialog.exec()
            dialog.deleteLater()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self,'Review changes',str(error))

    def choose_source(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open source', str(self.cwd or Path.home()))
        if path:
            try:
                self.open_editor(Path(path))
            except (OSError, DocumentError, ValueError) as error:
                QMessageBox.warning(self, 'Open source', str(error))

    def open_editor(self, path):
        path = path.resolve() if path is not None else None
        if self.project_client is not None and path is not None:
            self.project_client.connection.relative(path)
        editor = next((item for item in self.editors if path is not None and item.path == path), None)
        if editor is None:
            editor = Editor(path, self, project_client=self.project_client)
            self.editors.append(editor)
            editor.closed.connect(lambda item=editor: self.close_editor(item))
            editor.save_finished.connect(self.resume_close)
        editor.show()
        editor.raise_()
        editor.activateWindow()
        return editor

    def project_action(self, command):
        if self.project is None:
            return
        try:
            project = load_project(self.project.root)
            self.set_project(project)
            if command == 'edit':
                self.open_editor(project.source)
            elif command in ('check', 'build', 'run', 'isolated'):
                # A fresh PTY preserves diagnostics without injecting a command
                # into whatever the user is already doing in another shell.
                arguments = ['run', str(project.root), '--isolated'] if command == 'isolated' else [command, str(project.root)]
                self.new_tab([sys.executable, str(Path(__file__).with_name('ivcompiler.py')), *arguments],
                             'Isolated run' if command == 'isolated' else command.title())
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, 'Project', str(error))

    def new_tab(self, command=None, title='Terminal'):
        if self.final_review:
            return
        view = TerminalView(command or self.command, self.cwd)
        index = self.tabs.addTab(view, title)
        self.tabs.setCurrentIndex(index)
        view.setFocus()

    def close_editor(self, editor):
        if editor in self.editors:
            self.editors.remove(editor)
        editor.deleteLater()

    def close_tab(self, index):
        if index < 0:
            return
        if self.tabs.count() == 1:
            self.close()
            return
        view = self.tabs.widget(index)
        view.shutdown()
        self.tabs.removeTab(index)
        view.deleteLater()

    def closeEvent(self, event):
        if self.project_client is not None and self.project_client.review_owner is not None:
            self.project_client.review_owner.raise_()
            self.project_client.review_owner.activateWindow()
            event.ignore()
            return
        for editor in list(self.editors):
            if not editor.close():
                self._close_after_save = editor.saving
                event.ignore()
                return
        if (self.project_client is not None and self.project_client.connection.editable
                and not self.development_close):
            # A live command (including a detached child) may still write after
            # a scan. Require an explicit close/discard decision in that case;
            # do not infer a clean final workspace from a racing observation.
            try:
                descendants = any(name.isdecimal() and int(name) != os.getpid() for name in os.listdir('/proc'))
                from workspace_changes import WorkspaceReview, changes
                if descendants:
                    needs_decision = True
                    reason = 'Review and close stops running commands so you can keep their final file changes.'
                else:
                    with WorkspaceReview(self.project_client.root) as review:
                        needs_decision = bool(changes(self.project_client.baseline,review.scan()))
                    reason = 'This session has changes that have not been kept in your project.'
            except (OSError, ValueError):
                needs_decision = True
                reason = 'The remaining workspace changes could not be checked. Keep this session open to review them.'
            if needs_decision:
                choice = QMessageBox(QMessageBox.Icon.Question,'Close project',reason,parent=self)
                review_button = choice.addButton('Review and close',QMessageBox.ButtonRole.ActionRole)
                discard_button = choice.addButton('Close without keeping more',QMessageBox.ButtonRole.DestructiveRole)
                choice.addButton(QMessageBox.StandardButton.Cancel)
                choice.setDefaultButton(QMessageBox.StandardButton.Cancel)
                choice.exec()
                reviewed_close = False
                if choice.clickedButton() == review_button:
                    from project_review import ProjectReview
                    self.final_review = True
                    try:
                        dialog = ProjectReview(self.project_client,self,final=True,on_quiesced=self.commands_stopped)
                        reviewed_close = dialog.exec() == dialog.DialogCode.Accepted
                        dialog.deleteLater()
                    except (OSError,ValueError) as error:
                        QMessageBox.warning(self,'Close project',str(error))
                    finally:
                        self.final_review = False
                if choice.clickedButton() != discard_button and not reviewed_close:
                    event.ignore()
                    return
        if self.project_client is not None and not self.project_client.close():
            QMessageBox.warning(self, 'Close project', 'The saving connection is still stopping. Keep this window open and try again.')
            event.ignore()
            return
        for index in range(self.tabs.count()):
            self.tabs.widget(index).shutdown()
        event.accept()

    def commands_stopped(self):
        # Preserve each owned Popen exit status before reaping PID-1 adoptees.
        sessions = [self.tabs.widget(index).session for index in range(self.tabs.count())]
        for session in sessions:
            session.poll()
        if os.getpid() == 1:
            protected = {session.pid for session in sessions}
            for task in Path('/proc/self/task').iterdir():
                for child in (task/'children').read_text().split():
                    if int(child) not in protected:
                        try:
                            os.waitpid(int(child),os.WNOHANG)
                        except ChildProcessError:
                            pass
        self.statusBar().showMessage('Commands stopped. New commands can be started after returning to the project.')

    def resume_close(self, clean):
        close, self._close_after_save = self._close_after_save and clean, False
        if close:
            QTimer.singleShot(0, self.close)


def main():
    harden_frontend()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--project-endpoint', type=Path)
    parser.add_argument('--project-token')
    parser.add_argument('--project-name')
    parser.add_argument('--project-editable', choices=('0', '1'))
    parser.add_argument('--project-test', action='store_true')
    parser.add_argument('--open-editor', action='store_true')
    parser.add_argument('--system-session', action='store_true',
                        help='Label the explicit host maintenance terminal')
    parser.add_argument('--draft-test',choices=('kill','oom'))
    parser.add_argument('--smoke-test', action='store_true')
    parser.add_argument('--screenshot', type=Path)
    parser.add_argument('--hold-seconds', type=float, default=0,
                        help='With --smoke-test, keep painting briefly for a development capture')
    parser.add_argument('--programming-test', action='store_true',
                        help='With --smoke-test, exercise both languages, C and Git in private projects')
    parser.add_argument('--isolation-test', action='store_true',
                        help='With the programming check, attempt host journal/font/channel access')
    args = parser.parse_args()
    if not 0 <= args.hold_seconds <= 10 or (args.hold_seconds and not args.smoke_test):
        parser.error('--hold-seconds requires --smoke-test and a value from 0 to 10')
    if args.programming_test and not args.smoke_test:
        parser.error('--programming-test requires --smoke-test')
    if args.isolation_test and not args.programming_test:
        parser.error('--isolation-test requires --smoke-test --programming-test')
    connection = None
    project_values = (args.project_endpoint, args.project_token, args.project_name, args.project_editable)
    if any(value is not None for value in project_values):
        if any(value is None for value in project_values) or args.directory is None:
            parser.error('project sessions require the complete trusted launch context')
        from project_client import ProjectConnection
        connection = ProjectConnection(args.project_endpoint, args.project_token, args.directory,
                                       args.project_name, args.project_editable == '1')
    if args.project_test and (connection is None or not args.smoke_test or not connection.editable):
        parser.error('--project-test requires an editable development project session')
    if args.draft_test and (connection is None or not args.smoke_test or not connection.editable or args.project_test):
        parser.error('--draft-test requires a separate editable development project session')
    app = QApplication([sys.argv[0]])
    from programming_style import apply_programming_style
    apply_programming_style(app)
    app.setApplicationName('System Terminal' if args.system_session else 'Invariant Terminal')
    app.setDesktopFileName('invariant-system-terminal' if args.system_session else 'invariant-terminal')
    client = None
    if connection is not None:
        from project_client import ProjectClient
        client = ProjectClient(connection)
    command = ['/bin/sh', '-c', "printf '\033[32mInvariant Terminal\033[0m\\nPTY + UTF-8: café\\n'; sleep 0.2"] if args.smoke_test else None
    if args.programming_test:
        command = [sys.executable, str(Path(__file__).with_name('programming_check.py'))]
        if args.isolation_test:
            command.append('--isolation-test')
        if connection is not None:
            import os
            command += ['--project-session', '--frontend-pid', str(os.getpid()),
                        '--frontend-channel-inode', str(os.fstat(connection.socket.fileno()).st_ino)]
    window = Terminal(args.directory, command, project_client=client, system_session=args.system_session)
    window.development_close = args.smoke_test
    window.show()
    if args.open_editor:
        editor=window.open_editor(window.project.source if window.project is not None else None)
        if args.smoke_test:
            deadline=time.monotonic()+8
            while editor._opening and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.005)
            assert not editor._opening and editor.isVisible(), 'The initial Editor did not open'
            print('Invariant Editor startup opened.',flush=True)
    if args.smoke_test:
        deadline = time.monotonic() + (20 if args.programming_test else 5)
        view = window.tabs.currentWidget()
        while time.monotonic() < deadline and not view.session.closed:
            app.processEvents()
            time.sleep(0.01)
        assert view.session.closed and view.session.status == 0, (
            f'PTY check failed (closed={view.session.closed}, status={view.session.status}):\n'
            + '\n'.join(view.screen.display))
        assert 'Invariant Terminal' in '\n'.join(view.screen.display), 'PTY output missing'
        assert 'café' in '\n'.join(view.screen.display), 'UTF-8 output missing'
        if args.programming_test:
            assert 'Managed programming checks passed.' in '\n'.join(view.screen.display), 'Programming workflow failed'
            assert 'Native compiler layout checks passed.' in '\n'.join(view.screen.display), 'Native compiler layout probe missing'
            assert 'Native function call checks passed for both languages.' in '\n'.join(view.screen.display), 'Native function call probe missing'
            print('Managed native function call checks passed for both languages.', flush=True)
            print('Managed native compiler layout checks passed.', flush=True)
            if args.isolation_test:
                assert 'Host integration isolation checks passed.' in '\n'.join(view.screen.display), 'Host integration probe missing'
                print('Managed host integration isolation checks passed.', flush=True)
            if connection is not None:
                assert 'Project child authority checks passed.' in '\n'.join(view.screen.display), 'Project child authority probe missing'
                print('Project child authority checks passed.', flush=True)
            from programming_check import check_editor, check_project_editor, check_project_review, check_project_checkpoint
            editor_frame = args.screenshot.with_name('invariant-editor-proof.png') if args.screenshot else None
            if args.draft_test:
                from programming_check import check_project_draft_crash
                check_project_draft_crash(window,args.draft_test,args.screenshot)
            if args.project_test:
                check_project_editor(window, editor_frame)
                review_frame = args.screenshot.with_name('invariant-review-proof.png') if args.screenshot else None
                first_review = (client.root/'session-work/to-move').exists()
                check_project_review(window, review_frame)
                if first_review:
                    check_project_checkpoint(window, review_frame)
            elif connection is None:
                check_editor(window, editor_frame)
        if app.platformName() == 'wayland':
            from programming_check import wait_for_window_exposed
            wait_for_window_exposed(window)
        if args.screenshot:
            window.grab().save(str(args.screenshot))
        deadline = time.monotonic() + args.hold_seconds
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        print('Invariant Terminal Qt platform: '+app.platformName(), flush=True)
        window.close()
        # Measure the actual frontend and its waited children. Flatpak wrapper
        # rusage alone does not include the complete managed application tree.
        import resource
        own=resource.getrusage(resource.RUSAGE_SELF)
        children=resource.getrusage(resource.RUSAGE_CHILDREN)
        usage={'format':1,'self_cpu_ms':1000*(own.ru_utime+own.ru_stime),
            'waited_child_cpu_ms':1000*(children.ru_utime+children.ru_stime),
            'self_max_rss_kib':own.ru_maxrss,'waited_child_max_rss_kib':children.ru_maxrss}
        print('INVARIANT_TERMINAL_RESOURCES '+json.dumps(usage),flush=True)
        print('Invariant Terminal Qt/PTY smoke test passed.')
        return 0
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
