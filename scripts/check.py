#!/usr/bin/env python3
"""Fast source checks. This is not a live-build run or a hardware test."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict-tools", action="store_true", help="Require ShellCheck, desktop-file-validate and PyYAML")
    args = parser.parse_args()
    python_files = sorted(path for base in ("app", "scripts", "tests") for path in (ROOT / base).glob("*.py"))
    for path in python_files:
        source = path.read_bytes()
        if b"\r" in source:
            raise ValueError(f"Use LF line endings: {path.relative_to(ROOT)}")
        compile(source, str(path), "exec")
    print(f"PASS: {len(python_files)} Python source files compile", flush=True)
    metadata = json.loads((ROOT / "release.json").read_text())
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-zA-Z0-9.]+)?", metadata["version"]):
        raise ValueError("Unsupported release version")
    assert metadata["suite"] == "trixie" and metadata["architecture"] == "amd64"

    shell_files = [ROOT / "scripts/build-iso.sh", ROOT / "live/auto/config"]
    shell_files.extend((ROOT / "live/config/hooks/live").glob("*.hook.*"))
    shell_files.extend((ROOT / "packaging/root/usr/bin").iterdir())
    shell_files.extend((ROOT / "packaging/root/usr/lib/invariant").glob("*.sh"))
    for path in shell_files:
        contents = path.read_bytes()
        if b"\r" in contents:
            raise ValueError(f"Use LF line endings: {path.relative_to(ROOT)}")
        program = "bash" if b"bash" in contents.splitlines()[0] else "sh"
        subprocess.run([program, "-n", str(path)], check=True)
    print(f"PASS: {len(shell_files)} shell scripts pass syntax checks", flush=True)

    for tool in ("shellcheck", "desktop-file-validate"):
        if shutil.which(tool) is None:
            if args.strict_tools:
                raise RuntimeError(f"Missing required validator: {tool}")
            print(f"SKIP: {tool} is not installed", flush=True)
            continue
        if tool == "shellcheck":
            subprocess.run([tool, "--severity=warning", *(str(path) for path in shell_files)], check=True)
        else:
            for path in (ROOT / "packaging/root").rglob("*.desktop"):
                subprocess.run([tool, str(path)], check=True)
        print(f"PASS: {tool}", flush=True)

    try:
        import yaml
    except ImportError:
        if args.strict_tools:
            raise RuntimeError("PyYAML is required") from None
        print("SKIP: PyYAML is not installed", flush=True)
    else:
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            data = yaml.safe_load(path.read_text())
            assert "on" in data and "jobs" in data
            assert data["permissions"] == {"contents": "read"}
            assert "pull_request_target" not in data["on"]
            if any(job.get('permissions', {}).get('contents') == 'write' for job in data['jobs'].values()):
                assert set(data['on']) == {'workflow_dispatch'}, 'Write-token jobs must be maintainer-dispatched'
            if path.name == "build-live.yml":
                assert set(data["on"]) == {"workflow_dispatch"}
        print("PASS: workflow YAML and event/permission checks", flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT, env=env, check=True)
    if shutil.which("node"):
        subprocess.run(["node", str(ROOT / "tests/test_desktop_preset.cjs")], check=True)
    else:
        print("SKIP: Node is unavailable; Plasma script mock checks were not run.")
    print("Source checks completed. GUI, image build and boot checks are separate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
