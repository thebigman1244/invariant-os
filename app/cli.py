#!/usr/bin/env python3
"""Invariant command-line tools; information and dependency checks only."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from core import ACTIONS, application_status, release_info, system_info


def main() -> int:
    parser = argparse.ArgumentParser(prog="invariant", description="Invariant OS tools")
    sub = parser.add_subparsers(dest="command", required=True)
    info = sub.add_parser("info", help="Show release and local system information")
    info.add_argument("--json", action="store_true", help="Emit machine-readable information")
    sub.add_parser("doctor", help="Check that the desktop launch targets are installed")
    sub.add_parser("center", help="Open Invariant Center")
    args = parser.parse_args()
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
    target = Path(__file__).resolve().with_name("center.py")
    os.execv(sys.executable, [sys.executable, str(target)])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"invariant: {error}", file=sys.stderr)
        raise SystemExit(1)
