#!/usr/bin/env python3
"""Verify an installed OS-owned entry guard; never execute it or approve an app."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parents[1]
GUARD = Path('/opt/invariant/libexec/launch-guard')
MANIFEST = Path('/usr/lib/invariant/launch-guard.json')


def check() -> dict:
    for path in (GUARD, MANIFEST):
        for entry in (path, *path.parents):
            info = entry.lstat()
            if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
                raise ValueError(f'Installed launch guard has an unsafe path: {entry}')
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o6000:
            raise ValueError(f'Installed launch guard is not an ordinary file: {path}')
    if stat.S_IMODE(GUARD.stat().st_mode) != 0o755:
        raise ValueError('Installed launch guard must be executable with mode 0755')
    if 'security.capability' in os.listxattr(GUARD):
        raise ValueError('Installed launch guard must not carry file capabilities')
    metadata = json.loads(MANIFEST.read_text())
    if metadata.get('format') != 1 or metadata.get('path') != str(GUARD):
        raise ValueError('Installed launch guard manifest has an unexpected format/path')
    if hashlib.sha256(GUARD.read_bytes()).hexdigest() != metadata.get('sha256'):
        raise ValueError('Installed launch guard does not match its manifest')
    spec = importlib.util.spec_from_file_location('installed_guard_inspector', ROOT / 'scripts/build-launch-guard.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    layout = builder.inspect_guard(GUARD)
    if metadata.get('elf') != layout:
        raise ValueError('Installed launch guard layout does not match its manifest')
    return {'passed': True, 'path': str(GUARD), 'sha256': metadata['sha256'], 'elf': layout}


if __name__ == '__main__':
    print(json.dumps(check(), indent=2))
