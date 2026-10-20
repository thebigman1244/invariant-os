"""Review private terminal changes and keep selected entries through the broker."""
from __future__ import annotations

import html
import os
from pathlib import Path
import queue
import threading
import unicodedata

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
    QMessageBox, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from project_client import ProjectClientError
from workspace_changes import WorkspaceReview, changes


def _display(path):
    return ''.join(c if c.isprintable() and not unicodedata.category(c).startswith('C') else '\ufffd' for c in path)


class _ReviewIO(QThread):
    completed = Signal(str, object)
    failed = Signal(str)

    def __init__(self, root, parent):
        super().__init__(parent)
        self.root = root
        self.tasks = queue.Queue(maxsize=1)
        self.stopping = threading.Event()
        self.cached = None
        self.cached_key = None

    def submit(self, operation, value):
        try:
            if self.stopping.is_set() or not self.isRunning():
                return False
            self.tasks.put_nowait((operation, value))
            return True
        except queue.Full:
            return False

    def stop(self):
        self.stopping.set()

    def _clear(self):
        if self.cached is not None:
            self.cached.close()
        self.cached = self.cached_key = None

    def run(self):
        try:
            with WorkspaceReview(self.root, cancelled=self.stopping) as review:
                while not self.stopping.is_set():
                    try:
                        operation, value = self.tasks.get(timeout=.1)
                    except queue.Empty:
                        continue
                    try:
                        if operation == 'scan':
                            self._clear()
                            state = review.scan()
                            result = {'state':state,'changes':changes(value, state)}
                        else:
                            key = value.path, value.after
                            if self.cached_key != key:
                                self._clear()
                                self.cached = review.upload(value.path, value.after)
                                self.cached_key = key
                            # This exact sealed copy is retained until the next
                            # task or close, even if a queued UI signal is lost.
                            result = {'upload':self.cached,'path':value.path,
                                'previous_path':value.previous_path,
                                'text':os.pread(self.cached.descriptor,65536,0).decode('utf-8',errors='replace')}
                        self.completed.emit(operation, result)
                    except (OSError, ValueError) as error:
                        if not self.stopping.is_set():
                            self.failed.emit('A workspace file could not be read. Check its permissions and refresh; your session is still open.'
                                             if isinstance(error,OSError) else str(error))
        except (OSError, ValueError) as error:
            self.failed.emit('The workspace could not be opened for review. Your session is still open.'
                             if isinstance(error,OSError) else str(error))
        finally:
            self._clear()


class ProjectReview(QDialog):
    def __init__(self, client, parent=None, *, final=False, on_quiesced=None):
        super().__init__(parent)
        client.begin_review(self)
        self.client = client
        self.final = final
        self.quiesced = not final
        self.on_quiesced = on_quiesced
        self.accepted_close = False
        self.busy, self.awaiting, self.closing = False, False, False
        self.current = None
        self.plan, self.kept = [], 0
        self.setWindowTitle('Review project changes — Invariant')
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(980, 650)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24,20,24,20)
        heading = QLabel('Review and close project' if final else 'Review changes')
        heading.setObjectName('reviewTitle')
        layout.addWidget(heading)
        explanation = QLabel('Select the changes to keep in your project. Needed folders are included.\n'
            'Changes are kept one at a time. Removed files stay in recovery.')
        explanation.setTextFormat(Qt.TextFormat.PlainText)
        if final:
            explanation.setText('Running commands will stop before this final review. Select the changes to keep.\n'
                'You can return to the project; stopped commands will need to be started again.')
        layout.addWidget(explanation)
        buttons = QHBoxLayout()
        self.refresh_button = QPushButton('Refresh')
        self.select_button = QPushButton('Select all')
        self.keep_button = QPushButton('Keep selected')
        self.close_button = QPushButton('Back to project' if final else 'Close')
        self.finish_button = QPushButton('Close project')
        self.finish_button.setVisible(final)
        for button in (self.refresh_button,self.select_button):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.keep_button)
        buttons.addWidget(self.finish_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        splitter = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Keep','File or folder','Change'])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0,48)
        self.tree.setColumnWidth(1,250)
        self.tree.setAccessibleName('Workspace changes to keep')
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Reviewed file contents')
        self.preview.setPlaceholderText('Select a file to preview its current contents.')
        splitter.addWidget(self.tree)
        splitter.addWidget(self.preview)
        splitter.setSizes([450,500])
        layout.addWidget(splitter,1)
        self.status = QLabel('Reading workspace changes…')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.setStyleSheet('''QWidget { background: #161a24; color: #dce3ef; }
            QLabel#reviewTitle { font-size: 24px; font-weight: 600; }
            QTreeWidget, QPlainTextEdit { background: #10141c; border: 1px solid #30394a; padding: 7px; border-radius: 5px; }
            QPlainTextEdit { font-family: monospace; }
            QHeaderView::section { background: #202a39; border: none; padding: 7px; }
            QPushButton { background: #273449; border: 1px solid #40516a; border-radius: 5px; padding: 7px 14px; }
            QPushButton:disabled { color: #748094; background: #1b2230; }
            QTreeWidget::item { padding: 5px; }
            QTreeWidget::item:selected { background: #314a6d; }
            QTreeWidget::indicator { width: 14px; height: 14px; border: 1px solid #9caec5; background: #10141c; border-radius: 2px; }
            QTreeWidget::indicator:checked { background: #8fbfff; border-color: #8fbfff; }
            QSplitter::handle { width: 10px; }''')
        self.io = _ReviewIO(client.root,self)
        self.io.completed.connect(self._completed)
        self.io.failed.connect(self._failed)
        self.io.finished.connect(self._finished)
        self.refresh_button.clicked.connect(self.refresh)
        self.select_button.clicked.connect(self.select_all)
        self.keep_button.clicked.connect(self.keep_selected)
        self.close_button.clicked.connect(self.close)
        self.finish_button.clicked.connect(self.finish_project)
        self.tree.currentItemChanged.connect(self._selection)
        self.tree.itemChanged.connect(lambda *_: self._controls())
        self.io.start()
        if final:
            self.busy = self.awaiting = True
            self.status.setText('Stopping running commands before the final review…')
            self._controls()
            try:
                client.quiesce(self._checkpoint_receipt,owner=self)
            except (OSError,ValueError) as error:
                self.awaiting = False
                self._failed(str(error))
        else:
            self.refresh()

    def _checkpoint_receipt(self,reply):
        self.busy = self.awaiting = False
        if self.closing:
            self.io.stop()
            return
        if reply.get('ok') is not True:
            self.status.setText('Running commands could not be confirmed stopped. Return to the project and try again. Your workspace is still open.')
            self._controls()
            return
        self.quiesced = True
        if self.on_quiesced is not None:
            self.on_quiesced()
        self.refresh()

    def _controls(self):
        available = not self.busy and not self.closing and self.quiesced
        self.tree.setEnabled(available)
        self.refresh_button.setEnabled(available)
        self.select_button.setEnabled(available)
        checked = any(self.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked for i in range(self.tree.topLevelItemCount()))
        self.keep_button.setEnabled(available and checked and self.client.connection.editable)
        self.finish_button.setEnabled(available and self.current is not None)

    def _submit(self, operation, value):
        if self.busy or self.closing or not self.quiesced:
            return False
        if not self.io.submit(operation,value):
            self.status.setText('The review is stopping. Close this window and try again.')
            return False
        self.busy = True
        self._controls()
        return True

    def refresh(self):
        if self._submit('scan',self.client.baseline):
            self.current = None
            self.status.setText('Reading workspace changes…')

    def select_all(self):
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(0,Qt.CheckState.Checked)

    def _selection(self,current,previous):
        self.preview.clear()
        if current is None or self.busy or self.closing:
            return
        row = current.data(0,Qt.ItemDataRole.UserRole)
        if row.kind in ('unsupported','type_changed'):
            self.preview.setPlainText('This entry cannot be kept by the current file profile. It has been left in the workspace.')
            return
        if row.after is not None:
            if self._submit('preview',row):
                self.status.setText('Preparing the reviewed copy…')
        elif row.kind == 'removed':
            self.preview.setPlainText('Keeping this removal retains the original in project recovery.\n'
                'Selecting a removed folder includes its removed files and subfolders.')
        elif row.entry_type == 'folder':
            self.preview.setPlainText('This folder will be created when its selected files are kept.')
        else:
            self.preview.setPlainText('This entry cannot be kept by the current file profile. It has been left in the workspace.')

    def _completed(self,operation,value):
        self.busy = False
        if self.closing:
            self.io.stop()
            return
        if operation == 'scan':
            self.current = value['state']
            self.tree.blockSignals(True)
            self.tree.clear()
            self.preview.clear()
            for row in value['changes']:
                title = _display(row.path)
                label = row.kind.replace('_',' ').capitalize()
                if row.entry_type == 'folder' or (row.kind == 'removed' and row.before is None):
                    label += ' folder'
                item = QTreeWidgetItem(['',title,label])
                item.setData(0,Qt.ItemDataRole.UserRole,row)
                detail = _display(row.previous_path)+' → '+title if row.previous_path is not None else title
                item.setToolTip(1,'<pre>'+html.escape(detail)+'</pre>')
                if row.kind not in ('unsupported','type_changed'):
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(0,Qt.CheckState.Unchecked)
                else:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                self.tree.addTopLevelItem(item)
            self.tree.blockSignals(False)
            suffix = f'{self.kept} changes kept. ' if self.kept else ''
            self.status.setText(suffix+('Select the remaining changes to keep.' if value['changes'] else 'No unkept changes were found.'))
        elif operation == 'preview':
            self.preview.setPlainText(value['text'])
            size = value['upload'].state.size
            detail = ''
            if value['previous_path'] is not None:
                previous = _display(value['previous_path'])
                detail = ' Renamed from '+(previous if len(previous) <= 120 else previous[:48]+'…'+previous[-64:])+'.'
            self.status.setText(f'{size:,} bytes in the reviewed copy.'+detail+(' Showing the first 64 KiB as text.' if size > 65536 else ' Preview shown as text.'))
        else:
            self.awaiting = self.busy = True
            try:
                self.client.save_upload(self.client.root/value['path'],value['upload'],self._receipt,owner=self)
            except (OSError,ValueError) as error:
                self.awaiting = False
                self._failed(str(error))
        self._controls()

    def keep_selected(self):
        if self.busy or self.current is None or self.closing:
            return
        selected = [self.tree.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole)
            for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked]
        folders, saves, removed, removed_folders = set(), {}, set(), set()
        for row in selected:
            if row.kind == 'removed':
                if row.before is not None:
                    removed.add(row.path)
                else:
                    removed_folders.add(row.path)
                    removed.update(name for name in self.client.baseline.files if name.startswith(row.path+'/'))
                    removed_folders.update(name for name in self.client.baseline.directories if name.startswith(row.path+'/'))
            elif row.after is not None:
                saves[row.path] = row
                if row.previous_path is not None:
                    removed.add(row.previous_path)
            elif row.kind == 'added' and row.entry_type == 'folder':
                folders.add(row.path)
        for name in tuple(folders) + tuple(saves):
            parts = name.split('/')
            for index in range(1,len(parts)):
                parent = '/'.join(parts[:index])
                if parent not in self.client.baseline.directories:
                    folders.add(parent)
        self.plan = ([('mkdir',name,None) for name in sorted(folders,key=lambda p:(p.count('/'),p))]
            + [('save',name,row) for name,row in sorted(saves.items())]
            + [('remove',name,None) for name in sorted(removed,reverse=True)]
            + [('rmdir',name,None) for name in sorted(removed_folders,key=lambda p:(-p.count('/'),p))])
        self.kept = 0
        self._next()

    def _next(self):
        if self.closing:
            self.io.stop()
            return
        if not self.plan:
            self.busy = False
            self.refresh()
            return
        operation,path,row = self.plan.pop(0)
        self.status.setText('Keeping '+_display(path)+'…')
        if operation == 'save':
            self._submit('prepare',row)
        else:
            self.awaiting = self.busy = True
            self._controls()
            try:
                self.client.mutate(operation,self.client.root/path,self._receipt,owner=self)
            except (OSError,ValueError) as error:
                self.awaiting = False
                self._failed(str(error))

    def _receipt(self,reply):
        self.awaiting = self.busy = False
        if not reply.get('ok'):
            self.plan.clear()
            self.status.setText('This change was not confirmed. Your workspace and retained recovery copies are still available. Refresh before choosing another action.')
            if self.closing:
                self.io.stop()
            self._controls()
            return
        self.kept += 1
        self._next()

    def _failed(self,message):
        self.busy = False
        self.plan.clear()
        self.status.setText(message)
        self._controls()

    def finish_project(self):
        if not self.final or self.busy or self.closing or not self.quiesced or self.current is None:
            return
        if self.tree.topLevelItemCount():
            choice = QMessageBox(QMessageBox.Icon.Question,'Close project',
                'Some workspace changes have not been kept. Close and discard those remaining session changes?',parent=self)
            discard = choice.addButton('Close and discard remaining',QMessageBox.ButtonRole.DestructiveRole)
            choice.addButton(QMessageBox.StandardButton.Cancel)
            choice.setDefaultButton(QMessageBox.StandardButton.Cancel)
            choice.exec()
            if choice.clickedButton() != discard:
                return
        self.accepted_close = True
        self.close()

    def closeEvent(self,event):
        self.closing = True
        self.plan.clear()
        self._controls()
        if self.awaiting:
            self.status.setText('Waiting for the current change to finish…')
            event.ignore()
        elif self.io.isRunning():
            self.io.stop()
            event.ignore()
        else:
            self.client.end_review(self)
            if self.accepted_close:
                QDialog.accept(self)
                event.accept()
            else:
                super().closeEvent(event)

    def reject(self):
        if self.closing and not self.awaiting and not self.io.isRunning():
            super().reject()
        else:
            self.close()

    def _finished(self):
        if self.closing and not self.awaiting:
            self.close()
