#!/usr/bin/env python3
"""Native Qt prototype. Uses existing desktop apps rather than replacing them."""
from __future__ import annotations

import argparse
from functools import partial
import json
from pathlib import Path
import sys

try:
    from PySide6.QtCore import QProcess, QSettings, QTimer, Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout,
        QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox,
        QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
        QStackedWidget, QVBoxLayout, QWidget,
    )
except ImportError:
    print("Invariant Center needs Debian's python3-pyside6.qtwidgets package.", file=sys.stderr)
    raise SystemExit(1)

from core import ACTIONS, filter_actions, format_bytes, release_info, resolve_action, system_info

HERE = Path(__file__).resolve().parent


def label(text: str, role: str = "", parent: QWidget | None = None) -> QLabel:
    widget = QLabel(text, parent)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


def page(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(30, 26, 30, 26)
    layout.setSpacing(18)
    layout.addWidget(label(title, "title"))
    layout.addWidget(label(subtitle, "muted"))
    return widget, layout


def card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 18, 18, 18)
    layout.setSpacing(10)
    return frame, layout


class Center(QMainWindow):
    def __init__(self, settings: QSettings) -> None:
        super().__init__()
        self.preferences = settings
        self.release = release_info()
        self.setWindowTitle("Invariant Center")
        self.setWindowIcon(QIcon.fromTheme("preferences-system"))
        self.resize(1080, 760)
        self.setMinimumSize(820, 640)
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(container)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(196)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(20, 28, 20, 20)
        side.setSpacing(18)
        side.addWidget(label("INVARIANT", "brand"))
        side.addWidget(label("OS / CONTROL CENTER", "eyebrow"))
        self.navigation = QListWidget()
        self.navigation.addItems(["Overview", "Launch", "Hardware", "About"])
        side.addWidget(self.navigation)
        side.addWidget(label(self.release["version"], "muted"))
        side.addWidget(label("LIVE PROTOTYPE", "eyebrow"))
        layout.addWidget(sidebar)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        for widget in (self.overview_page(), self.launch_page(), self.hardware_page(), self.about_page()):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(widget)
            self.pages.addWidget(scroll)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)
        self.statusBar().showMessage("Local controls. No automatic installations.")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()

    def action_button(self, key: str, title: str | None = None) -> QPushButton:
        action = next(item for item in ACTIONS if item.key == key)
        button = QPushButton(title or action.title)
        button.setIcon(QIcon.fromTheme(action.icon))
        button.clicked.connect(partial(self.launch, key))
        return button

    def overview_page(self) -> QWidget:
        widget, layout = page("Your desktop, your system.", "Invariant OS starts here. A Debian foundation with a custom control layer.")
        note, note_layout = card()
        note_layout.addWidget(label("Prototype, not an installer", "heading"))
        note_layout.addWidget(label("This build is for testing. It has no disk installer. Live-session changes are temporary unless you explicitly save them elsewhere.", "muted"))
        layout.addWidget(note)
        grid = QGridLayout()
        self.metrics: dict[str, QLabel] = {}
        for index, (key, heading) in enumerate((("memory", "MEMORY"), ("processors", "CPU THREADS"), ("session", "SESSION"), ("kernel", "KERNEL"))):
            tile, tile_layout = card()
            tile_layout.addWidget(label(heading, "eyebrow"))
            value = label("Reading…", "metric")
            tile_layout.addWidget(value)
            self.metrics[key] = value
            grid.addWidget(tile, index // 2, index % 2)
        layout.addLayout(grid)
        layout.addWidget(label("Quick access", "heading"))
        buttons = QHBoxLayout()
        buttons.addWidget(self.action_button("terminal"))
        buttons.addWidget(self.action_button("settings"))
        buttons.addWidget(self.action_button("files"))
        layout.addLayout(buttons)
        self.show_on_login = QCheckBox("Show Invariant Center when I sign in")
        self.show_on_login.setChecked(self.preferences.value("showOnLogin", True, type=bool))
        self.show_on_login.toggled.connect(lambda enabled: self.preferences.setValue("showOnLogin", enabled))
        layout.addWidget(self.show_on_login)
        layout.addStretch()
        return widget

    def launch_page(self) -> QWidget:
        widget, layout = page("Launch", "Search the curated shortcuts. This is not yet a system-wide application search.")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search terminal, files, settings, code…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_cards)
        layout.addWidget(self.search)
        grid = QGridLayout()
        self.action_cards: dict[str, QFrame] = {}
        for index, action in enumerate(ACTIONS):
            tile, tile_layout = card()
            tile_layout.addWidget(label(action.category.upper(), "eyebrow"))
            tile_layout.addWidget(label(action.title, "heading"))
            tile_layout.addWidget(label(action.description, "muted"))
            tile_layout.addStretch()
            tile_layout.addWidget(self.action_button(action.key, "Open"))
            grid.addWidget(tile, index // 2, index % 2)
            self.action_cards[action.key] = tile
        layout.addLayout(grid)
        self.empty_state = label("No matching shortcuts.", "muted")
        self.empty_state.hide()
        layout.addWidget(self.empty_state)
        layout.addStretch()
        return widget

    def hardware_page(self) -> QWidget:
        widget, layout = page("Hardware", "Read-only information from this running system. Inside a VM, this describes the virtual machine.")
        layout.addWidget(label("MEMORY IN USE", "eyebrow"))
        self.memory_bar = QProgressBar()
        self.memory_bar.setRange(0, 100)
        layout.addWidget(self.memory_bar)
        self.diagnostics = QPlainTextEdit()
        self.diagnostics.setReadOnly(True)
        self.diagnostics.setMinimumHeight(320)
        layout.addWidget(self.diagnostics, 1)
        copy_button = QPushButton("Copy system details")
        copy_button.clicked.connect(self.copy_diagnostics)
        layout.addWidget(copy_button)
        return widget

    def about_page(self) -> QWidget:
        widget, layout = page("Invariant OS", f"{self.release['version']} / {self.release['channel']}")
        for heading, body in (
            ("Foundation", f"{self.release['base']} with KDE Plasma. Linux, Debian and KDE remain upstream projects; this prototype is not their official release."),
            ("Custom in this prototype", "Invariant Center, the invariant command, packaging, desktop defaults and an automated live-image build recipe."),
            ("Not implemented yet", "Disk installation, a redesigned desktop shell, NVIDIA-specific tuning, gaming profiles, rollback and a signed Invariant update repository."),
            ("System identity", "The Debian os-release file stays intact for compatibility and updates. Invariant keeps its own release metadata separately."),
            ("Privacy", "Invariant Center does not send diagnostics or collect telemetry. Other included applications follow their own settings and policies."),
        ):
            box, box_layout = card()
            box_layout.addWidget(label(heading, "heading"))
            box_layout.addWidget(label(body, "muted"))
            layout.addWidget(box)
        layout.addStretch()
        return widget

    def filter_cards(self, query: str) -> None:
        keys = {action.key for action in filter_actions(query)}
        for key, widget in self.action_cards.items():
            widget.setVisible(key in keys)
        self.empty_state.setVisible(not keys)

    def refresh(self) -> None:
        data = system_info()
        self.metrics["memory"].setText(format_bytes(data["memory_total_bytes"]))
        self.metrics["processors"].setText(str(data["logical_processors"] or "Unknown"))
        self.metrics["session"].setText("Live / temporary" if data["live_session"] else "Development host")
        self.metrics["kernel"].setText(str(data["kernel"]))
        total, used = data["memory_total_bytes"], data["memory_used_bytes"]
        percent = round(100 * used / total) if total and used is not None else 0
        self.memory_bar.setValue(percent)
        self.memory_bar.setFormat(f"{format_bytes(used)} of {format_bytes(total)} (%p%)")
        self.diagnostics.setPlainText(json.dumps({"invariant": self.release, "system": data}, indent=2))

    def copy_diagnostics(self) -> None:
        QApplication.clipboard().setText(self.diagnostics.toPlainText())
        self.statusBar().showMessage("System details copied locally to the clipboard.", 5000)

    def launch(self, key: str) -> None:
        try:
            command = resolve_action(key)
            # No shell interpolation; only catalogued commands and fixed arguments.
            success, _pid = QProcess.startDetached(command[0], command[1:])
            if not success:
                raise OSError("The desktop could not start this program.")
            self.statusBar().showMessage("Launch request sent.", 4000)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Unable to launch", str(error))


def main() -> int:
    parser = argparse.ArgumentParser(description="Invariant Center")
    parser.add_argument("--first-run", action="store_true", help="Respect the show-on-login preference")
    parser.add_argument("--smoke-test", action="store_true", help="Construct the interface, test basic state and exit")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Invariant Center")
    app.setOrganizationName("Invariant OS")
    app.setStyle("Fusion")
    app.setStyleSheet((HERE / "style.qss").read_text(encoding="utf-8"))
    settings = QSettings("Invariant OS", "Center")
    if args.first_run and not settings.value("showOnLogin", True, type=bool):
        return 0
    window = Center(settings)
    window.show()
    if args.smoke_test:
        app.processEvents()
        assert window.pages.count() == 4
        assert len(window.action_cards) == len(ACTIONS)
        window.search.setText("zzzz_no_matching_app")
        assert all(item.isHidden() for item in window.action_cards.values())
        window.search.clear()
        assert all(not item.isHidden() for item in window.action_cards.values())
        window.close()
        print("Invariant Center GUI smoke test passed.")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
