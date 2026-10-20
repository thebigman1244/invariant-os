"""Trusted retained-copy browser; host folders are selected before IO grants."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import queue
import sys
import threading

from PySide6.QtCore import QDateTime, Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit, QPushButton,
    QSplitter, QVBoxLayout, QWidget)

from project_store import ProjectStoreError
from project_worker_host import ProjectWorker
from recovery_io import display_name


class RecoveryIO(QThread):
    completed = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = os.open(project, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.commands = queue.Queue(maxsize=1)
        self.stopping = threading.Event()
        self.cleanup_complete = False
        self.resource_proofs = {}

    def submit(self, operation, value):
        if self.stopping.is_set() or not self.isRunning():
            return False
        try:
            self.commands.put_nowait((operation, value))
            return True
        except queue.Full:
            return False

    def stop(self):
        self.stopping.set()

    def run(self):
        reader, preview, key = None, None, None
        try:
            while not self.stopping.is_set():
                try:
                    operation, value = self.commands.get(timeout=.1)
                except queue.Empty:
                    continue
                try:
                    if operation in ('list', 'preview'):
                        if preview is not None:
                            preview.close()
                            preview, key = None, None
                        if reader is None or reader.closed:
                            reader = ProjectWorker(self.project, purpose='recovery').start()
                            self.resource_proofs['reader'] = reader.resource_evidence()
                    if operation == 'list':
                        result = reader.recovery_page(value)
                    elif operation == 'preview':
                        preview = reader.recovery_preview(value[0],draft=True) if isinstance(value,tuple) else reader.recovery_preview(value)
                        key = value
                        text = os.pread(preview.descriptor, 65536, 0).decode('utf-8', errors='replace')
                        result = {'key': key, 'text': text, 'size': preview.size,
                                  'sha256': preview.sha256, 'truncated': preview.size > 65536}
                    elif operation == 'export':
                        requested_key, path = value
                        if preview is None or requested_key != key:
                            raise ProjectStoreError('Preview this copy before saving it.')
                        target = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                        try:
                            with ProjectWorker(target, purpose='export', editable=True) as writer:
                                self.resource_proofs['export'] = writer.resource_evidence()
                                writer.export_copy(path.name, preview)
                        finally:
                            os.close(target)
                        result = display_name(path.name)
                    else:
                        raise ProjectStoreError('Choose a recovery action.')
                    self.completed.emit(operation, result)
                except (OSError, ValueError, RuntimeError) as error:
                    # Fixed worker messages describe unconfirmed completion.
                    # Never automatically retry a possibly published export.
                    message = (str(error) if isinstance(error, ProjectStoreError) else
                               'This action could not be confirmed. Your retained copy is still available.')
                    self.failed.emit(operation, message)
        finally:
            if preview is not None:
                preview.close()
            try:
                if reader is not None:
                    reader.close()
                self.cleanup_complete = True
            finally:
                os.close(self.project)
                self.project = -1


class RecoveryWindow(QMainWindow):
    def __init__(self, project):
        super().__init__()
        self.project = Path(project)
        self.busy, self.closing, self.current_key = False, False, None
        self.offset, self.next_offset = 0, None
        self.setWindowTitle('Recover files — Invariant')
        self.resize(960, 640)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 20)
        heading = QLabel('Recover a file')
        heading.setObjectName('recoveryTitle')
        heading.setFont(QFont('Sans Serif', 20, QFont.Weight.Bold))
        project_label = QLabel(display_name(self.project.name))
        description = QLabel('Choose a retained copy, preview it, then save it under a new name.\n'
                             'Copies include unsaved drafts and earlier file versions.')
        for label in (heading, project_label, description):
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        buttons = QHBoxLayout()
        self.refresh = QPushButton('Refresh')
        self.previous = QPushButton('Previous')
        self.next = QPushButton('Next')
        self.save = QPushButton('Save a copy…')
        buttons.addWidget(self.refresh)
        buttons.addWidget(self.previous)
        buttons.addWidget(self.next)
        buttons.addStretch()
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        splitter = QSplitter()
        self.candidates = QListWidget()
        self.candidates.setAccessibleName('Retained file copies')
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(QFont('Monospace', 11))
        self.preview.setAccessibleName('Recovery preview')
        self.preview.setPlaceholderText('Select a copy to preview its contents.')
        splitter.addWidget(self.candidates)
        splitter.addWidget(self.preview)
        splitter.setSizes([320, 600])
        layout.addWidget(splitter, 1)
        self.status = QLabel('Loading retained copies…')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.setCentralWidget(central)
        self.setStyleSheet('''QWidget { background: #161a24; color: #dce3ef; }
            QLabel#recoveryTitle { font-size: 24px; font-weight: 600; }
            QListWidget, QPlainTextEdit { background: #10141c; border: 1px solid #30394a; border-radius: 5px; padding: 8px; }
            QPushButton { background: #273449; border: 1px solid #40516a; border-radius: 5px; padding: 7px 14px; }
            QPushButton:disabled { color: #748094; background: #1b2230; }
            QListWidget::item { padding: 9px 3px; }
            QListWidget::item:selected { background: #314a6d; }
            QSplitter::handle { width: 10px; }''')
        self.io = RecoveryIO(self.project, self)
        self.io.completed.connect(self._completed)
        self.io.failed.connect(self._failed)
        self.io.finished.connect(self._finished)
        self.refresh.clicked.connect(lambda: self.load(0))
        self.previous.clicked.connect(lambda: self.load(max(0, self.offset-4)))
        self.next.clicked.connect(lambda: self.load(self.next_offset))
        self.candidates.currentItemChanged.connect(self._selection)
        self.save.clicked.connect(self.choose_destination)
        self.io.start()
        self.load(0)

    def _controls(self):
        available = not self.busy and not self.closing
        self.refresh.setEnabled(available)
        self.previous.setEnabled(available and self.offset > 0)
        self.next.setEnabled(available and self.next_offset is not None)
        self.candidates.setEnabled(available)
        self.save.setEnabled(available and self.current_key is not None)

    def _start(self, operation, value):
        if self.busy or self.closing:
            return False
        if not self.io.submit(operation, value):
            self.status.setText('Please wait for the current recovery action to finish.')
            return False
        self.busy = True
        self._controls()
        return True

    def load(self, offset):
        if offset is None or self.busy or self.closing:
            return
        self.current_key = None
        self.preview.clear()
        self.offset = offset
        if self._start('list', offset):
            self.status.setText('Loading retained copies…')

    def _selection(self, current, previous):
        self.current_key = None
        self.preview.clear()
        if current is None or self.busy or self.closing:
            self._controls()
            return
        row = current.data(Qt.ItemDataRole.UserRole)
        if row['kind'] not in ('file','draft'):
            self.status.setText('This entry is a link, folder, special file, or exceeds the preview limit. It has been kept.')
            self._controls()
            return
        if self._start('preview', (row['key'],True) if row['kind']=='draft' else row['key']):
            self.status.setText('Preparing preview…')

    def _completed(self, operation, value):
        self.busy = False
        if operation == 'list':
            self.candidates.blockSignals(True)
            self.candidates.clear()
            for row in value['items']:
                detail = f"{row['bytes']:,} bytes" if row['kind'] in ('file','draft') else 'Cannot preview'
                if row['kind']=='draft':
                    detail = 'Unsaved draft · '+detail
                retained = QDateTime.fromMSecsSinceEpoch(row['modified_ns']//1000000).toString('MMM d, yyyy · hh:mm:ss')
                item = QListWidgetItem(row['label']+'\n'+detail+'\n'+retained)
                item.setData(Qt.ItemDataRole.UserRole, row)
                self.candidates.addItem(item)
            self.candidates.blockSignals(False)
            self.next_offset = value['next']
            self.status.setText('Select a copy to preview.' if value['items'] else 'No retained copies were found in this project.')
        elif operation == 'preview':
            self.current_key = value['key']
            self.preview.setPlainText(value['text'])
            suffix = ' Showing the first 64 KiB as text.' if value['truncated'] else ' Preview shown as text.'
            self.status.setText(f"{value['size']:,} bytes ready to save."+suffix)
        else:
            self.status.setText('Saved '+value+'. The retained copy is still available.')
        self._controls()

    def _failed(self, operation, message):
        self.busy = False
        if operation != 'export':
            self.current_key = None
        self.status.setText(message)
        self._controls()

    def choose_destination(self):
        if self.current_key is None or self.busy:
            return
        chosen, _ = QFileDialog.getSaveFileName(self, 'Save recovery copy',
            str(self.project.parent/'recovered-file'), options=QFileDialog.Option.DontConfirmOverwrite)
        if chosen:
            self.save_to(Path(chosen))

    def save_to(self, path):
        if self.current_key is not None and self._start('export', (self.current_key, Path(path))):
            self.status.setText('Saving a new copy…')

    def closeEvent(self, event):
        if self.io.isRunning():
            event.ignore()
            self.closing = True
            self.status.setText('Finishing the recovery action…')
            self._controls()
            self.io.stop()
        else:
            event.accept()

    def _finished(self):
        if self.closing:
            self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path)
    args = parser.parse_args()
    from frontend_guard import harden_frontend
    harden_frontend()
    application = QApplication(['invariant-recover'])
    from programming_style import apply_programming_style
    apply_programming_style(application)
    project = args.project
    if project is None:
        chosen = QFileDialog.getExistingDirectory(None, 'Choose project to recover', str(Path.home()))
        if not chosen:
            return 0
        project = Path(chosen)
    try:
        window = RecoveryWindow(project.absolute())
    except OSError:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(None, 'Recover files', 'The selected project folder could not be opened.')
        return 125
    window.show()
    return application.exec()


if __name__ == '__main__':
    raise SystemExit(main())
