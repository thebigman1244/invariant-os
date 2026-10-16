#!/usr/bin/env python3
"""Build the freestanding, unprivileged entry guard; never run it as root."""
import argparse
import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def inspect_guard(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01':
        raise ValueError('Guard is not a little-endian ELF64 binary')
    kind, machine = struct.unpack_from('<HH', data, 16)
    offset = struct.unpack_from('<Q', data, 32)[0]
    entry_size, count = struct.unpack_from('<HH', data, 54)
    if kind != 3 or machine != 62 or entry_size != 56 or not 1 <= count <= 32:
        raise ValueError('Guard must be an x86-64 position-independent executable')
    if offset + entry_size * count > len(data):
        raise ValueError('Truncated guard program headers')
    stack = False
    for index in range(count):
        header, flags = struct.unpack_from('<II', data, offset + index * entry_size)
        if header == 3:
            raise ValueError('Guard must not have a dynamic interpreter')
        if header == 1 and flags & 3 == 3:
            raise ValueError('Guard must not have a writable executable segment')
        if header == 0x6474e551:
            if flags & 1:
                raise ValueError('Guard must not have an executable stack')
            stack = True
    if not stack:
        raise ValueError('Guard needs an explicit non-executable stack header')
    return {'architecture': 'x86-64', 'pie': True, 'interpreter': False, 'executable_stack': False,
            'writable_executable_segments': False, 'size_bytes': len(data)}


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
