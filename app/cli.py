#!/usr/bin/env python3
"""Invariant desktop tools, read-only diagnostics and isolated program execution."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from storage import scan_folder
from core import ACTIONS, application_status, release_info, system_info


def main() -> int:
    parser = argparse.ArgumentParser(prog="invariant", description="Invariant OS tools")
    sub = parser.add_subparsers(dest="command", required=True)
    info = sub.add_parser("info", help="Show release and local system information")
    info.add_argument("--json", action="store_true", help="Emit machine-readable information")
    sub.add_parser("doctor", help="Check that the desktop launch targets are installed")
    sub.add_parser("center", help="Open Invariant Center")
    sub.add_parser("notes", help="Open Center notes and session-kit export/import")
    sub.add_parser("launch", help="Open Invariant Quick Launcher")
    sub.add_parser("terminal", help="Open Invariant Terminal")
    isolated = sub.add_parser("sandbox", help="Run one console program in a fresh offline instance")
    isolated.add_argument("--timeout", type=float, default=10)
    isolated.add_argument("program", type=Path)
    isolated.add_argument("arguments", nargs=argparse.REMAINDER)
    for name in ("software", "startup", "updates", "activity", "permissions"):
        sub.add_parser(name, help="Open Center " + name + " controls")
    storage = sub.add_parser("storage", help="Read-only scan of one data folder")
    storage.add_argument("folder", nargs="?", type=Path, default=Path.home())
    storage.add_argument("--include-hidden", action="store_true")
    storage.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command == "sandbox":
        from sandbox import run_isolated
        arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
        return run_isolated(args.program, arguments, args.timeout).returncode
    if args.command == "storage":
        report = scan_folder(args.folder, include_hidden=args.include_hidden)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            from core import format_bytes
            print(f"{report.path}: {format_bytes(report.total_bytes)} apparent size")
            for name, size in report.groups[:25]:
                print(f"{format_bytes(size):>12}  {name}")
            print(f"{report.files} files; {report.skipped} skipped; {report.errors} errors.")
            print(report.reason or "Traversal completed within limits.")
            print("Hidden files excluded unless requested. No files were changed.")
        return 2 if report.partial or report.errors else 0
    if args.command == "info":
        data = {"release": release_info(), "system": system_info()}
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            print(f"{data['release']['name']} {data['release']['version']}")
            print(f"Channel: {data['release']['channel']}")
            for key, value in data["system"].items():
                print(f"{key.replace('_', ' ').capitalize()}: {value}")
        return 0
    if args.command == "doctor":
        status = application_status()
        for action in ACTIONS:
            print(f"{'OK     ' if status[action.key] else 'MISSING'}  {action.title}: {' '.join(action.command)}")
        print("This checks installed commands, not bootability or driver compatibility.")
        return 0 if all(status.values()) else 1
    if args.command == "terminal":
        os.execv('/usr/bin/invariant-terminal', ['invariant-terminal'])
        return 0
    target = Path(__file__).resolve().with_name({"launch": "quicklaunch.py"}.get(args.command, "center.py"))
    extra = ["--notes"] if args.command == "notes" else []
    if args.command in ("software", "startup", "updates", "activity", "permissions"):
        extra = ["--page", args.command]
    os.execv(sys.executable, [sys.executable, str(target), *extra])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"invariant: {error}", file=sys.stderr)
        raise SystemExit(1)
