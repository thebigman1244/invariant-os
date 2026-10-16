"""Scratchpad and explicit, local export/import of Center preferences."""
from __future__ import annotations
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from core import in_live_session
from sessionkit import (MAX_NOTES, atomic_write, backup_kit, encode_kit,
                        read_kit, validate_notes)
from workspaces import DEFAULT_WORKSPACES, decode_workspaces, encode_workspaces


def plain_label(text: str, role: str = "muted") -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setProperty("role", role)
    return widget


class SessionPane(QWidget):
    def __init__(self, settings: QSettings, version: str, on_import: Callable[[], None]):
        super().__init__()
        self.settings = settings
        self.version = version
        self.on_import = on_import
        self.live_session = in_live_session()
        self.dirty = False
        self.last_backup: Path | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 26)
        layout.setSpacing(16)
        layout.addWidget(plain_label("Notes & session kit", "title"))
        layout.addWidget(plain_label("Keep small notes here. Export a session kit to back up or move your Center setup."))
        warning = QFrame()
        warning.setObjectName("card")
        inner = QVBoxLayout(warning)
        inner.addWidget(plain_label("LOCAL DOES NOT MEAN PERSISTENT" if self.live_session else "SAVED LOCALLY", "eyebrow"))
        inner.addWidget(plain_label(
            "In this live image, autosaved notes still disappear at shutdown. Export to a shared folder or other storage outside the live session. The kit is plain text, not encrypted; do not store passwords here."
            if self.live_session else "Autosaved notes are stored with your Center preferences. Export a separate copy for backups. Session kits are plain text; do not store passwords here."))
        layout.addWidget(warning)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes, ideas, commands to remember… Nothing typed here is executed.")
        self.notes.setMinimumHeight(230)
        self.notes.setPlainText(settings.value("notes", "", type=str))
        layout.addWidget(self.notes, 1)
        self.note_status = plain_label(f"{len(self.notes.toPlainText()):,} / {MAX_NOTES:,} characters. " + self.storage_hint())
        layout.addWidget(self.note_status)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(650)
        self.save_timer.timeout.connect(self.save_notes)
        self.notes.textChanged.connect(self.notes_changed)
        row = QHBoxLayout()
        for title, function in (("Save notes now", self.save_notes), ("Export notes .txt", self.export_notes)):
            button = QPushButton(title)
            button.clicked.connect(function)
            row.addWidget(button)
        layout.addLayout(row)
        layout.addWidget(plain_label("Carry your setup", "heading"))
        layout.addWidget(plain_label("A session kit contains notes, saved app groups, Center theme and its open-on-login choice. It does NOT include files, installed apps, desktop layouts, browser history or passwords. Import does not launch apps."))
        row = QHBoxLayout()
        for title, function in (("Export session kit", self.export_kit), ("Import session kit", self.import_kit)):
            button = QPushButton(title)
            button.clicked.connect(function)
            row.addWidget(button)
        layout.addLayout(row)
        self.kit_status = plain_label("Before an import, the current Center settings are backed up locally. " + (
            "Save that backup externally to retain it after shutdown." if self.live_session else "Keep a separate copy of important backups on another disk."))
        self.kit_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.kit_status)

    def message(self, title: str, text: str, confirm: bool = False) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setIcon(QMessageBox.Icon.Question if confirm else QMessageBox.Icon.Warning)
        box.setStandardButtons((QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) if confirm else QMessageBox.StandardButton.Ok)
        if confirm:
            box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def notes_changed(self) -> None:
        self.dirty = True
        self.note_status.setText(f"{len(self.notes.toPlainText()):,} / {MAX_NOTES:,} characters. Saving locally…")
        self.save_timer.start()

    def storage_hint(self) -> str:
        return "Saved locally; export before shutting down the live session." if self.live_session else "Saved in your Center preferences."

    def save_notes(self) -> bool:
        self.save_timer.stop()
        try:
            notes = validate_notes(self.notes.toPlainText())
            self.settings.setValue("notes", notes)
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                raise OSError("Unable to write Center preferences.")
            self.dirty = False
            self.note_status.setText(f"{len(notes):,} / {MAX_NOTES:,} characters. " + self.storage_hint())
            return True
        except (OSError, ValueError) as error:
            self.note_status.setText("NOT SAVED: " + str(error))
            return False

    def snapshot(self) -> dict:
        return {
            "notes": validate_notes(self.notes.toPlainText()),
            "theme": self.settings.value("theme", "dark", type=str),
            "show_on_login": self.settings.value("showOnLogin", False, type=bool),
            "workspaces": decode_workspaces(self.settings.value("workspaces", encode_workspaces(DEFAULT_WORKSPACES), type=str)),
        }

    def export_notes(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(self, "Export outside the live session" if self.live_session else "Export notes", "invariant-notes.txt", "Text files (*.txt)")
        if not path:
            return
        try:
            raw = validate_notes(self.notes.toPlainText()).encode("utf-8")
            atomic_write(Path(path), raw)
            self.kit_status.setText("Notes exported to: " + path + (". Verify that this location survives a live-session shutdown." if self.live_session else "."))
        except (OSError, ValueError) as error:
            self.message("Export failed", str(error))

    def export_to(self, path: Path) -> None:
        atomic_write(path, encode_kit(self.snapshot(), self.version))

    def export_kit(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(self, "Export outside the live session" if self.live_session else "Export session kit", "invariant-session.json", "Session kits (*.json)")
        if not path:
            return
        try:
            self.export_to(Path(path))
            self.kit_status.setText("Session kit exported to: " + path + ". Contains your notes as plain text.")
        except (OSError, ValueError) as error:
            self.message("Export failed", str(error))

    def apply_import(self, data: dict) -> Path:
        # Validate again even when called by a test or a future UI entrypoint.
        from sessionkit import validate_settings
        candidate = validate_settings(data["settings"])
        original = self.snapshot()
        backup = backup_kit(Path(self.settings.fileName()).parent / "session-backups", encode_kit(original, self.version))
        mapping = {"notes": "notes", "theme": "theme", "show_on_login": "showOnLogin", "workspaces": "workspaces"}
        try:
            for key, target in mapping.items():
                value = encode_workspaces(candidate[key]) if key == "workspaces" else candidate[key]
                self.settings.setValue(target, value)
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                raise OSError("Unable to save imported preferences; recovery backup: " + str(backup))
        except OSError:
            for key, target in mapping.items():
                self.settings.setValue(target, encode_workspaces(original[key]) if key == "workspaces" else original[key])
            self.settings.sync()
            raise
        self.save_timer.stop()
        self.notes.blockSignals(True)
        self.notes.setPlainText(candidate["notes"])
        self.notes.blockSignals(False)
        self.dirty = False
        self.last_backup = backup
        self.note_status.setText("Imported notes saved locally. Export externally before shutting down.")
        self.on_import()
        return backup

    def import_kit(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(self, "Choose an Invariant session kit", "", "Session kits (*.json)")
        if not path:
            return
        try:
            data = read_kit(Path(path))
            candidate = data["settings"]
            summary = (f"Replace Center settings with this kit from {data['source_version']}?\n\n"
                       f"{len(candidate['workspaces'])} workspaces, {len(candidate['notes']):,} note characters, "
                       f"{candidate['theme']} theme.\n\nA local backup is created before import. No apps are launched. "
                       "This does not restore the OS or other files.")
            if not self.message("Import session kit", summary, confirm=True):
                return
            backup = self.apply_import(data)
            self.kit_status.setText("Imported. Previous Center settings: " + str(backup) + ". Import that JSON to restore them; export it externally to keep it after shutdown.")
        except (OSError, ValueError, KeyError) as error:
            self.message("Import stopped", str(error))
