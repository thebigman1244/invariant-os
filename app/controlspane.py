"""Software and system controls. Privileged package transactions stay in Discover."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QProcess, QTimer, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from activity import Sampler
from core import format_bytes, in_live_session
from startup import StartupManager

HERE = Path(__file__).resolve().parent


def text(value: str, role: str = "muted") -> QLabel:
    label = QLabel(value)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("role", role)
    return label


def grid_table(headers: list[str]) -> QTableWidget:
    result = QTableWidget(0, len(headers))
    result.setHorizontalHeaderLabels(headers)
    result.verticalHeader().hide()
    result.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    result.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    result.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    result.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    result.setMinimumHeight(180)
    result.setWordWrap(False)
    return result


def fill(table: QTableWidget, rows: list) -> None:
    table.setRowCount(len(rows))
    for i, values in enumerate(rows):
        for j, value in enumerate(values):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(str(value))
            table.setItem(i, j, cell)


class ProbeJob(QObject):
    """A cancelable read-only child process; never freeze the GUI on APT metadata."""
    result = Signal(object)

    def __init__(self, kind: str, parent: QObject):
        super().__init__(parent)
        if kind not in ("apps", "updates", "flatpak"):
            raise ValueError("Unknown local metadata probe")
        self.kind, self.output, self.errors, self.done = kind, bytearray(), bytearray(), False
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.errorOccurred.connect(self.process_error)
        self.process.finished.connect(self.finished)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self.fail("Local metadata read timed out. No update state was established."))

    def start(self) -> None:
        self.deadline.start(35000)
        self.process.start(sys.executable, [str(HERE / "package_probe.py"), self.kind])

    def read_output(self) -> None:
        data = bytes(self.process.readAllStandardOutput())
        if len(self.output) + len(data) > 2 * 1024 * 1024:
            self.fail("Metadata output exceeded the limit; no complete result was loaded.")
            return
        self.output.extend(data)

    def read_errors(self) -> None:
        self.errors.extend(bytes(self.process.readAllStandardError())[:max(0, 8192-len(self.errors))])

    def process_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.fail("Unable to start the local metadata reader: " + self.process.errorString())

    def fail(self, message: str) -> None:
        if self.done:
            return
        self.done = True
        self.deadline.stop()
        self.process.kill()
        self.result.emit({"status": "error", "error": message})

    def finished(self, exit_code: int, _status) -> None:
        if self.done:
            return
        self.read_output()
        self.read_errors()
        if self.done:
            return
        self.done = True
        self.deadline.stop()
        try:
            data = json.loads(self.output)
            if not isinstance(data, dict) or data.get("status") not in ("ok", "partial", "error", "unavailable"):
                raise ValueError("Invalid metadata envelope")
            if exit_code != 0 and data.get("status") in ("ok", "partial"):
                raise ValueError("Metadata reader did not finish successfully")
        except (ValueError, UnicodeError):
            data = {"status": "error", "error": f"Metadata reader failed (exit {exit_code}). " + self.errors.decode("utf-8", errors="replace")}
        self.result.emit(data)

    def close(self) -> None:
        self.done = True
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)


class ControlsPage(QWidget):
    def __init__(self, title: str, subtitle: str, launch):
        super().__init__()
        self.launch = launch
        self.job: ProbeJob | None = None
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(30, 26, 30, 26)
        self.layout_box.setSpacing(14)
        self.layout_box.addWidget(text(title, "title"))
        self.layout_box.addWidget(text(subtitle))
        self.status = text("Ready. Nothing has been changed.")

    def actions(self, items: list[tuple[str, str]]) -> None:
        row = QHBoxLayout()
        for title, key in items:
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, k=key: self.launch(k))
            row.addWidget(button)
        self.layout_box.addLayout(row)

    def notice(self, title: str, body: str) -> None:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.addWidget(text(title, "eyebrow"))
        layout.addWidget(text(body))
        self.layout_box.addWidget(frame)

    def begin(self, kind: str, button: QPushButton, callback) -> None:
        if self.job is not None and not self.job.done:
            return
        if self.job is not None:
            self.job.close()
            self.job.deleteLater()
        button.setEnabled(False)
        self.status.setText("Reading local metadata… This does not contact a software repository.")
        self.job = ProbeJob(kind, self)
        def received(data):
            button.setEnabled(True)
            if data.get("status") in ("error", "unavailable"):
                self.status.setText("Unavailable: " + str(data.get("error", "No complete metadata result.")))
                return
            try:
                callback(data)
            except (KeyError, TypeError, ValueError) as error:
                self.status.setText("Incomplete metadata; no reliable result: " + str(error))
        self.job.result.connect(received)
        self.job.start()

    def shutdown(self) -> None:
        if self.job is not None:
            self.job.close()


class SoftwarePane(ControlsPage):
    def __init__(self, launch):
        super().__init__("Software, without terminal guesswork", "Find desktop applications here. Install, remove and search available software in KDE Discover.", launch)
        if in_live_session():
            self.notice("LIVE SESSION", "Installed apps are temporary in this live image unless persistence is separately configured. Large installs can fill the writable overlay; inspect Activity first.")
        else:
            self.notice("SOFTWARE CHANGES", "Applications installed through Discover use this system's configured repositories and storage.")
        self.actions([("Browse / install apps", "software"), ("Manage installed apps", "software-installed")])
        self.layout_box.addWidget(text("Discover handles authorization, progress, failures and dependency changes in its own window. Nothing is installed just by opening this page."))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter installed desktop launchers by name or description…")
        self.filter.textChanged.connect(self.render)
        self.layout_box.addWidget(self.filter)
        self.refresh_button = QPushButton("Read installed desktop launchers")
        self.refresh_button.clicked.connect(self.refresh)
        self.layout_box.addWidget(self.refresh_button)
        self.table = grid_table(["Application", "Launcher type", "Description"])
        self.layout_box.addWidget(self.table)
        self.layout_box.addWidget(self.status)
        self.layout_box.addWidget(text("This inventory reads visible .desktop launchers. It is not a list of every package, a provenance check, or a guarantee that each launcher still works. No Exec field is run."))
        self.rows: list[dict] = []

    def refresh(self) -> None:
        self.rows = []
        self.render()
        self.begin("apps", self.refresh_button, self.loaded)

    def loaded(self, data: dict) -> None:
        self.rows = data["rows"]
        self.render()
        self.status.setText(f"Read {len(self.rows)} desktop launchers. {data['errors']} unreadable or malformed entries. " + ("Scan limit reached; list is partial." if data['partial'] else "Local inventory complete within scan limits."))

    def render(self, *_args) -> None:
        words = self.filter.text().casefold().split()
        rows = [r for r in self.rows if all(w in (r['name'] + ' ' + r['description'] + ' ' + r['kind']).casefold() for w in words)]
        fill(self.table, [(r['name'], r['kind'], r['description']) for r in rows])


class UpdatesPane(ControlsPage):
    def __init__(self, launch, version: str):
        super().__init__("Updates, with an honest status", "Online checking and package transactions belong to Discover. This page can separately inspect the existing local APT cache.", launch)
        self.notice("TWO DIFFERENT UPDATE PATHS", f"Running Invariant {version}. Package updates do not download a new Invariant ISO or merge your GitHub changes. New Invariant builds still use the source-and-ISO workflow.")
        self.actions([("Check / install in Discover", "software-updates"), ("Open software sources", "software-sources")])
        self.layout_box.addWidget(text("Sources opens Discover Settings. Debian sources come from the base image. Flatpak support is included, but no third-party remote is silently added. Discover shows transaction results; Center does not claim to have installed anything."))
        self.refresh_button = QPushButton("Read local APT cache — no online refresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.layout_box.addWidget(self.refresh_button)
        self.table = grid_table(["Package", "Installed", "Cached candidate", "Source label"])
        self.layout_box.addWidget(self.table)
        self.status.setText("Not checked. No current update status has been established.")
        self.layout_box.addWidget(self.status)
        self.layout_box.addWidget(text("Cached candidates can be stale or held back by package policy. This count excludes Flatpak apps, firmware and Invariant releases. An empty list is NOT proof that the system is up to date."))

    def refresh(self) -> None:
        self.table.setRowCount(0)
        self.begin("updates", self.refresh_button, self.loaded)

    def loaded(self, data: dict) -> None:
        fill(self.table, [(r['name'], r['installed'], r['candidate'], r['source']) for r in data['rows']])
        message = f"Cache read at {data['read_at']}. {data['count']} APT candidate(s); no online check performed."
        if data['count'] == 0:
            message += " Check online in Discover before drawing a conclusion."
        if data['partial']:
            message += " Only the first 1,000 rows are shown."
        if data['broken_count']:
            message += f" {data['broken_count']} broken dependency state(s) reported by APT."
        if data['dpkg_interrupted']:
            message += " APT reports interrupted package state. Review the package manager's error before further changes."
        self.status.setText(message)


class PermissionsPane(ControlsPage):
    def __init__(self, launch):
        super().__init__("App permissions, with clear limits", "Inspect installed Flatpak applications and open KDE's Flatpak permission controls.", launch)
        self.notice("NOT A UNIVERSAL PRIVACY SWITCH", "These controls apply to Flatpak applications, not all Debian packages or all browser website permissions. Broad Flatpak permissions can weaken isolation. Portals and already-granted access have their own rules.")
        self.actions([("Open Flatpak permissions", "flatpak-permissions"), ("Manage software sources", "software-sources")])
        self.refresh_button = QPushButton("Read Flatpak apps and configured remotes")
        self.refresh_button.clicked.connect(self.refresh)
        self.layout_box.addWidget(self.refresh_button)
        self.table = grid_table(["Application ID", "Name", "Version", "Remote / scope"])
        self.layout_box.addWidget(self.table)
        self.remotes = text("Remotes have not been inspected. No source has been added by Center.")
        self.layout_box.addWidget(self.remotes)
        self.layout_box.addWidget(self.status)
        self.layout_box.addWidget(text("No Flatpak apps in a fresh image is normal. Add only repositories you trust in Discover. Remote names and launcher labels are not security certifications. Restart affected apps after changing permissions."))

    def refresh(self) -> None:
        self.table.setRowCount(0)
        self.remotes.setText("Reading the default user and system Flatpak installations…")
        self.begin("flatpak", self.refresh_button, self.loaded)

    def loaded(self, data: dict) -> None:
        fill(self.table, [(r['id'], r['name'], r['version'], r['origin'] + ' / ' + r['scope']) for r in data['rows']])
        remote_text = "; ".join(r['name'] + ' (' + r['scope'] + (', ' + r['options'] if r['options'] else '') + ')' for r in data['remotes'])
        self.remotes.setText("Configured remotes: " + (remote_text or ("none in successfully read scopes" if data['errors'] else "none")))
        self.status.setText(f"Read {len(data['rows'])} installed Flatpak app(s). " + data['scope_note'] + (' Partial result: ' + '; '.join(data['errors']) if data['errors'] else ' Nothing changed.'))


class StartupPane(ControlsPage):
    def __init__(self, launch, manager: StartupManager | None = None, read_only: bool = False):
        super().__init__("Choose what starts with your desktop", "Reversible, per-user XDG application autostart controls. No system files or services are changed.", launch)
        self.manager = manager or StartupManager()
        self.read_only = read_only
        self.rows: list[dict] = []
        backup_note = "Backups are local and temporary in this live session." if in_live_session() else "Backups are local; save important ones on another disk."
        self.notice("NEXT LOGIN, NOT RIGHT NOW", "Disabling an entry does not stop a running app or uninstall it. This list does not control restored windows, systemd services, shell startup scripts or every background process. " + backup_note)
        self.actions([("Open KDE startup settings", "startup")])
        row = QHBoxLayout()
        self.refresh_button = QPushButton("Read startup applications")
        self.refresh_button.clicked.connect(self.refresh)
        self.undo_button = QPushButton("Undo latest Center change")
        self.undo_button.clicked.connect(self.undo)
        self.undo_button.setEnabled(False)
        row.addWidget(self.refresh_button)
        row.addWidget(self.undo_button)
        self.layout_box.addLayout(row)
        self.table = grid_table(["Application", "Next-login state", "Configuration"])
        self.table.itemSelectionChanged.connect(self.select)
        self.layout_box.addWidget(self.table)
        self.details = text("Select an application to see its controls. Protected desktop components remain read-only.")
        self.layout_box.addWidget(self.details)
        row = QHBoxLayout()
        self.toggle_button = QPushButton("Select an entry")
        self.toggle_button.clicked.connect(self.toggle)
        self.toggle_button.setEnabled(False)
        self.default_button = QPushButton("Use system default")
        self.default_button.clicked.connect(self.restore_default)
        self.default_button.setEnabled(False)
        row.addWidget(self.toggle_button)
        row.addWidget(self.default_button)
        self.layout_box.addLayout(row)
        self.layout_box.addWidget(self.status)
        self.layout_box.addWidget(text("A backup is written before every change. Undo is available while this Center session stays open and refuses to overwrite later external edits. Session-kit exports do not contain startup files or these backups."))
        if read_only:
            self.status.setText("Preview/root mode: startup edits are disabled. Reads are available.")

    def refresh(self) -> None:
        try:
            result = self.manager.scan()
            self.rows = result['rows']
            fill(self.table, [(r['name'], r['state'], r['source']) for r in self.rows])
            self.status.setText(f"{len(self.rows)} startup entry/entries. " + ('Partial list. ' if result['partial'] else '') + ('Skipped: ' + '; '.join(result['errors'][:4]) if result['errors'] else 'No files changed by this read.'))
            self.select()
        except (OSError, ValueError) as error:
            self.status.setText("Unable to read startup entries: " + str(error))

    def selected(self) -> dict | None:
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def select(self) -> None:
        entry = self.selected()
        allowed = bool(entry) and not self.read_only and not entry['protected']
        self.toggle_button.setEnabled(allowed)
        self.default_button.setEnabled(allowed and entry['source'] == 'Personal override' and entry['has_system_default'])
        self.undo_button.setEnabled(bool(self.manager.changes) and not self.read_only)
        if entry:
            self.toggle_button.setText("Enable next login" if entry['hidden'] else "Disable next login")
            self.details.setText(entry['description'] + '\n' + entry['filename'] + '\n' + (entry['protected'] or entry['condition'] or 'No additional desktop condition was detected.'))
        else:
            self.toggle_button.setText("Select an entry")

    def confirm(self, message: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Change startup preference")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def change(self, hidden: bool | None) -> None:
        entry = self.selected()
        if self.read_only or not entry or entry['protected']:
            return
        operation = "Restore the system default for" if hidden is None else ("Disable" if hidden else "Enable")
        if not self.confirm(f"{operation} {entry['name']} at the next login?\n\nA local backup will be saved first. Other desktop conditions may still affect startup. Nothing will be started or stopped now."):
            return
        try:
            backup = self.manager.modify(entry['filename'], hidden=hidden, expected_hash=entry['fingerprint'])
            self.refresh()
            self.status.setText("Startup preference saved for next login. Backup: " + str(backup))
        except (OSError, ValueError) as error:
            self.status.setText("No successful startup change: " + str(error))
        self.select()

    def toggle(self) -> None:
        entry = self.selected()
        if entry:
            self.change(not entry['hidden'])

    def restore_default(self) -> None:
        self.change(None)

    def undo(self) -> None:
        if self.read_only or not self.manager.changes:
            return
        try:
            self.manager.undo()
            self.refresh()
            self.status.setText("The latest Center startup change was undone. Its backup remains available locally.")
        except (OSError, ValueError) as error:
            self.status.setText("Undo refused: " + str(error))
        self.select()


class ActivityPane(ControlsPage):
    def __init__(self, launch):
        super().__init__("System activity", "Live resource samples from this Linux session. A VM shows its allocated resources, not total Windows-host usage.", launch)
        self.actions([("Detailed process monitor", "monitor")])
        self.pause = QCheckBox("Pause automatic sampling")
        self.pause.toggled.connect(self.set_paused)
        self.layout_box.addWidget(self.pause)
        self.bars: dict[str, QProgressBar] = {}
        grid = QGridLayout()
        for i, (key, title) in enumerate((("cpu", "CPU usage"), ("memory", "Memory in use"), ("swap", "Swap in use"), ("home", "Home filesystem"))):
            frame = QFrame(); frame.setObjectName("card")
            inner = QVBoxLayout(frame)
            inner.addWidget(text(title, "heading"))
            bar = QProgressBar(); bar.setRange(0, 100)
            bar.setFormat("Waiting for sample")
            self.bars[key] = bar
            inner.addWidget(bar)
            grid.addWidget(frame, i // 2, i % 2)
        self.layout_box.addLayout(grid)
        self.extra = text("Sampling runs only while this page is visible.")
        self.layout_box.addWidget(self.extra)
        self.warning = text("No sample yet.")
        self.layout_box.addWidget(self.warning)
        self.layout_box.addWidget(text("CPU is an interval estimate across logical processors. Memory uses MemAvailable, including reclaimable cache. Filesystem free space and free RAM are different measures; home and root may share a RAM-backed live overlay. Do not add their capacities together."))
        self.sampler = Sampler()
        self.clock = QTimer(self)
        self.clock.setInterval(2000)
        self.clock.timeout.connect(self.sample)

    def set_paused(self, paused: bool) -> None:
        self.sampler.previous = None
        if paused:
            self.clock.stop()
            self.extra.setText("Paused. Displayed values are the last sample, not current activity.")
        elif self.isVisible():
            self.sample()
            self.clock.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.pause.isChecked():
            self.sampler.previous = None
            self.sample()
            self.clock.start()

    def hideEvent(self, event) -> None:
        self.clock.stop()
        self.sampler.previous = None
        super().hideEvent(event)

    def sample(self) -> None:
        self.display(self.sampler.sample())

    def display(self, data: dict) -> None:
        percent = data['cpu_percent']
        self.bars['cpu'].setValue(round(percent or 0))
        self.bars['cpu'].setFormat(f"{percent:.1f}%" if percent is not None else "Waiting for second sample")
        for key, used, total in (("memory", data['memory_used'], data['memory_total']), ("swap", data['swap_used'], data['swap_total']), ("home", data['home_filesystem']['used'], data['home_filesystem']['total'])):
            bar = self.bars[key]
            bar.setValue(round(100 * used / total) if total and used is not None else 0)
            bar.setFormat((format_bytes(used) + ' / ' + format_bytes(total)) if total and used is not None else ('No swap configured' if key == 'swap' and total == 0 else 'Unavailable'))
        self.extra.setText(f"{data['logical_cpus'] or '?'} logical CPUs · Available memory: {format_bytes(data['memory_available'])} · Home filesystem free: {format_bytes(data['home_filesystem']['free'])} · Root filesystem free: {format_bytes(data['root_filesystem']['free'])}" + (' · Live session: changes may be temporary.' if data['live_session'] else ''))
        self.warning.setText('\n'.join(data['warnings']) or "No resource-threshold warnings in this sample. This does not certify browser or driver health.")

    def shutdown(self) -> None:
        self.clock.stop()
        super().shutdown()
