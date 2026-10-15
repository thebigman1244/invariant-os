#!/usr/bin/env python3
"""Invariant Terminal: original Qt tabs, keyboard and PTY integration; pyte VT parsing."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

import pyte
from wcwidth import wcswidth
from PySide6.QtCore import QSocketNotifier, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QFontMetricsF, QKeySequence, QPainter
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget, QWidget

from terminal_pty import PtySession

PALETTE = {'black': '#161a24', 'red': '#ed6a76', 'green': '#8acb88', 'brown': '#e0ba72',
           'blue': '#80aaff', 'magenta': '#c099ec', 'cyan': '#76cbd2', 'white': '#dce3ef',
           'brightblack': '#7d8799', 'brightred': '#ff8794', 'brightgreen': '#a8eda5',
           'brightbrown': '#ffe09a', 'brightblue': '#a4c5ff', 'brightmagenta': '#debaff',
           'brightcyan': '#a1eff5', 'brightwhite': '#ffffff'}


class TerminalView(QWidget):
    def __init__(self, command: list[str], cwd: Path | None = None):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFont(QFont('DejaVu Sans Mono', 11))
        metrics = QFontMetricsF(self.font())
        self.cell_width = metrics.horizontalAdvance('M')
        self.cell_height = metrics.height()
        self.ascent = metrics.ascent()
        self.screen = pyte.HistoryScreen(100, 30, history=2000)
        self.session = PtySession(command, cwd)
        # Device-status reports must be sent back to programs running in the PTY.
        self.screen.write_process_input = lambda text: self.send(text.encode())
        self.stream = pyte.ByteStream(self.screen)
        self.pending = bytearray()
        self.selection_start = self.selection_end = None
        self.reader = QSocketNotifier(self.session.fd, QSocketNotifier.Type.Read, self)
        self.reader.activated.connect(self.receive)
        self.writer = QSocketNotifier(self.session.fd, QSocketNotifier.Type.Write, self)
        self.writer.setEnabled(False)
        self.writer.activated.connect(self.flush)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_exit)
        self.timer.start(100)

    def resizeEvent(self, event):
        columns = max(2, int((self.width() - 16) / self.cell_width))
        rows = max(2, int((self.height() - 8) / self.cell_height))
        self.screen.resize(lines=rows, columns=columns)
        self.session.resize(columns, rows)
        super().resizeEvent(event)

    def send(self, data: bytes):
        if self.session.closed:
            return
        self.selection_start = self.selection_end = None
        self.pending.extend(data)
        self.flush()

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
        for _ in range(16):
            try:
                data = self.session.read()
            except OSError:
                data = b''
            if data is None:
                break
            if data == b'':
                self.reader.setEnabled(False)
                break
            self.stream.feed(data)
        self.update()

    def check_exit(self):
        status = self.session.poll()
        if status is not None and not self.session.closed:
            self.receive()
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
        self.send(text.encode('utf-8'))

    def shutdown(self):
        self.reader.setEnabled(False)
        self.writer.setEnabled(False)
        self.timer.stop()
        self.session.close()


class Terminal(QMainWindow):
    def __init__(self, cwd=None, command=None):
        super().__init__()
        self.setWindowTitle('Invariant Terminal')
        self.resize(1050, 680)
        self.cwd = cwd
        self.command = command or ['/bin/bash', '-i']
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        menu = self.menuBar().addMenu('Terminal')
        for title, shortcut, callback in (
            ('New tab', 'Ctrl+Shift+T', self.new_tab), ('Close tab', 'Ctrl+Shift+W', lambda: self.close_tab(self.tabs.currentIndex())),
            ('Copy', 'Ctrl+Shift+C', lambda: self.tabs.currentWidget().copy_selection()),
            ('Paste', 'Ctrl+Shift+V', lambda: self.tabs.currentWidget().paste())):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(callback)
            menu.addAction(action)
        self.statusBar().showMessage('Invariant Terminal alpha · Bash · Ctrl+Shift+T new tab · Shift+PageUp scrollback')
        self.new_tab()

    def new_tab(self):
        view = TerminalView(self.command, self.cwd)
        index = self.tabs.addTab(view, 'Terminal')
        self.tabs.setCurrentIndex(index)
        view.setFocus()

    def close_tab(self, index):
        if index < 0:
            return
        view = self.tabs.widget(index)
        view.shutdown()
        self.tabs.removeTab(index)
        view.deleteLater()
        if not self.tabs.count():
            self.close()

    def closeEvent(self, event):
        for index in range(self.tabs.count()):
            self.tabs.widget(index).shutdown()
        event.accept()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--smoke-test', action='store_true')
    parser.add_argument('--screenshot', type=Path)
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    command = ['/bin/sh', '-c', "printf '\033[32mInvariant Terminal\033[0m\\nPTY + UTF-8: café\\n'; sleep 0.2"] if args.smoke_test else None
    window = Terminal(args.directory, command)
    window.show()
    if args.smoke_test:
        deadline = time.monotonic() + 5
        view = window.tabs.currentWidget()
        while time.monotonic() < deadline and not view.session.closed:
            app.processEvents()
            time.sleep(0.01)
        assert view.session.closed and view.session.status == 0, 'PTY process did not finish'
        assert 'Invariant Terminal' in '\n'.join(view.screen.display), 'PTY output missing'
        assert 'café' in '\n'.join(view.screen.display), 'UTF-8 output missing'
        if args.screenshot:
            window.grab().save(str(args.screenshot))
        window.close()
        print('Invariant Terminal Qt/PTY smoke test passed.')
        return 0
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
