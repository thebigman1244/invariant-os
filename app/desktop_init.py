"""Apply a one-time, non-root Plasma preset only to a fresh Invariant profile."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import time
from datetime import datetime, timezone

DATA = Path("/usr/share/invariant")


def config_home() -> Path:
    configured = os.environ.get("XDG_CONFIG_HOME", "")
    return Path(configured) if configured and Path(configured).is_absolute() else Path.home() / ".config"


def apply_preset(config: Path, data: Path = DATA, attempts: int = 5) -> bool:
    marker = config / "invariant/desktop-preset.pending"
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != "0.3":
        return False
    executable = shutil.which("qdbus6") or shutil.which("qdbus-qt6")
    if not executable and Path("/usr/lib/qt6/bin/qdbus").is_file():
        executable = "/usr/lib/qt6/bin/qdbus"
    if not executable:
        return False
    script = (data / "desktop-preset.js").read_text(encoding="utf-8")
    # Back up existing first-login Plasma configuration before touching it.
    backups = config / "invariant/first-login-backup"
    backups.mkdir(parents=True, exist_ok=True)
    for name in ("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc"):
        source = config / name
        target = backups / name
        if source.is_file() and not target.exists():
            shutil.copyfile(source, target)
    for attempt in range(attempts):
        try:
            result = subprocess.run([executable, "org.kde.plasmashell", "/PlasmaShell",
                                     "org.kde.PlasmaShell.evaluateScript", script],
                                    capture_output=True, text=True, timeout=8, check=False)
            if result.returncode == 0 and "INVARIANT_PRESET_OK" in result.stdout:
                marker.unlink()
                (config / "invariant/desktop-preset.applied").write_text(datetime.now(timezone.utc).isoformat() + "\n", encoding="utf-8")
                return True
        except (OSError, subprocess.TimeoutExpired):
            pass
        if attempt + 1 < attempts:
            time.sleep(2)
    return False


def main() -> int:
    # Never apply during image construction or outside the user's Plasma session.
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", ""):
        return 0
    try:
        applied = apply_preset(config_home())
        print("Invariant desktop preset applied." if applied else "Invariant preset skipped or Plasma not ready; login continues normally.")
    except (OSError, ValueError) as error:
        print("Invariant preset skipped:", error)
    return 0  # Optional branding must never block login.


if __name__ == "__main__":
    raise SystemExit(main())
