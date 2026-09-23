"""Per-user XDG autostart overrides with backup, conflict checks and session undo.

Never edits /etc, starts an entry, or manipulates systemd services. Restored
applications and non-XDG startup mechanisms remain managed by the desktop.
"""
from __future__ import annotations
import base64
import configparser
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import uuid
import json

from desktop_entries import (condition, display_text, fingerprint, parse_entry,
                             read_regular, set_hidden, xdg_dirs, xdg_home)

# Keep essential desktop components out of this simple app-startup editor.
PROTECTED = {
    "invariant-center.desktop": "Use the open-on-login switch on Overview.",
    "invariant-desktop-init.desktop": "Invariant's first-login desktop setup.",
    "polkit-kde-authentication-agent-1.desktop": "Desktop authentication agent.",
    "org.kde.polkit-kde-authentication-agent-1.desktop": "Desktop authentication agent.",
    "org.kde.powerdevil.desktop": "Desktop power-management component.",
    "org.kde.plasmashell.desktop": "Desktop shell component.",
}


def valid_name(name: str) -> str:
    if not isinstance(name, str) or not name.endswith(".desktop") or name.startswith(".") or len(name.encode("utf-8")) > 255 or any(c in name for c in ("/", "\\", "\x00", "\n", "\r")):
        raise ValueError("Invalid autostart filename")
    return name


def guard_parent(path: Path, root: Path) -> None:
    if not root.is_absolute() or not path.is_relative_to(root):
        raise ValueError("Not inside the configured user directory")
    if root.is_symlink():
        raise ValueError("Linked config directories are read-only here; use KDE's editor.")
    part = root
    for name in path.relative_to(root).parts[:-1]:
        part = part / name
        if part.is_symlink():
            raise ValueError("Refusing to write through a linked directory")
        if part.exists() and not part.is_dir():
            raise ValueError("A configuration parent is not a directory")
    if path.is_symlink():
        raise ValueError("Linked entries are read-only here; use KDE's editor.")


def replace_file(path: Path, data: bytes, root: Path) -> None:
    guard_parent(path, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".invariant-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        guard_parent(path, root)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@dataclass(frozen=True)
class Change:
    filename: str
    before: bytes | None
    after_hash: str | None
    backup: Path


class StartupManager:
    def __init__(self, config_home: Path | None = None, system_dirs: list[Path] | None = None):
        self.home = config_home or xdg_home("XDG_CONFIG_HOME", ".config")
        self.system_dirs = system_dirs if system_dirs is not None else xdg_dirs("XDG_CONFIG_DIRS", "/etc/xdg")
        self.changes: list[Change] = []

    def own(self, name: str) -> Path:
        return self.home / "autostart" / valid_name(name)

    def sources(self, name: str) -> list[Path]:
        return [self.own(name), *(p / "autostart" / valid_name(name) for p in self.system_dirs)]

    def effective(self, name: str) -> tuple[Path, bytes]:
        for path in self.sources(name):
            if path.exists() or path.is_symlink():
                # No fallback if a higher-priority file is invalid or unreadable.
                return path, read_regular(path)
        raise FileNotFoundError("The selected startup entry no longer exists")

    def scan(self) -> dict:
        rows, names, errors = [], set(), []
        partial = False
        for base in [self.home, *self.system_dirs]:
            directory = base / "autostart"
            if not directory.exists():
                continue
            try:
                for path in sorted(directory.iterdir()):
                    if not path.name.endswith(".desktop") or path.name in names:
                        continue
                    if len(names) >= 1000:
                        partial = True
                        break
                    names.add(path.name)
                    try:
                        valid_name(path.name)
                        raw = read_regular(path)
                        entry = parse_entry(raw)
                        if entry.get("Type") != "Application":
                            continue
                        blocked = PROTECTED.get(path.name, "")
                        if entry.get("X-systemd-skip", "false").lower() == "true":
                            blocked = blocked or "Marked to skip systemd autostart; use the desktop's tools."
                        additional = condition(entry)
                        hidden = entry.get("Hidden", "false").lower() == "true"
                        rows.append({"filename": path.name, "name": display_text(entry.get("Name", path.stem)),
                                     "description": display_text(entry.get("Comment", "")),
                                     "source": "Personal override" if base == self.home else "System default",
                                     "hidden": hidden, "condition": additional, "protected": blocked,
                                     "fingerprint": fingerprint(raw), "has_system_default": any((p / "autostart" / path.name).is_file() for p in self.system_dirs),
                                     "state": "Disabled" if hidden else (additional or "Enabled for next login")})
                    except (OSError, ValueError, UnicodeError, configparser.Error) as error:
                        errors.append(f"{display_text(path.name)}: {display_text(str(error))}")
                if partial:
                    break
            except OSError as error:
                errors.append(f"Autostart folder unavailable: {display_text(str(error))}")
        rows.sort(key=lambda r: (r["name"].casefold(), r["filename"]))
        return {"rows": rows, "errors": errors, "partial": partial}

    def modify(self, filename: str, *, hidden: bool | None, expected_hash: str) -> Path:
        """hidden=None restores an inherited default by removing a personal override."""
        valid_name(filename)
        if filename in PROTECTED:
            raise ValueError(PROTECTED[filename])
        effective_path, raw = self.effective(filename)
        if fingerprint(raw) != expected_hash:
            raise ValueError("This entry changed since the list was loaded. Refresh before editing.")
        entry = parse_entry(raw)
        if entry.get("Type") != "Application":
            raise ValueError("Only application autostart entries are supported")
        if entry.get("X-systemd-skip", "false").lower() == "true":
            raise ValueError("Use the desktop's tools for this entry")
        target = self.own(filename)
        guard_parent(target, self.home)
        before = read_regular(target) if target.exists() else None
        if hidden is None:
            if before is None or not any((p / "autostart" / filename).is_file() for p in self.system_dirs):
                raise ValueError("No personal override with a system default to restore")
            after = None
        else:
            if not isinstance(hidden, bool):
                raise ValueError("Hidden must be a boolean")
            after = set_hidden(raw, hidden)
        now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = self.home / "invariant/autostart-backups" / (now + "-" + uuid.uuid4().hex + ".json")
        payload = {"format": "invariant-autostart-backup", "version": 1, "filename": filename,
                   "personal_before_base64": base64.b64encode(before).decode("ascii") if before is not None else None,
                   "after_sha256": fingerprint(after)}
        replace_file(backup, json.dumps(payload, indent=2).encode("utf-8") + b"\n", self.home)
        # Recheck after writing the backup, before touching the selected file.
        current = read_regular(target) if target.exists() else None
        if fingerprint(current) != fingerprint(before) or fingerprint(self.effective(filename)[1]) != expected_hash:
            raise ValueError("Entry changed during the operation. No startup file was changed.")
        if after is None:
            guard_parent(target, self.home)
            target.unlink()
        else:
            replace_file(target, after, self.home)
        self.changes.append(Change(filename, before, fingerprint(after), backup))
        return backup

    def undo(self) -> Path:
        if not self.changes:
            raise ValueError("No startup change to undo in this Center session")
        change = self.changes[-1]
        target = self.own(change.filename)
        guard_parent(target, self.home)
        current = read_regular(target) if target.exists() else None
        if fingerprint(current) != change.after_hash:
            raise ValueError("Entry changed outside Center. Refusing to overwrite it with an undo.")
        if change.before is None:
            if target.exists():
                target.unlink()
        else:
            replace_file(target, change.before, self.home)
        self.changes.pop()
        return change.backup
