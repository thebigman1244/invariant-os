#!/usr/bin/env python3
"""Compile Invariant (.iv) or Invariant Low (.ivl) directly to Linux x86-64 ELF."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from ivsyntax import CompileError, parse
from ivnative import emit_elf


def compile_source(source: str, language: str = 'high') -> bytes:
    return emit_elf(parse(source, language))


def write_executable(destination: Path, binary: bytes) -> None:
    destination = destination.absolute()
    # Publish only a complete binary; failed compilation preserves existing output.
    descriptor, temporary = tempfile.mkstemp(prefix='.ivc-', dir=destination.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(binary)
        os.chmod(temporary, 0o755)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='ivc', description=__doc__)
    parser.add_argument('--version', action='version', version='ivc 0.1 (Linux x86-64 native backend)')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('build', 'check', 'ir', 'run'):
        sub = commands.add_parser(name)
        sub.add_argument('source', type=Path)
        sub.add_argument('--language', choices=('high', 'low'))
        if name == 'build':
            sub.add_argument('-o', '--output', required=True, type=Path)
        if name == 'run':
            sub.add_argument('--timeout', type=float, default=10.0)
    args = parser.parse_args(argv)
    try:
        language = args.language or ('low' if args.source.suffix == '.ivl' else 'high')
        if args.source.stat().st_size > 1024 * 1024:
            raise CompileError('source exceeds the 1 MiB limit')
        program = parse(args.source.read_text(encoding='utf-8'), language)
        if args.command == 'check':
            print(f'{args.source}: valid {language} program')
        elif args.command == 'ir':
            print(json.dumps([{'op': op.name, 'arg': op.arg, 'line': op.line} for op in program.ops], indent=2))
        elif args.command == 'build':
            if args.output.resolve() == args.source.resolve():
                raise CompileError('output must differ from the source file')
            write_executable(args.output, emit_elf(program))
            print(args.output)
        else:
            if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
                raise CompileError('native execution requires Linux x86-64; build/check/ir work on other hosts')
            if not 0 < args.timeout <= 3600:
                raise CompileError('--timeout must be greater than 0 and at most 3600 seconds')
            with tempfile.TemporaryDirectory(prefix='ivc-run-') as temporary:
                output = Path(temporary) / 'program'
                write_executable(output, emit_elf(program))
                process = subprocess.Popen([str(output)], start_new_session=True)
                try:
                    return process.wait(timeout=args.timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    import signal
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    print('ivc: execution timed out or was interrupted', file=sys.stderr)
                    return 124
        return 0
    except (CompileError, OSError, UnicodeError) as error:
        print(f'ivc: {args.source}: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
