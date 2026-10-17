"""Read-only system information and a fixed, non-shell application catalog."""
from __future__ import annotations

import json
import math
import os
import platform
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Action:
    key: str
    title: str
    description: str
    category: str
    command: tuple[str, ...]
    icon: str


ACTIONS: tuple[Action, ...] = (
    Action("center", "Invariant Center", "System controls, diagnostics and saved workspaces.", "Invariant", ("invariant-center",), "invariant-center"),
    Action("notes", "Notes", "Write notes and back up Center preferences in a session kit.", "Invariant", ("invariant-center", "--notes"), "accessories-text-editor"),
    Action("terminal", "Invariant Terminal", "Choose a project for a fresh private programming session.", "Develop", ("invariant-terminal",), "utilities-terminal"),
    Action("system-terminal", "System Terminal", "Host terminal for maintenance; accesses your normal account and files.", "System", ("invariant-system-terminal",), "utilities-terminal"),
    Action("konsole", "System terminal (Konsole)", "Host terminal with KDE features and access to your normal files.", "System", ("konsole",), "utilities-terminal"),
    Action("language-guide", "Invariant languages", "Offline language and native compiler guide, including runnable examples.", "Develop", ("kate", "/usr/share/doc/invariant-desktop/LANGUAGES.md"), "help-contents"),
    Action("files", "Files", "Browse files and folders.", "Desktop", ("dolphin",), "system-file-manager"),
    Action("settings", "Settings", "Displays, sound, networking and appearance.", "System", ("systemsettings",), "preferences-system"),
    Action("software", "Software", "Manage packages with KDE Discover.", "System", ("plasma-discover",), "system-software-install"),
    Action("software-installed", "Installed software", "Manage installed applications in KDE Discover.", "System", ("plasma-discover", "--mode", "installed"), "system-software-install"),
    Action("software-updates", "Package updates", "Open Discover for online checks and package update transactions.", "System", ("plasma-discover", "--mode", "update"), "system-software-update"),
    Action("software-sources", "Software sources", "Review available backends and configured repositories in Discover Settings.", "System", ("plasma-discover", "--mode", "sources"), "preferences-system"),
    Action("flatpak-permissions", "Flatpak permissions", "KDE access controls for Flatpak applications, not every Linux program.", "Settings", ("systemsettings", "kcm_flatpak"), "preferences-system-privacy"),
    Action("control-startup", "Startup control center", "Reversible per-user autostart changes, local backups and undo.", "Invariant", ("invariant-center", "--page", "startup"), "system-run"),
    Action("control-activity", "System activity", "CPU, memory, swap and writable filesystem samples.", "Invariant", ("invariant-center", "--page", "activity"), "utilities-system-monitor"),
    Action("control-updates", "Update dashboard", "Read-only local APT cache and access to Discover's online update checks.", "Invariant", ("invariant-center", "--page", "updates"), "system-software-update"),
    Action("control-software", "Software dashboard", "Local desktop-app inventory and software manager access.", "Invariant", ("invariant-center", "--page", "software"), "system-software-install"),
    Action("monitor", "System monitor", "Inspect resource use and running processes.", "System", ("plasma-systemmonitor",), "utilities-system-monitor"),
    Action("browser", "Browser", "Open Firefox ESR.", "Desktop", ("firefox-esr",), "web-browser"),
    Action("browser-recovery", "Browser recovery", "Open Firefox Troubleshoot Mode. Close other Firefox windows first; this does not erase your profile.", "System", ("firefox-esr", "-safe-mode"), "tools-report-bug"),
    Action("archives", "Archives", "Open and extract ZIP files locally with Ark.", "Desktop", ("ark",), "utilities-file-archiver"),
    Action("vm-guide", "VM compatibility guide", "Offline Invariant build notes, limits and graphics settings in Kate.", "System", ("kate", "/usr/share/doc/invariant-desktop/VM-COMPATIBILITY-0.2.1.md"), "help-contents"),
    Action("editor", "Invariant Editor", "Choose a project for private code editing with approved saves.", "Develop", ("invariant-terminal", "--editor"), "accessories-text-editor"),
    Action("system-editor", "System Editor (Kate)", "Edit host files directly for maintenance.", "System", ("kate",), "accessories-text-editor"),
    Action("htop", "Terminal monitor", "Open htop in its own terminal.", "Develop", ("konsole", "-e", "htop"), "utilities-system-monitor"),
    Action("display", "Displays", "Resolution, scaling, refresh rate and monitor arrangement.", "Settings", ("systemsettings", "kcm_kscreen"), "preferences-desktop-display"),
    Action("audio", "Sound", "Speakers, microphone, input, output and volume.", "Settings", ("systemsettings", "kcm_pulseaudio"), "audio-volume-high"),
    Action("network", "Network", "Wi-Fi, wireless and Ethernet connections.", "Settings", ("systemsettings", "kcm_networkmanagement"), "network-wireless"),
    Action("vpn", "VPN connections", "Add or manage WireGuard and OpenVPN connections.", "Settings", ("systemsettings", "kcm_networkmanagement"), "network-vpn"),
    Action("startup", "Startup apps", "Choose which programs start when you log in.", "Settings", ("systemsettings", "kcm_autostart"), "system-run"),
    Action("notifications", "Notifications", "Control interruptions and per-app notifications.", "Settings", ("systemsettings", "kcm_notifications"), "preferences-desktop-notification"),
    Action("appearance", "Desktop appearance", "Choose a global desktop theme and visual style.", "Settings", ("systemsettings", "kcm_lookandfeel"), "preferences-desktop-theme"),
    Action("colors", "Desktop colors", "Light and dark color schemes for KDE applications.", "Settings", ("systemsettings", "kcm_colors"), "preferences-desktop-color"),
    Action("wallpaper", "Wallpaper", "Change your desktop background.", "Settings", ("systemsettings", "kcm_wallpaper"), "preferences-desktop-wallpaper"),
    Action("feedback", "Plasma feedback", "Review KDE Plasma's user-feedback setting. Other apps have their own policies.", "Settings", ("systemsettings", "kcm_feedback"), "preferences-system-privacy"),

)


def release_info() -> dict[str, str]:
    for candidate in (HERE / "release.json", HERE.parent / "release.json"):
        if candidate.is_file():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            required = {"name", "version", "base", "suite", "architecture", "desktop", "channel"}
            if not isinstance(data, dict) or not required.issubset(data):
                raise ValueError("Incomplete Invariant release metadata")
            if any(not isinstance(data[key], str) for key in required):
                raise ValueError("Release metadata must contain text values")
            return data
    raise FileNotFoundError("Invariant release.json is missing")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def parse_os_release(text: str) -> dict[str, str]:
    """Parse os-release as data. Never execute or source its contents."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            result[key.strip()] = " ".join(shlex.split(value, posix=True))
        except ValueError:
            result[key.strip()] = value
    return result


def memory_bytes(text: str) -> tuple[int, int] | None:
    values: dict[str, int] = {}
    for line in text.splitlines():
        name, sep, rest = line.partition(":")
        if not sep:
            continue
        parts = rest.split()
        try:
            if parts and len(parts) > 1 and parts[1] == "kB":
                values[name] = max(0, int(parts[0])) * 1024
        except ValueError:
            continue
    total = values.get("MemTotal", 0)
    if total <= 0:
        return None
    available = values.get("MemAvailable", values.get("MemFree", 0))
    used = min(total, max(0, total - available))
    return total, used


def format_bytes(size: int | None) -> str:
    if size is None:
        return "Unavailable"
    value = float(max(0, size))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return "Unavailable"


def uptime_seconds(text: str) -> int | None:
    try:
        value = float(text.split()[0])
        return int(value) if math.isfinite(value) and value >= 0 else None
    except (ValueError, IndexError, OverflowError):
        return None


def is_live(cmdline: str) -> bool:
    return "boot=live" in cmdline.split()


def in_live_session() -> bool:
    return is_live(read_text(Path("/proc/cmdline")))


def open_on_login(preference: bool | None, welcome_seen: bool) -> bool:
    """Show a new profile's welcome once; explicit user choices always win."""
    return not welcome_seen if preference is None else preference


def filter_actions(query: str) -> tuple[Action, ...]:
    words = query.casefold().split()
    return tuple(action for action in ACTIONS if all(
        word in f"{action.title} {action.description} {action.category}".casefold()
        for word in words
    ))


def resolve_action(key: str) -> list[str]:
    action = next((action for action in ACTIONS if action.key == key), None)
    if action is None:
        raise ValueError(f"Unknown action: {key}")
    executable = shutil.which(action.command[0])
    if not executable:
        raise FileNotFoundError(f"{action.title} needs the program '{action.command[0]}'.")
    if key == "htop" and not shutil.which("htop"):
        raise FileNotFoundError("htop is not installed.")
    return [executable, *action.command[1:]]


def application_status() -> dict[str, bool]:
    status: dict[str, bool] = {}
    for action in ACTIONS:
        try:
            resolve_action(action.key)
            status[action.key] = True
        except FileNotFoundError:
            status[action.key] = False
    return status


def system_info() -> dict[str, Any]:
    """No network calls, disk changes, IP addresses, usernames or serial numbers."""
    release = parse_os_release(read_text(Path("/etc/os-release")))
    memory = memory_bytes(read_text(Path("/proc/meminfo")))
    cpu = "Unavailable"
    for line in read_text(Path("/proc/cpuinfo")).splitlines():
        if line.startswith("model name") and ":" in line:
            cpu = line.split(":", 1)[1].strip()
            break
    return {
        "base_system": release.get("PRETTY_NAME", platform.system()),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "cpu": cpu,
        "logical_processors": os.cpu_count(),
        "memory_total_bytes": memory[0] if memory else None,
        "memory_used_bytes": memory[1] if memory else None,
        "uptime_seconds": uptime_seconds(read_text(Path("/proc/uptime"))),
        "session_type": os.environ.get("XDG_SESSION_TYPE", "unknown"),
        "live_session": in_live_session(),
    }
