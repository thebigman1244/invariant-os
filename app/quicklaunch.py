"""Invariant Quick Launcher: a native dialog for apps, settings and saved app groups."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
import tempfile
from PySide6.QtCore import QEvent, QProcess, QSettings, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout
from core import resolve_action
from launchercatalog import catalog, search
from workspaces import DEFAULT_WORKSPACES, decode_workspaces, encode_workspaces

HERE = Path(__file__).resolve().parent


class QuickLauncher(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Invariant Quick Launcher")
        self.setWindowIcon(QIcon.fromTheme("invariant-center"))
        self.resize(620, 510)
        self.setMinimumSize(450, 330)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        heading = QLabel("Open what you need")
        heading.setProperty("role", "heading")
        layout.addWidget(heading)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search apps, settings or a saved workspace…")
        self.query.setClearButtonEnabled(True)
        layout.addWidget(self.query)
        self.results = QListWidget()
        self.results.setObjectName("launcherResults")
        layout.addWidget(self.results, 1)
        self.status = QLabel("Enter to open · ↑↓ to choose · Escape to close")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setProperty("role", "muted")
        layout.addWidget(self.status)
        try:
            workspaces = decode_workspaces(settings.value("workspaces", encode_workspaces(DEFAULT_WORKSPACES), type=str))
            self.entries = catalog(workspaces)
        except ValueError:
            self.entries = catalog({})
            self.status.setText("Saved workspaces could not be read. App shortcuts remain available.")
        self.query.textChanged.connect(self.refilter)
        self.query.returnPressed.connect(self.open_selected)
        self.results.itemActivated.connect(lambda _item: self.open_selected())
        self.query.installEventFilter(self)
        self.refilter("")
        self.query.setFocus()

    def refilter(self, text: str) -> None:
        self.filtered = search(self.entries, text)
        self.results.clear()
        for entry in self.filtered:
            item = QListWidgetItem(QIcon.fromTheme(entry.icon), entry.title + "\n" + entry.description)
            item.setToolTip(entry.description)
            self.results.addItem(item)
        if self.filtered:
            self.results.setCurrentRow(0)
            self.status.setText("Enter to open · ↑↓ to choose · Escape to close")
        else:
            self.status.setText("No matches. Try terminal, microphone, startup or Develop.")

    def eventFilter(self, obj, event) -> bool:
        if obj is self.query and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                offset = -1 if event.key() == Qt.Key.Key_Up else 1
                self.results.setCurrentRow(max(0, min(self.results.count() - 1, self.results.currentRow() + offset)))
                return True
        return super().eventFilter(obj, event)

    def open_selected(self) -> None:
        index = self.results.currentRow()
        if not 0 <= index < len(self.filtered):
            return
        entry = self.filtered[index]
        errors = []
        for key in entry.targets:
            try:
                command = resolve_action(key)
                success, _pid = QProcess.startDetached(command[0], command[1:])
                if not success:
                    raise OSError("Launch request failed: " + key)
            except (OSError, ValueError) as error:
                errors.append(str(error))
        if errors:
            box = QMessageBox(self)
            box.setWindowTitle("Some apps could not start")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText("\n".join(errors))
            box.exec()
        else:
            self.accept()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Invariant Quick Launcher")
    app.setDesktopFileName("invariant-launcher")
    app.setStyle("Fusion")
    temporary = tempfile.TemporaryDirectory() if args.smoke_test else None
    settings = QSettings(str(Path(temporary.name) / "test.ini"), QSettings.Format.IniFormat) if temporary else QSettings("Invariant OS", "Center")
    theme = settings.value("theme", "dark", type=str)
    app.setStyleSheet((HERE / ("style-light.qss" if theme == "light" else "style.qss")).read_text())
    window = QuickLauncher(settings)
    window.show()
    if args.smoke_test:
        app.processEvents()
        window.query.setText("microphone")
        assert any(entry.key == "audio" for entry in window.filtered)
        window.query.setText("Develop")
        assert any(entry.key == "workspace:Develop" for entry in window.filtered)
        window.query.setText("does-not-match-any-app-999")
        assert not window.filtered
        window.close()
        app.processEvents()
        temporary.cleanup()
        print("Quick Launcher widget/search smoke test passed; no apps launched.")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
