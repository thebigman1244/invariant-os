#!/usr/bin/env python3
"""Invariant source editor: original Qt UI for private programming projects."""
from __future__ import annotations

import argparse
from pathlib import Path
import secrets
import sys

from PySide6.QtCore import QRegularExpression, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFontDatabase, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QToolBar

from editor_files import DocumentError, read_document, save_document
from frontend_guard import harden_frontend


class SourceHighlight(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.enabled = False
        words = 'let|print|if|else|while|return|i64|fn|call|ret|end|push|dup|drop|swap|add|sub|mul|div|mod|neg|not|eq|ne|lt|le|gt|ge|load|store|slot|addr|jmp|jz|label|exit|read64|write64|syscall|text'
        self.pattern = QRegularExpression(r'//[^\n]*|#[^\n]*|"(?:[^"\\]|\\.)*"|\b(?:'+words+r')\b|\b\d+\b')
        self.formats = []
        for color in ('#7d8799', '#8acb88', '#80aaff', '#e0ba72'):
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            self.formats.append(style)

    def highlightBlock(self, text):
        if not self.enabled:
            return
        matches = self.pattern.globalMatch(text)
        while matches.hasNext():
            match = matches.next()
            word = match.captured()
            kind = 0 if word.startswith(('#', '//')) else 1 if word.startswith('"') else 3 if word.isdecimal() else 2
            self.setFormat(match.capturedStart(), match.capturedLength(), self.formats[kind])


class Editor(QMainWindow):
    closed = Signal()
    save_finished = Signal(bool)

    def __init__(self, path: Path | None = None, parent=None, *, project_client=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.project_client = project_client
        self.saving = self._close_after_save = False
        self.path = self.snapshot = None
        self.line_ending = '\n'
        self._drafting = self._draft_failed = self._close_after_draft = False
        self._draft_version = self._draft_epoch = 0
        self._draft_last = None
        self._opening = False
        self._untitled_draft = 'Untitled-'+secrets.token_hex(4)+'.iv'
        self.draft_timer = QTimer(self)
        self.draft_timer.setSingleShot(True)
        self.draft_timer.setInterval(750)
        self.draft_timer.timeout.connect(self.recover_draft)
        self.recovery_status = QLabel()
        self.statusBar().addPermanentWidget(self.recovery_status)
        self.resize(940, 640)
        self.setMinimumSize(520, 320)
        self.text = QPlainTextEdit()
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(11)
        self.text.setFont(font)
        if project_client is not None and not project_client.connection.editable:
            self.text.setReadOnly(True)
        self.text.setTabStopDistance(self.text.fontMetrics().horizontalAdvance(' ') * 4)
        self.text.setStyleSheet('QPlainTextEdit { background: #161a24; color: #dce3ef; border: none; padding: 12px; selection-background-color: #345686; }')
        self.setCentralWidget(self.text)
        self.highlighter = SourceHighlight(self.text.document())
        self.find_bar = QToolBar('Find', self)
        self.find_bar.setMovable(False)
        self.find_field = QLineEdit()
        self.find_field.setPlaceholderText('Find in this file')
        self.find_field.setMaximumWidth(360)
        self.find_bar.addWidget(self.find_field)
        self.find_bar.addAction('Previous', lambda: self.find(backward=True))
        self.find_bar.addAction('Next', self.find)
        self.find_bar.addAction('Close', self.hide_find)
        self.addToolBar(self.find_bar)
        self.find_bar.hide()
        self.find_field.returnPressed.connect(self.find)
        QShortcut(QKeySequence('Esc'), self.find_bar, activated=self.hide_find)
        # Retain the Python menu wrappers as well as their Qt ownership. Older
        # Debian PySide releases can otherwise collect a transient wrapper
        # returned by QAction.menu() during programmatic menu traversal.
        self.file_menu = self.menuBar().addMenu('File')
        for title, key, callback in (('Open…', QKeySequence.StandardKey.Open, self.choose_open),
                                     ('Save', QKeySequence.StandardKey.Save, self.save),
                                     ('Save as…', QKeySequence.StandardKey.SaveAs, self.save_as),
                                     ('Close', QKeySequence.StandardKey.Close, self.close)):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(callback)
            self.file_menu.addAction(action)
            if title == 'Save':
                self.save_action = action
        self.edit_menu = self.menuBar().addMenu('Edit')
        for title, key, callback in (('Undo', QKeySequence.StandardKey.Undo, self.text.undo),
                                     ('Redo', QKeySequence.StandardKey.Redo, self.text.redo),
                                     ('Cut', QKeySequence.StandardKey.Cut, self.text.cut),
                                     ('Copy', QKeySequence.StandardKey.Copy, self.text.copy),
                                     ('Paste', QKeySequence.StandardKey.Paste, self.text.paste),
                                     ('Select all', QKeySequence.StandardKey.SelectAll, self.text.selectAll)):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(callback)
            self.edit_menu.addAction(action)
        for title, shortcut, callback in (('Find…', 'Ctrl+F', self.show_find),
                                           ('Find next', 'F3', self.find),
                                           ('Find previous', 'Shift+F3', lambda: self.find(backward=True))):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(callback)
            self.edit_menu.addAction(action)
        self.text.document().modificationChanged.connect(self.update_title)
        self.text.textChanged.connect(self._draft_changed)
        self.text.cursorPositionChanged.connect(self.update_status)
        if path is not None:
            try:
                self.open_path(path)
            except (OSError, DocumentError):
                self.deleteLater()
                raise
        self.update_title()
        self.update_status()

    def show_find(self):
        selection = self.text.textCursor().selectedText()
        if selection and '\u2029' not in selection:
            self.find_field.setText(selection)
        self.find_bar.show()
        self.find_field.setFocus()
        self.find_field.selectAll()

    def hide_find(self):
        self.find_bar.hide()
        self.text.setFocus()

    def find(self, *, backward=False):
        needle = self.find_field.text()
        if not needle:
            self.show_find()
            return False
        original = self.text.textCursor()
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        if not self.text.find(needle, flags):
            cursor = self.text.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            self.text.setTextCursor(cursor)
            if not self.text.find(needle, flags):
                self.text.setTextCursor(original)
                self.statusBar().showMessage('No match in this file.')
                return False
        return True

    def update_title(self, *_):
        name = self.path.name if self.path else 'Untitled'
        modified = ' •' if self.text.document().isModified() else ''
        self.setWindowTitle(f'{name}{modified} — Invariant Editor')

    def update_status(self):
        cursor = self.text.textCursor()
        language = 'Invariant Low' if self.path and self.path.suffix == '.ivl' else 'Invariant' if self.path and self.path.suffix == '.iv' else 'Text'
        location = str(self.path) if self.path else 'Not saved'
        if self.project_client is not None:
            try:
                location = self.project_client.name+' / '+self.project_client.connection.relative(self.path) if self.path else self.project_client.name
            except ValueError:
                location = 'Outside this project'
        ending = 'CRLF' if self.line_ending == '\r\n' else 'LF'
        self.statusBar().showMessage(f'{language} · UTF-8 · {ending} · {cursor.blockNumber()+1}:{cursor.positionInBlock()+1} · {location}')

    def open_path(self, path: Path):
        path, content, snapshot = read_document(path)
        self.path, self.snapshot = path, snapshot
        self.line_ending = '\r\n' if '\r\n' in content and '\n' not in content.replace('\r\n', '') else '\n'
        self._opening = True
        self._draft_epoch += 1
        self._draft_last = None
        self.draft_timer.stop()
        self._draft_failed = False
        self.recovery_status.clear()
        try:
            self.text.setPlainText(content)
        finally:
            self._opening = False
        self.text.document().setModified(False)
        self.highlighter.enabled = path.suffix in ('.iv', '.ivl')
        self.highlighter.rehighlight()
        self.update_title()
        self.update_status()

    def _draft_changed(self):
        if self._opening or self.project_client is None or not self.project_client.connection.editable:
            return
        self._draft_version += 1
        self.recovery_status.setText('Recovery unavailable — use Save' if self._draft_failed else 'Recovery pending')
        if not self._draft_failed:
            self.draft_timer.start()

    def recover_draft(self):
        self.draft_timer.stop()
        if (self.project_client is None or self._draft_failed
                or not self.project_client.connection.editable):
            return
        if not self.text.document().isModified():
            self.recovery_status.clear()
            return
        if self._drafting or self._draft_last == (self._draft_epoch,self._draft_version):
            return
        if self.saving or self.project_client.review_owner is not None:
            self.draft_timer.start()
            return
        from project_client import DraftBusy
        try:
            data = self.text.toPlainText().replace('\n',self.line_ending).encode('utf-8')
            version, epoch = self._draft_version, self._draft_epoch
            path = self.path or self.project_client.root/self._untitled_draft
            self.project_client.draft(path,data,lambda reply: self._draft_finished(reply,version,epoch))
            self._drafting = True
            self.recovery_status.setText('Keeping recovery copy…')
        except DraftBusy:
            self.draft_timer.start()
        except (OSError,ValueError,UnicodeError):
            self._draft_failed = True
            self.recovery_status.setText('Recovery unavailable — use Save')

    def _draft_finished(self,reply,version,epoch):
        self._drafting = False
        if epoch == self._draft_epoch:
            if not reply.get('ok'):
                # Unknown completion must not cause an automatic retry into a
                # possibly published slot. Explicit project Save stays separate.
                self._draft_failed = True
                self.recovery_status.setText('Recovery not confirmed — use Save')
            elif self.text.document().isModified():
                self._draft_last = epoch,version
                current = self._draft_version == version
                self.recovery_status.setText('Recovery copy saved' if current else 'Recovery pending')
                if not current:
                    self.draft_timer.start()
            else:
                self._draft_last = epoch,version
                self.recovery_status.clear()
        elif self.text.document().isModified():
            self.draft_timer.start()
        close, self._close_after_draft = self._close_after_draft, False
        if close:
            self.close()

    def confirm_close(self):
        if self.saving:
            self.statusBar().showMessage('Saving this file. Wait for confirmation before closing.')
            return False
        if self._drafting:
            self.statusBar().showMessage('Finishing the current recovery copy. Your source still has unsaved changes.')
            return False
        if not self.text.document().isModified():
            return True
        choice = QMessageBox.question(self, 'Unsaved changes', 'Save your changes before closing this file?',
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if choice == QMessageBox.StandardButton.Save:
            result = self.save()
            if self.saving:
                self._close_after_save = True
            return result
        return choice == QMessageBox.StandardButton.Discard

    def choose_open(self):
        home = self.project_client.root if self.project_client is not None else Path.home()
        path, _filter = QFileDialog.getOpenFileName(self, 'Open source', str(self.path.parent if self.path else home))
        if path and self.confirm_close():
            try:
                self.open_path(Path(path))
            except (OSError, DocumentError) as error:
                QMessageBox.warning(self, 'Open source', str(error))

    def save(self):
        if self.saving:
            return False
        if self.path is None:
            return self.save_as()
        if self.project_client is not None:
            return self._save_project(self.path, self.snapshot)
        try:
            self.snapshot = save_document(self.path, self.text.toPlainText().replace('\n', self.line_ending), self.snapshot)
        except (OSError, DocumentError, UnicodeError) as error:
            QMessageBox.warning(self, 'Save source', str(error))
            return False
        self.text.document().setModified(False)
        self.update_title()
        return True

    def _save_project(self, target, expected):
        try:
            target = target.absolute().parent.resolve()/target.name
            self.project_client.connection.relative(target)
            content = self.text.toPlainText().replace('\n', self.line_ending)
            data = content.encode('utf-8')
            if not self.project_client.connection.editable:
                raise DocumentError('This project was opened for reading only.')
            snapshot = save_document(target, content, expected)
            self.path, self.snapshot = target, snapshot
            self.highlighter.enabled = target.suffix in ('.iv', '.ivl')
            self.highlighter.rehighlight()
            self.text.document().setModified(True)
            generation = self.text.document().revision()
            self.saving = True
            self.save_action.setEnabled(False)
            self.project_client.save(target, data, lambda reply: self._project_saved(reply, generation))
        except (OSError, ValueError, UnicodeError) as error:
            self.saving = False
            self.save_action.setEnabled(True)
            QMessageBox.warning(self, 'Save source', str(error))
            return False
        self.update_title()
        self.statusBar().showMessage('Saving '+target.name+'…')
        return False  # An asynchronous request is not a durable acknowledgment.

    def _project_saved(self, reply, generation):
        self.saving = False
        self.save_action.setEnabled(True)
        clean = bool(reply['ok']) and self.text.document().revision() == generation
        if clean:
            self.text.document().setModified(False)
            self.recovery_status.clear()
        self.update_title()
        if reply['ok']:
            self.statusBar().showMessage('Saved.' if clean else 'Saved the earlier version. Your new edits are still unsaved.')
        else:
            message = ('Another program changed this file. Your edit is kept in this session. '
                       'Save it under a new name to keep both versions.' if reply.get('error') == 'conflict' else
                       'The save was not confirmed. Your edit is kept in this session; keep this window open until you have saved or copied it.')
            QMessageBox.warning(self, 'Save not confirmed', message)
        close, self._close_after_save = self._close_after_save and clean, False
        self.save_finished.emit(clean)
        if close:
            self.close()

    def save_as(self):
        if self.saving:
            return False
        home = self.project_client.root if self.project_client is not None else Path.home()
        path, _filter = QFileDialog.getSaveFileName(self, 'Save source as', str(self.path or home/'untitled.iv'))
        if not path:
            return False
        target = Path(path)
        # The dialog confirms replacement; read that exact version so a
        # subsequent outside edit is still refused by save_document.
        try:
            expected = read_document(target)[2] if target.exists() else None
            if self.project_client is not None:
                return self._save_project(target, expected)
            snapshot = save_document(target, self.text.toPlainText().replace('\n', self.line_ending), expected)
        except (OSError, DocumentError, UnicodeError) as error:
            QMessageBox.warning(self, 'Save source as', str(error))
            return False
        self.path, self.snapshot = target.absolute().parent.resolve()/target.name, snapshot
        self.highlighter.enabled = self.path.suffix in ('.iv', '.ivl')
        self.highlighter.rehighlight()
        self.text.document().setModified(False)
        self.update_title()
        self.update_status()
        return True

    def closeEvent(self, event):
        if self._drafting:
            self._close_after_draft = True
        if self.confirm_close():
            self.draft_timer.stop()
            event.accept()
            self.closed.emit()
        else:
            event.ignore()


def main():
    if sys.platform == 'linux':
        harden_frontend()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', type=Path)
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    from programming_style import apply_programming_style
    apply_programming_style(app)
    app.setApplicationName('Invariant Editor')
    try:
        window = Editor(args.file)
    except (OSError, DocumentError) as error:
        QMessageBox.warning(None, 'Open source', str(error))
        return 1
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
