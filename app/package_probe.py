#!/usr/bin/env python3
"""Read local software metadata. No refresh, installation, removal or privileges."""
from __future__ import annotations
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from desktop_entries import display_text, scan_applications

MAX_ROWS = 1000


def cached_candidates(cache) -> dict:
    rows, total = [], 0
    for package in cache:
        if not package.is_installed or not package.is_upgradable or package.candidate is None or package.installed is None:
            continue
        total += 1
        if len(rows) >= MAX_ROWS:
            continue
        origins = sorted({display_text(f"{o.origin or 'unknown'} / {o.archive or 'unknown'} / {o.component or 'unknown'}") for o in package.candidate.origins})
        rows.append({"name": display_text(package.name), "installed": display_text(package.installed.version),
                     "candidate": display_text(package.candidate.version), "source": "; ".join(origins) or "Source not supplied by the cache"})
    rows.sort(key=lambda r: r["name"])
    return {"status": "ok", "scope": "APT cached candidates only; excludes Flatpak and Invariant ISO releases",
            "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "online_checked": False,
            "count": total, "rows": rows, "partial": total > MAX_ROWS,
            "broken_count": cache.broken_count, "dpkg_interrupted": cache.dpkg_journal_dirty}


def updates() -> dict:
    try:
        import apt
    except ImportError:
        return {"status": "unavailable", "error": "python3-apt is unavailable; open Discover. No update status was established."}
    cache = apt.Cache(memonly=True)
    try:
        return cached_candidates(cache)
    finally:
        cache.close()


def flatpak_inventory() -> dict:
    exe = shutil.which("flatpak")
    if not exe:
        return {"status": "unavailable", "error": "Flatpak is not installed. Nothing was added or enabled."}
    rows, remotes, errors = [], [], []
    env = dict(os.environ, LC_ALL="C", FLATPAK_FANCY_OUTPUT="0")
    for scope in ("user", "system"):
        for mode in ("apps", "remotes"):
            args = [exe, "list", "--app", "--columns=application,name,version,origin", "--" + scope] if mode == "apps" else [exe, "remotes", "--columns=name,options", "--" + scope]
            try:
                result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=7, env=env)
                lines = result.stdout.splitlines()
                if len(lines) > MAX_ROWS or len(result.stdout) > 1048576:
                    raise ValueError("Flatpak inventory exceeds display limits")
                for line in lines:
                    parts = [display_text(p) for p in line.split("\t")]
                    if not parts or not parts[0]:
                        continue
                    if mode == "apps":
                        if len(parts) != 4:
                            raise ValueError("Unexpected Flatpak app output")
                        rows.append({"id": parts[0], "name": parts[1], "version": parts[2], "origin": parts[3], "scope": scope})
                    else:
                        remotes.append({"name": parts[0], "options": parts[1] if len(parts) > 1 else "", "scope": scope})
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                errors.append(f"{scope} {mode}: {display_text(str(error))}")
    return {"status": "partial" if errors else "ok", "rows": rows, "remotes": remotes, "errors": errors,
            "scope_note": "Default user and system installations only; custom installations are not enumerated."}


def run_probe(name: str) -> dict:
    if name == "apps":
        return scan_applications()
    if name == "updates":
        return updates()
    if name == "flatpak":
        return flatpak_inventory()
    raise ValueError("Unknown metadata probe")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", choices=("apps", "updates", "flatpak"))
    args = parser.parse_args()
    try:
        result = run_probe(args.probe)
    except Exception as error:
        result = {"status": "error", "error": f"{type(error).__name__}: {display_text(str(error))}"}
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["status"] in ("ok", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
