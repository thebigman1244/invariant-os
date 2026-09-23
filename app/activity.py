"""Cheap read-only Linux resource sampling; no process commands or personal paths."""
from __future__ import annotations
from dataclasses import dataclass
import os
from pathlib import Path
import shutil


def read(path: Path) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            return stream.read(131072)
    except OSError:
        return ""


def cpu_counters(text: str) -> tuple[int, int] | None:
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == "cpu":
            try:
                values = [int(v) for v in parts[1:9]]  # guest counters already included in user/nice
                if len(values) < 4 or any(v < 0 for v in values):
                    return None
                # iowait is not reliable CPU work; include it with idle as a conventional estimate.
                return sum(values), values[3] + (values[4] if len(values) > 4 else 0)
            except ValueError:
                return None
    return None


def cpu_percent(before: tuple[int, int] | None, after: tuple[int, int] | None) -> float | None:
    if before is None or after is None:
        return None
    total, idle = after[0] - before[0], after[1] - before[1]
    if total <= 0 or idle < 0 or idle > total:
        return None
    return round(100 * (total - idle) / total, 1)


def mem_values(text: str) -> dict[str, int]:
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        try:
            if len(parts) == 2 and parts[1] == "kB" and int(parts[0]) >= 0:
                values[key] = int(parts[0]) * 1024
        except ValueError:
            continue
    return values


def memory_summary(text: str) -> dict:
    m = mem_values(text)
    total = m.get("MemTotal", 0)
    available = m.get("MemAvailable")
    # Do not mislabel MemFree as available: reclaimable page cache matters.
    available = min(total, available) if available is not None and total else None
    used = total - available if available is not None else None
    swap_total, swap_free = m.get("SwapTotal"), m.get("SwapFree")
    return {"memory_total": total or None, "memory_available": available, "memory_used": used,
            "swap_total": swap_total,
            "swap_used": max(0, swap_total - swap_free) if swap_total is not None and swap_free is not None else None}


def filesystem_space(path: Path) -> dict:
    try:
        usage = shutil.disk_usage(path)
        return {"total": usage.total, "used": usage.used, "free": usage.free}
    except OSError:
        return {"total": None, "used": None, "free": None}


@dataclass
class Sampler:
    proc: Path = Path("/proc")
    previous: tuple[int, int] | None = None

    def sample(self, home: Path | None = None) -> dict:
        current = cpu_counters(read(self.proc / "stat"))
        percent = cpu_percent(self.previous, current)
        self.previous = current
        data = memory_summary(read(self.proc / "meminfo"))
        data.update(cpu_percent=percent, logical_cpus=os.cpu_count(),
                    home_filesystem=filesystem_space(home or Path.home()),
                    root_filesystem=filesystem_space(Path("/")),
                    live_session="boot=live" in read(self.proc / "cmdline").split())
        warnings = []
        total, available = data["memory_total"], data["memory_available"]
        if total and available is not None and available < max(256 * 1024**2, total * 0.1):
            warnings.append("Low available memory. Close unused apps before large installs or browser tests.")
        if percent is not None and percent >= 90:
            warnings.append("High CPU usage in this sample. A brief spike does not establish a fault.")
        free = data["home_filesystem"]["free"]
        if free is not None and free < 1024**3:
            warnings.append("Less than 1 GiB free on the home filesystem. In a live session this may be RAM-backed.")
        data["warnings"] = warnings
        return data
