#!/usr/bin/env python3
"""Invariant Center: programming tools, workspaces and system controls."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

try:
    from PySide6.QtCore import QLockFile, QProcess, QSettings, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QIcon, QKeySequence, QShortcut
    from PySide6.QtWidgets import (
        QApplication, QAbstractItemView, QCheckBox, QComboBox, QFileDialog,
        QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
        QLineEdit, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit,
        QProgressBar, QPushButton, QScrollArea, QStackedWidget, QTableWidget,
        QTableWidgetItem, QVBoxLayout, QWidget,
    )
except ImportError:
    print("Invariant Center needs Debian's python3-pyside6.qtwidgets package.", file=sys.stderr)
    raise SystemExit(1)

from core import (ACTIONS, application_status, filter_actions, format_bytes,
                  in_live_session, open_on_login, release_info, resolve_action, system_info)
from storage import ScanResult, scan_folder
from controlspane import SoftwarePane, StartupPane, UpdatesPane, ActivityPane, PermissionsPane
from startup import StartupManager
from sessionpane import SessionPane
from sessionkit import atomic_write
from quicklaunch import QuickLauncher
from workspaces import (DEFAULT_WORKSPACES, WORKSPACE_KEYS, decode_workspaces,
                        encode_workspaces, validate_name)

HERE = Path(__file__).resolve().parent
PAGE_KEYS = ("overview", "software", "apps", "workspaces", "startup", "updates", "activity", "storage", "system", "permissions", "appearance", "notes", "about")
PAGE_INDEX = {key: i for i, key in enumerate(PAGE_KEYS)}


def label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


def page(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(30, 26, 30, 26)
    layout.setSpacing(16)
    layout.addWidget(label(title, "title"))
    layout.addWidget(label(subtitle, "muted"))
    return widget, layout


def card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(10)
    return frame, layout


def table(headers: list[str]) -> QTableWidget:
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    if len(headers) > 1:
        widget.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
    widget.verticalHeader().hide()
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setMinimumHeight(190)
    widget.setWordWrap(False)
    return widget


def fill_table(widget: QTableWidget, rows) -> None:
    widget.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            widget.setItem(i, j, item)


class ScanWorker(QThread):
    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, path: Path, include_hidden: bool, parent: QWidget):
        super().__init__(parent)
        self.path = path
        self.include_hidden = include_hidden

    def run(self) -> None:
        try:
            result = scan_folder(self.path, include_hidden=self.include_hidden,
                                 cancelled=self.isInterruptionRequested)
            self.result_ready.emit(result)
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}: {error}")


class Center(QMainWindow):
    def __init__(self, settings: QSettings, preview: bool = False, smoke_test: bool = False) -> None:
        super().__init__()
        self.preferences = settings
        self.request_file = Path(settings.fileName() + ".activate-request")
        self.preview = preview
        self.smoke_test = smoke_test
        self.release = release_info()
        self.worker: ScanWorker | None = None
        self.close_after_scan = False
        self.workspace_error = ""
        try:
            raw = settings.value("workspaces", encode_workspaces(DEFAULT_WORKSPACES), type=str)
            self.workspaces = decode_workspaces(raw)
        except ValueError as error:
            self.workspaces = {k: list(v) for k, v in DEFAULT_WORKSPACES.items()}
            self.workspace_error = f"Saved workspaces could not be loaded: {error} Defaults shown; original settings not overwritten."
        self.setWindowTitle("Invariant Center" + (" — preview" if preview else ""))
        self.setWindowIcon(QIcon.fromTheme("invariant-center", QIcon.fromTheme("preferences-system")))
        self.resize(1140, 790)
        self.setMinimumSize(760, 480)
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(container)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(198)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 30, 18, 18)
        side.setSpacing(15)
        side.addWidget(label("Invariant", "brand"))
        self.navigation = QListWidget()
        self.navigation.addItems(["Home", "Software", "Apps & settings", "Workspaces", "Startup", "Updates", "Activity", "Storage", "System", "App permissions", "Appearance", "Notes", "About"])
        side.addWidget(self.navigation, 1)
        search_button = QPushButton("Search    Ctrl+K")
        search_button.clicked.connect(self.focus_search)
        side.addWidget(search_button)
        side.addWidget(label(self.release["version"], "muted"))
        side.addWidget(label("Preview" if preview else "Developer build", "muted"))
        layout.addWidget(sidebar)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.software_pane = SoftwarePane(self.launch)
        manager = StartupManager(Path(settings.fileName()).parent / "test-config", []) if smoke_test else None
        self.startup_pane = StartupPane(self.launch, manager=manager,
                                       read_only=preview or (os.geteuid() == 0 and not smoke_test))
        self.updates_pane = UpdatesPane(self.launch, self.release["version"])
        self.activity_pane = ActivityPane(self.launch)
        self.permissions_pane = PermissionsPane(self.launch)
        self.control_panes = (self.software_pane, self.startup_pane, self.updates_pane,
                              self.activity_pane, self.permissions_pane)
        for widget in (self.overview_page(), self.software_pane, self.launch_page(), self.workspace_page(),
                       self.startup_pane, self.updates_pane, self.activity_pane,
                       self.storage_page(), self.system_page(), self.permissions_pane, self.appearance_page(),
                       self.session_page(), self.about_page()):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(widget)
            self.pages.addWidget(scroll)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self.search_shortcut.activated.connect(self.focus_search)
        self.launch_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.launch_shortcut.activated.connect(self.open_quick_launcher)
        self.statusBar().showMessage("Preview" if preview else "")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(4000)
        self.refresh()
        self.apply_center_theme(self.theme.currentData(), persist=False)

    def action_button(self, key: str, title: str | None = None) -> QPushButton:
        action = next(a for a in ACTIONS if a.key == key)
        button = QPushButton(title or action.title)
        button.setIcon(QIcon.fromTheme(action.icon))
        button.clicked.connect(lambda _checked=False, target=key: self.launch(target))
        return button

    def jump(self, index: int | str) -> None:
        self.navigation.setCurrentRow(PAGE_INDEX[index] if isinstance(index, str) else index)

    def focus_search(self) -> None:
        self.jump("apps")
        self.search.setFocus()
        self.search.selectAll()

    def overview_page(self) -> QWidget:
        widget, layout = page("Home", "Projects, apps and system controls.")
        layout.addWidget(label("Your tools", "heading"))
        tools = QHBoxLayout()
        for key, title in (("terminal", "Terminal"), ("editor", "Code editor"), ("files", "Files")):
            button = self.action_button(key, title)
            button.setMinimumHeight(58)
            tools.addWidget(button)
        layout.addLayout(tools)
        live = in_live_session()
        if live:
            note, note_layout = card()
            note_layout.addWidget(label("Live session", "heading"))
            note_layout.addWidget(label("Changes are temporary. Save important projects to another drive.", "muted"))
            layout.addWidget(note)
        stats, inner = card()
        inner.addWidget(label("System", "heading"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(18)
        self.metrics: dict[str, QLabel] = {}
        for i, (key, title) in enumerate((("memory", "Memory used"), ("home", "Storage available"),
                                        ("session", "Session"), ("uptime", "Uptime"))):
            metric = QVBoxLayout()
            metric.addWidget(label(title, "muted"))
            self.metrics[key] = label("Reading…", "metric")
            metric.addWidget(self.metrics[key])
            grid.addLayout(metric, i // 2, i % 2)
        inner.addLayout(grid)
        layout.addWidget(stats)
        row = QHBoxLayout()
        for title, target in (("Software", "software"), ("Updates", "updates"), ("Notes", "notes")):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, index=target: self.jump(index))
            row.addWidget(button)
        layout.addLayout(row)
        self.show_on_login = QCheckBox("Open Invariant Center when I sign in")
        self.show_on_login.setChecked(self.preferences.value("showOnLogin", False, type=bool))
        self.show_on_login.setEnabled(not self.preview)
        self.show_on_login.toggled.connect(lambda enabled: self.save_preference("showOnLogin", enabled))
        layout.addWidget(self.show_on_login)
        layout.addStretch()
        return widget

    def launch_page(self) -> QWidget:
        widget, layout = page("Apps & settings", "Find an app or open system settings.")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Try “startup”, “microphone”, “refresh rate”, or “code”…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_cards)
        layout.addWidget(self.search)
        self.catalog = QVBoxLayout()
        self.catalog.setSpacing(10)
        self.action_cards: dict[str, QFrame] = {}
        self.launch_buttons: dict[str, QPushButton] = {}
        for action in ACTIONS:
            box = QFrame()
            box.setObjectName("card")
            row = QHBoxLayout(box)
            row.setContentsMargins(16, 12, 16, 12)
            words = QVBoxLayout()
            words.addWidget(label(action.title, "heading"))
            words.addWidget(label(action.description, "muted"))
            row.addLayout(words, 1)
            button = self.action_button(action.key, "Open")
            button.setMinimumWidth(80)
            self.launch_buttons[action.key] = button
            row.addWidget(button)
            self.action_cards[action.key] = box
            self.catalog.addWidget(box)
        layout.addLayout(self.catalog)
        self.empty_state = label("No matching shortcuts. This search does not index personal files or every installed app.", "muted")
        self.empty_state.hide()
        layout.addWidget(self.empty_state)
        layout.addStretch()
        return widget

    def workspace_page(self) -> QWidget:
        widget, layout = page("Workspaces", "Open a saved group of apps.")
        if self.workspace_error:
            layout.addWidget(label(self.workspace_error, "warning"))
        self.workspace_list = QListWidget()
        self.workspace_list.currentTextChanged.connect(self.show_workspace)
        layout.addWidget(self.workspace_list)
        self.workspace_summary = label("Select a workspace.", "muted")
        layout.addWidget(self.workspace_summary)
        self.workspace_choices: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for i, key in enumerate(WORKSPACE_KEYS):
            action = next(a for a in ACTIONS if a.key == key)
            choice = QCheckBox(action.title)
            grid.addWidget(choice, i // 2, i % 2)
            self.workspace_choices[key] = choice
        layout.addLayout(grid)
        row = QGridLayout()
        for index, (title, function) in enumerate((("New", self.new_workspace), ("Save selection", self.save_workspace),
                                                  ("Remove", self.remove_workspace), ("Open workspace", self.open_workspace))):
            button = QPushButton(title)
            button.clicked.connect(function)
            row.addWidget(button, index // 2, index % 2)
        layout.addLayout(row)
        layout.addWidget(label("Stored only in this user's Center preferences. In a nonpersistent live session, saved workspaces disappear after shutdown. Opening again may open additional windows.", "muted"))
        layout.addStretch()
        self.refresh_workspaces()
        return widget

    def refresh_workspaces(self, selected: str = "") -> None:
        self.workspace_list.clear()
        self.workspace_list.addItems(sorted(self.workspaces))
        rows = min(4, max(2, self.workspace_list.count()))
        self.workspace_list.setFixedHeight(rows * (self.workspace_list.fontMetrics().height() + 24) + 8)
        matches = self.workspace_list.findItems(selected, Qt.MatchFlag.MatchExactly)
        if matches:
            self.workspace_list.setCurrentItem(matches[0])
        elif self.workspace_list.count():
            self.workspace_list.setCurrentRow(0)
        else:
            self.show_workspace("")

    def show_workspace(self, name: str) -> None:
        keys = self.workspaces.get(name, [])
        for key, choice in self.workspace_choices.items():
            choice.setChecked(key in keys)
        self.workspace_summary.setText(f"{name}: {len(keys)} apps. Edit the checkboxes, then save." if name else "Create a workspace to get started.")

    def selected_workspace(self) -> str:
        item = self.workspace_list.currentItem()
        return item.text() if item else ""

    def store_workspaces(self, candidate: dict[str, list[str]], selected: str) -> bool:
        try:
            encoded = encode_workspaces(candidate)
            self.preferences.setValue("workspaces", encoded)
            self.preferences.sync()
            if self.preferences.status() != QSettings.Status.NoError:
                raise OSError("Could not write your workspace preferences.")
            self.workspaces = decode_workspaces(encoded)
            self.refresh_workspaces(selected)
            self.statusBar().showMessage("Workspace preferences saved locally.", 5000)
            return True
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Workspace not saved", str(error))
            return False

    def new_workspace(self) -> None:
        name, accepted = QInputDialog.getText(self, "New workspace", "Name (1–40 characters):")
        if not accepted:
            return
        try:
            name = validate_name(name)
            if name in self.workspaces:
                raise ValueError("That workspace already exists.")
            candidate = dict(self.workspaces)
            candidate[name] = ["terminal"]
            self.store_workspaces(candidate, name)
        except ValueError as error:
            QMessageBox.warning(self, "Unable to create workspace", str(error))

    def save_workspace(self) -> None:
        name = self.selected_workspace()
        if not name:
            return
        candidate = dict(self.workspaces)
        candidate[name] = [k for k, c in self.workspace_choices.items() if c.isChecked()]
        self.store_workspaces(candidate, name)

    def remove_workspace(self) -> None:
        name = self.selected_workspace()
        if not name:
            return
        answer = QMessageBox.question(self, "Remove workspace", "Remove this saved app group? The apps and their files will not be deleted.")
        if answer == QMessageBox.StandardButton.Yes:
            candidate = dict(self.workspaces)
            del candidate[name]
            self.store_workspaces(candidate, "")

    def open_workspace(self) -> None:
        keys = self.workspaces.get(self.selected_workspace(), [])
        failures = []
        started = 0
        for key in keys:
            try:
                self.start_action(key)
                started += 1
            except (OSError, ValueError) as error:
                failures.append(str(error))
        self.statusBar().showMessage(f"Sent {started} launch requests. Unsaved checkbox changes were not used.", 6000)
        if failures:
            QMessageBox.warning(self, "Some apps could not start", "\n".join(failures))

    def storage_page(self) -> QWidget:
        widget, layout = page("Storage", "Choose a folder to see how its space is used.")
        row = QHBoxLayout()
        self.scan_path = QLineEdit(str(Path.home()))
        self.scan_path.setReadOnly(True)
        self.choose_folder = QPushButton("Choose folder")
        self.choose_folder.clicked.connect(self.pick_folder)
        row.addWidget(self.scan_path, 1)
        row.addWidget(self.choose_folder)
        layout.addLayout(row)
        self.include_hidden = QCheckBox("Include hidden files and folders")
        layout.addWidget(self.include_hidden)
        row = QHBoxLayout()
        self.scan_button = QPushButton("Scan folder")
        self.scan_button.clicked.connect(self.begin_scan)
        self.cancel_button = QPushButton("Cancel scan")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_scan)
        row.addWidget(self.scan_button)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.scan_status = label("Ready. Apparent file sizes, not exact allocated disk usage. Up to 100,000 entries; 20-second traversal budget.", "muted")
        layout.addWidget(self.scan_status)
        layout.addWidget(label("Folder breakdown", "heading"))
        self.folder_table = table(["Folder / group", "Apparent size"])
        layout.addWidget(self.folder_table)
        layout.addWidget(label("Largest files", "heading"))
        self.file_table = table(["File, relative to selected folder", "Apparent size"])
        layout.addWidget(self.file_table)
        layout.addWidget(label("Symlinks, duplicate hard links, other-device mount points and unreadable items are skipped. A busy or remote filesystem may delay cancellation; use a local data folder. Results can change during a scan.", "muted"))
        return widget

    def pick_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose a local data folder", self.scan_path.text())
        if chosen:
            self.scan_path.setText(chosen)

    def begin_scan(self) -> None:
        if self.worker is not None:
            return
        self.folder_table.setRowCount(0)
        self.file_table.setRowCount(0)
        self.set_scan_busy(True)
        self.scan_status.setText("Scanning file sizes. You can use other pages while this runs.")
        self.worker = ScanWorker(Path(self.scan_path.text()), self.include_hidden.isChecked(), self)
        self.worker.result_ready.connect(self.display_scan)
        self.worker.failed.connect(self.scan_failed)
        self.worker.finished.connect(self.scan_finished)
        self.worker.start()

    def scan_failed(self, text: str) -> None:
        self.scan_status.setText("Scan failed: " + text)

    def set_scan_busy(self, busy: bool) -> None:
        for widget in (self.scan_button, self.choose_folder, self.include_hidden):
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)

    def cancel_scan(self) -> None:
        if self.worker is not None:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.scan_status.setText("Cancellation requested. Waiting for the current filesystem operation.")

    def display_scan(self, result: ScanResult) -> None:
        status = result.reason or "Traversal completed."
        self.scan_status.setText(f"{status} {format_bytes(result.total_bytes)} across {result.files:,} files; {result.skipped:,} skipped, {result.errors:,} errors. Skipped items are not included in totals.")
        # Limit rendered rows as well as scan work; large reports stay responsive.
        fill_table(self.folder_table, [(p, format_bytes(s)) for p, s in result.groups[:200]])
        fill_table(self.file_table, [(p, format_bytes(s)) for p, s in result.largest])
        if len(result.groups) > 200:
            self.scan_status.setText(self.scan_status.text() + " Showing the 200 largest groups.")

    def scan_finished(self) -> None:
        worker = self.worker
        self.worker = None
        self.set_scan_busy(False)
        if worker is not None:
            worker.deleteLater()
        if self.close_after_scan:
            self.close()

    def system_page(self) -> QWidget:
        widget, layout = page("System", "Device and session information.")
        box, inner = card()
        self.system_fields = {}
        details = QGridLayout()
        details.setColumnStretch(1, 1)
        for index, (key, title) in enumerate((('os', 'Operating system'), ('base', 'Base system'),
                ('cpu', 'Processor'), ('memory', 'Memory'), ('kernel', 'Kernel'), ('session', 'Session'))):
            details.addWidget(label(title, 'muted'), index, 0, Qt.AlignmentFlag.AlignTop)
            value = label('Unavailable')
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                          Qt.TextInteractionFlag.TextSelectableByKeyboard)
            details.addWidget(value, index, 1)
            self.system_fields[key] = value
        inner.addLayout(details)
        layout.addWidget(box)
        self.memory_bar = QProgressBar()
        self.memory_bar.setRange(0, 100)
        layout.addWidget(self.memory_bar)
        self.health_summary = label("Checking launcher availability…", "muted")
        layout.addWidget(self.health_summary)
        self.diagnostics = QPlainTextEdit()
        self.diagnostics.setReadOnly(True)
        self.diagnostics.setMinimumHeight(300)
        disclosure = QPushButton('Show diagnostic report')
        disclosure.setCheckable(True)
        disclosure.toggled.connect(self.diagnostics.setVisible)
        disclosure.toggled.connect(lambda shown: disclosure.setText(
            'Hide diagnostic report' if shown else 'Show diagnostic report'))
        layout.addWidget(disclosure)
        self.diagnostics.hide()
        layout.addWidget(self.diagnostics, 1)
        refresh_button = QPushButton("Refresh diagnostic report")
        refresh_button.clicked.connect(self.refresh_report)
        layout.addWidget(refresh_button)
        button = QPushButton("Copy diagnostic report")
        button.clicked.connect(self.copy_diagnostics)
        layout.addWidget(button)
        layout.addWidget(label("Report includes software versions, CPU model, kernel, memory and launcher availability. It deliberately omits usernames, hostnames, network addresses, serial numbers and storage-scan paths. Review before sharing.", "muted"))
        return widget

    def session_page(self) -> QWidget:
        self.session_pane = SessionPane(self.preferences, self.release["version"], self.reload_session)
        return self.session_pane

    def reload_session(self) -> None:
        self.workspaces = decode_workspaces(self.preferences.value("workspaces", encode_workspaces(DEFAULT_WORKSPACES), type=str))
        self.refresh_workspaces()
        self.theme.blockSignals(True)
        self.theme.setCurrentIndex(1 if self.preferences.value("theme", "dark", type=str) == "light" else 0)
        self.theme.blockSignals(False)
        self.apply_center_theme(self.theme.currentData(), persist=False)
        self.show_on_login.blockSignals(True)
        self.show_on_login.setChecked(self.preferences.value("showOnLogin", False, type=bool))
        self.show_on_login.blockSignals(False)

    def open_quick_launcher(self) -> None:
        launcher = QuickLauncher(self.preferences, self)
        launcher.exec()

    def appearance_page(self) -> QWidget:
        widget, layout = page("Appearance", "Theme, wallpaper and desktop layout.")
        box, inner = card()
        inner.addWidget(label("Center appearance", "heading"))
        self.theme = QComboBox()
        self.theme.addItem("Invariant Dark", "dark")
        self.theme.addItem("Invariant Light", "light")
        saved = self.preferences.value("theme", "dark", type=str)
        self.theme.setCurrentIndex(1 if saved == "light" else 0)
        self.theme.currentIndexChanged.connect(lambda _i: self.apply_center_theme(self.theme.currentData()))
        inner.addWidget(self.theme)
        inner.addWidget(label("Changes this app only. It does not overwrite your desktop theme or panel layout.", "muted"))
        layout.addWidget(box)
        for heading, body, keys in (
            ("Desktop", "Choose a theme, color scheme or wallpaper.", ("appearance", "colors", "wallpaper")),
            ("Startup and notifications", "Choose which apps open at login and send notifications.", ("startup", "notifications")),
            ("Feedback", "Review Plasma's feedback preference.", ("feedback",)),
        ):
            box, inner = card()
            inner.addWidget(label(heading, "heading"))
            inner.addWidget(label(body, "muted"))
            row = QGridLayout()
            for index, key in enumerate(keys):
                if len(keys) == 3:
                    position = (0, 0, 1, 2) if index == 0 else (1, index - 1, 1, 1)
                else:
                    position = (0, index, 1, 2 if len(keys) == 1 else 1)
                row.addWidget(self.action_button(key), *position)
            inner.addLayout(row)
            layout.addWidget(box)
        layout.addStretch()
        return widget

    def about_page(self) -> QWidget:
        widget, layout = page("Invariant OS", f"{self.release['version']} · Software & system controls")
        for heading, body in (
            ("Invariant tools", "Center, Terminal, Quick Launcher, the Invariant languages and native compiler, projects, app groups and desktop integration."),
            ("Base system", "Debian 13, Linux and KDE Plasma. Invariant is an independent derivative. Upstream credits and licenses are available in /usr/share/doc."),
            ("Development status", "This is an alpha. Offline console isolation is available; desktop-wide confinement, recovery and signed Invariant updates are still in development. Installation and hardware validation remain incomplete."),
            ("Privacy", "Center runs locally and has no account or telemetry client. Other bundled apps have their own settings."),
        ):
            box, inner = card()
            inner.addWidget(label(heading, "heading"))
            inner.addWidget(label(body, "muted"))
            layout.addWidget(box)
        layout.addStretch()
        return widget

    def filter_cards(self, query: str) -> None:
        keys = {a.key for a in filter_actions(query)}
        for key, widget in self.action_cards.items():
            widget.setVisible(key in keys)
        self.empty_state.setVisible(not keys)

    def refresh(self) -> None:
        # Fixed local activation tokens let a second launcher reuse this window.
        # This is not a command interface and accepts no paths or arguments.
        try:
            if self.request_file.is_file() and not self.request_file.is_symlink():
                with self.request_file.open("r", encoding="utf-8") as request:
                    token = request.read(32).strip()
                self.request_file.unlink()
                if token == "focus" or token in PAGE_INDEX:
                    if token in PAGE_INDEX:
                        self.jump(token)
                    if self.isMinimized():
                        self.showNormal()
                    self.show()
                    self.raise_()
                    self.activateWindow()
        except (OSError, UnicodeError):
            pass
        data = system_info()
        total, used = data["memory_total_bytes"], data["memory_used_bytes"]
        self.metrics["memory"].setText(f"{format_bytes(used)} / {format_bytes(total)}")
        try:
            free = shutil.disk_usage(Path.home()).free
            self.metrics["home"].setText(format_bytes(free))
        except OSError:
            self.metrics["home"].setText("Unavailable")
        self.metrics["session"].setText("Live / temporary" if data["live_session"] else "Standard session")
        uptime = data["uptime_seconds"]
        self.metrics["uptime"].setText(f"{uptime // 3600}h {(uptime // 60) % 60}m" if uptime is not None else "Unavailable")
        percent = round(100 * used / total) if total and used is not None else 0
        self.memory_bar.setValue(percent)
        self.memory_bar.setFormat(f"{format_bytes(used)} of {format_bytes(total)} (%p%)")
        status = application_status()
        for key, button in self.launch_buttons.items():
            button.setEnabled(status[key])
            button.setToolTip("Executable found; settings module still requires runtime testing." if status[key] else "Required program not installed in this session.")
        self.health_summary.setText(f"{sum(status.values())} of {len(status)} app shortcuts are available.")
        values = {'os': f"Invariant {self.release['version']}", 'base': data['base_system'],
                  'cpu': data['cpu'], 'memory': format_bytes(total),
                  'kernel': f"{data['kernel']} · {data['architecture']}",
                  'session': {'wayland': 'Wayland', 'x11': 'X11'}.get(data['session_type'], 'Unavailable')}
        for key, value in values.items():
            self.system_fields[key].setText(value)
        report = {"invariant": self.release, "preview": self.preview, "system": data, "launch_targets": status}
        self.latest_report = json.dumps(report, indent=2)
        # Do not replace the document while the user is reading/selecting it.
        if not self.diagnostics.toPlainText():
            self.diagnostics.setPlainText(self.latest_report)

    def apply_center_theme(self, name: str, persist: bool = True) -> None:
        name = name if name in ("dark", "light") else "dark"
        path = HERE / ("style-light.qss" if name == "light" else "style.qss")
        QApplication.instance().setStyleSheet(path.read_text(encoding="utf-8"))
        if persist:
            self.save_preference("theme", name)

    def save_preference(self, key: str, value) -> None:
        self.preferences.setValue(key, value)
        self.preferences.sync()
        if self.preferences.status() != QSettings.Status.NoError:
            self.statusBar().showMessage("Unable to save preferences; check free space and file permissions.", 8000)

    def refresh_report(self) -> None:
        self.refresh()
        self.diagnostics.setPlainText(self.latest_report)

    def copy_diagnostics(self) -> None:
        QApplication.clipboard().setText(self.diagnostics.toPlainText())
        self.statusBar().showMessage("Diagnostic report copied locally. Review it before sharing.", 5000)

    @staticmethod
    def start_action(key: str) -> None:
        command = resolve_action(key)
        success, _pid = QProcess.startDetached(command[0], command[1:])
        if not success:
            raise OSError("Could not start " + key)

    def launch(self, key: str) -> None:
        try:
            self.start_action(key)
            self.statusBar().showMessage("Launch request sent. KDE handles settings changes.", 5000)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Unable to launch", str(error))

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            self.close_after_scan = True
            self.cancel_scan()
            event.ignore()
            return
        if self.session_pane.dirty and not self.session_pane.save_notes():
            QMessageBox.warning(self, "Notes are not saved", "Export or shorten the notes, or correct the save error before closing Center.")
            event.ignore()
            return
        for pane in self.control_panes:
            pane.shutdown()
        self.timer.stop()
        self.session_pane.save_timer.stop()
        super().closeEvent(event)


def main() -> int:
    parser = argparse.ArgumentParser(description="Invariant Center")
    parser.add_argument("--first-run", action="store_true")
    parser.add_argument("--page", choices=PAGE_KEYS, help="Open a specific Center page")
    parser.add_argument("--notes", action="store_true", help="Open the notes and session-kit page")
    parser.add_argument("--preview", action="store_true", help="Keep preview preferences separate from the installed Center")
    parser.add_argument("--smoke-test", action="store_true", help="Construct widgets without launching apps or changing desktop settings")
    parser.add_argument("--screenshots", type=Path, help="With --smoke-test, save UI captures for development review")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Invariant Center")
    app.setDesktopFileName("invariant-center")
    app.setOrganizationName("Invariant OS")
    app.setStyle("Fusion")
    temporary = tempfile.TemporaryDirectory(prefix="invariant-ui-test-") if args.smoke_test else None
    if temporary is not None:
        settings = QSettings(str(Path(temporary.name) / "test.ini"), QSettings.Format.IniFormat)
    else:
        settings = QSettings("Invariant OS", "CenterPreview04" if args.preview else "Center")
    if args.first_run:
        preference = settings.value("showOnLogin", False, type=bool) if settings.contains("showOnLogin") else None
        if not open_on_login(preference, settings.value("welcomeSeen", False, type=bool)):
            return 0
    instance_lock = None
    if not args.smoke_test:
        Path(settings.fileName()).parent.mkdir(parents=True, exist_ok=True)
        instance_lock = QLockFile(settings.fileName() + ".center-instance.lock")
        if not instance_lock.tryLock(0):
            try:
                atomic_write(Path(settings.fileName() + ".activate-request"), ("notes" if args.notes else args.page or "focus").encode("ascii"))
                print("Requested the existing Center window. Activation can take a few seconds.")
            except (OSError, ValueError):
                QMessageBox.information(None, "Invariant Center", "Center is already open, or its settings folder is not writable. Use the existing taskbar window.")
            return 0
    window = Center(settings, preview=args.preview, smoke_test=args.smoke_test)
    if args.notes or args.page:
        window.jump("notes" if args.notes else args.page)
    window.show()
    if not args.smoke_test and not args.preview:
        settings.setValue("welcomeSeen", True)
        settings.sync()
    if args.smoke_test:
        app.processEvents()
        assert window.pages.count() == len(PAGE_KEYS)
        assert len(window.control_panes) == 5
        from gui_checks04 import exercise_controls
        exercise_controls(window, Path(temporary.name))
        assert len(window.action_cards) == len(ACTIONS)
        window.search.setText("zzzz_no_matching_app")
        assert all(w.isHidden() for w in window.action_cards.values())
        window.search.setText("microphone")
        assert not window.action_cards["audio"].isHidden()
        window.search.clear()
        assert all(not w.isHidden() for w in window.action_cards.values())
        assert window.workspace_list.count() == 2
        assert window.worker is None
        from sessionkit import read_kit
        window.session_pane.notes.setPlainText("Smoke-test notes: café")
        assert window.session_pane.save_notes()
        kit_path = Path(temporary.name) / "session.json"
        window.session_pane.export_to(kit_path)
        imported = read_kit(kit_path)
        window.session_pane.notes.setPlainText("Changed notes")
        backup = window.session_pane.apply_import(imported)
        assert read_kit(backup)["settings"]["notes"] == "Changed notes"
        assert window.session_pane.notes.toPlainText() == "Smoke-test notes: café"
        window.apply_center_theme("light", persist=False)
        window.apply_center_theme("dark", persist=False)
        if args.screenshots:
            args.screenshots.mkdir(parents=True, exist_ok=True)
            for index, name in enumerate(PAGE_KEYS):
                window.jump(index)
                app.processEvents()
                if not window.grab().save(str(args.screenshots / f"{name}.png")):
                    raise OSError("Unable to save GUI capture")
        window.close()
        app.processEvents()
        if temporary is not None:
            temporary.cleanup()
        print("Invariant Center GUI smoke test passed; no desktop apps were launched.")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
