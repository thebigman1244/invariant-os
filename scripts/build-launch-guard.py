#!/usr/bin/env python3
"""Build the freestanding, unprivileged entry guard; never run it as root."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from guard_identity import inspect_elf


def inspect_guard(path: Path) -> dict:
    return inspect_elf(path.read_bytes())


def build(output: Path) -> dict:
    if platform.system() != 'Linux' or platform.machine().lower() not in ('x86_64', 'amd64'):
        raise ValueError('Build the guard on Linux x86-64')
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Refusing to overwrite {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='invariant-guard-') as temporary:
        binary = Path(temporary)/'launch-guard'
        subprocess.run(['/usr/bin/cc', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
            '-fPIE', '-ffreestanding', '-fno-stack-protector', '-fno-builtin', '-nostdlib',
            '-nodefaultlibs', '-Wl,-pie,--no-dynamic-linker,-z,noexecstack,-z,relro,-z,now',
            '-Wl,--build-id=none,-e,_start', str(ROOT/'native/launch-guard.c'), '-o', str(binary)], check=True)
        report = inspect_guard(binary)
        # Link may cross filesystems; use an exclusive destination instead of
        # replacing a path that could have appeared while the compiler ran.
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755)
        with os.fdopen(descriptor, 'wb') as target:
            target.write(binary.read_bytes())
        output.chmod(0o755)
        return report


if __name__ == '__main__':
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output), indent=2))
