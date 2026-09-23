"""Bounded, read-only desktop-entry inspection. Exec fields are NEVER executed."""
from __future__ import annotations
import configparser
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import time

MAX_ENTRY_BYTES = 131072
MAX_ENTRIES = 2000


def xdg_home(variable: str, fallback: str) -> Path:
    value = os.environ.get(variable, "")
    return Path(value) if value and Path(value).is_absolute() else Path.home() / fallback


def xdg_dirs(variable: str, fallback: str) -> list[Path]:
    return list(dict.fromkeys(Path(p) for p in os.environ.get(variable, fallback).split(":") if p and Path(p).is_absolute()))


def display_text(value: str, limit: int = 300) -> str:
    return "".join(c if c.isprintable() else " " for c in str(value))[:limit]


def parse_entry(raw: bytes) -> dict[str, str]:
    if len(raw) > MAX_ENTRY_BYTES or b"\x00" in raw:
        raise ValueError("Oversized or invalid desktop entry")
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    parser.read_string(raw.decode("utf-8"))
    if parser.defaults() or not parser.has_section("Desktop Entry"):
        raise ValueError("Missing Desktop Entry section or unsupported defaults")
    return dict(parser.items("Desktop Entry"))


def read_regular(path: Path, *, allow_link: bool = False) -> bytes:
    # Nonblocking open avoids hanging on a FIFO substituted for a .desktop file.
    flags = os.O_RDONLY | os.O_NONBLOCK
    if not allow_link:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_ENTRY_BYTES:
            raise ValueError("Not a small regular file")
        raw = stream.read(MAX_ENTRY_BYTES + 1)
    if len(raw) > MAX_ENTRY_BYTES:
        raise ValueError("Desktop entry exceeds the read limit")
    return raw


def fingerprint(raw: bytes | None) -> str | None:
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def condition(entry: dict[str, str], desktops: set[str] | None = None) -> str:
    desktops = desktops if desktops is not None else set(os.environ.get("XDG_CURRENT_DESKTOP", "KDE").split(":"))
    only = {v for v in entry.get("OnlyShowIn", "").split(";") if v}
    not_in = {v for v in entry.get("NotShowIn", "").split(";") if v}
    if only and not desktops.intersection(only):
        return "Not for this desktop"
    if desktops.intersection(not_in):
        return "Excluded on this desktop"
    exe = entry.get("TryExec", "")
    if exe and not shutil.which(exe):
        return "Required executable missing"
    if entry.get("X-GNOME-Autostart-enabled", "true").lower() == "false":
        return "Disabled by an additional GNOME setting"
    if entry.get("X-KDE-autostart-condition") or entry.get("AutostartCondition"):
        return "Additional desktop condition applies"
    return ""


def application_dirs() -> list[Path]:
    data = xdg_home("XDG_DATA_HOME", ".local/share")
    paths = [data / "applications", data / "flatpak/exports/share/applications"]
    paths.extend(p / "applications" for p in xdg_dirs("XDG_DATA_DIRS", "/usr/local/share:/usr/share"))
    paths.append(Path("/var/lib/flatpak/exports/share/applications"))
    return list(dict.fromkeys(paths))


def scan_applications(directories: list[Path] | None = None) -> dict:
    """Inventory launcher entries, not all packages or proof of package provenance."""
    directories = application_dirs() if directories is None else directories
    rows, seen, errors = [], set(), 0
    started = time.monotonic()
    partial = False
    for directory in directories:
        if not directory.is_dir():
            continue
        for root, dirs, names in os.walk(directory, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(root) / d).is_symlink())
            for name in sorted(names):
                if not name.endswith(".desktop"):
                    continue
                if len(seen) >= MAX_ENTRIES or time.monotonic() - started > 3:
                    partial = True
                    break
                path = Path(root) / name
                desktop_id = str(path.relative_to(directory)).replace(os.sep, "-")
                if desktop_id in seen:
                    continue
                seen.add(desktop_id)  # a hidden/unreadable override still masks a lower file
                try:
                    entry = parse_entry(read_regular(path, allow_link=True))
                    if entry.get("Type") != "Application" or entry.get("Hidden", "false").lower() == "true" or entry.get("NoDisplay", "false").lower() == "true" or condition(entry):
                        continue
                    if not entry.get("Name"):
                        continue
                    origin = "Flatpak launcher" if entry.get("X-Flatpak") else "Desktop launcher"
                    rows.append({"id": display_text(desktop_id), "name": display_text(entry["Name"]),
                                 "description": display_text(entry.get("Comment", "")), "kind": origin})
                except (OSError, ValueError, configparser.Error, UnicodeError):
                    errors += 1
            if partial:
                break
        if partial:
            break
    rows.sort(key=lambda r: (r["name"].casefold(), r["id"]))
    return {"status": "ok", "rows": rows, "partial": partial, "errors": errors}


def set_hidden(raw: bytes, hidden: bool) -> bytes:
    """Change only Hidden in the main group; preserve comments, Exec and action groups."""
    parse_entry(raw)
    lines = raw.decode("utf-8").splitlines()
    result, inside, found, inserted = [], False, False, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if inside and not found:
                result.append("Hidden=" + str(hidden).lower())
                inserted = True
            inside = stripped == "[Desktop Entry]"
        if inside and re.match(r"^Hidden\s*=", stripped):
            result.append("Hidden=" + str(hidden).lower())
            found = True
        else:
            result.append(line)
    if inside and not found and not inserted:
        result.append("Hidden=" + str(hidden).lower())
    updated = ("\n".join(result) + "\n").encode("utf-8")
    if parse_entry(updated).get("Hidden") != str(hidden).lower():
        raise ValueError("Could not safely change Hidden")
    return updated
