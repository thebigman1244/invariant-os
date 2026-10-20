#!/usr/bin/env python3
"""Compile Invariant (.iv) or Invariant Low (.ivl) directly to Linux x86-64 ELF."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile

from ivsyntax import CompileError, parse
from ivnative import emit_elf
from ivfiles import publish_file
from ivproject import ProjectError, create_project, find_project, load_project
from sandbox import SandboxError, run_isolated


def compile_source(source: str, language: str = 'high') -> bytes:
    return emit_elf(parse(source, language))


def read_source(source: Path) -> str:
    # A nonblocking open lets us reject a FIFO before waiting for a writer.
    flags = os.O_RDONLY | getattr(os,'O_NONBLOCK',0) | getattr(os,'O_CLOEXEC',0) | getattr(os,'O_BINARY',0)
    descriptor = os.open(source, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise CompileError('source must be a regular file')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            # Bound the actual read, including a file that grows after opening.
            data = stream.read(1024*1024+1)
    finally:
        os.close(descriptor)
    if len(data) > 1024*1024:
        raise CompileError('source exceeds the 1 MiB limit')
    return data.decode('utf-8')


def write_executable(destination: Path, binary: bytes) -> None:
    publish_file(destination,binary)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='ivc', description=__doc__)
    parser.add_argument('--version', action='version', version='ivc 0.4 (Linux x86-64 static PIE; function ABI 1)')
    commands = parser.add_subparsers(dest='command', required=True)
    new = commands.add_parser('new', help='Create a new high- or low-level project')
    new.add_argument('directory', type=Path)
    new.add_argument('--language', choices=('high', 'low'), default='high')
    new.add_argument('--name', help='Executable name; defaults to the folder name with spaces replaced by -')
    for name in ('build', 'check', 'ir', 'run'):
        sub = commands.add_parser(name)
        sub.add_argument('source', nargs='?', type=Path, help='Source file or project folder; defaults to the nearest invariant.toml')
        sub.add_argument('--language', choices=('high', 'low'))
        if name == 'build':
            sub.add_argument('-o', '--output', type=Path, help='Required for individual files; projects default to build/NAME')
        if name == 'run':
            sub.add_argument('--timeout', type=float, default=10.0)
            sub.add_argument('--isolated', action='store_true', help='Use a fresh offline Linux sandbox; no host execution fallback')
    args = parser.parse_args(argv)
    context = getattr(args, 'source', None) or getattr(args, 'directory', None) or Path.cwd()
    try:
        if args.command == 'new':
            project = create_project(args.directory, args.language, args.name)
            print(f'Created {project.language} project {project.name} in {project.root}')
            print('Next: cd into the project, then ivc check, ivc build or ivc run')
            return 0
        project = None
        if args.source is None:
            project = find_project(Path.cwd())
        elif args.source.is_dir():
            project = load_project(args.source)
        source = project.source if project else args.source
        context = source
        if project and args.language and args.language != project.language:
            raise ProjectError('--language conflicts with the project manifest')
        language = args.language or (project.language if project else ('low' if source.suffix == '.ivl' else 'high'))
        program = parse(project.read_source() if project else read_source(source), language)
        if args.command == 'check':
            print(f'{source}: valid {language} program')
        elif args.command == 'ir':
            def operations(ops):
                return [{'op': op.name, 'arg': op.arg, 'line': op.line} for op in ops]
            print(json.dumps({'format': 1, 'function_abi': 1, 'entry': operations(program.ops),
                'functions': {name: {'arity': function.arity, 'locals': function.variables,
                    'stack_arguments': function.stack_arguments, 'ops': operations(function.ops)}
                    for name, function in program.functions.items()}}, indent=2))
        elif args.command == 'build':
            output = args.output or (project.output_path() if project else None)
            if output is None:
                raise CompileError('building a source file requires -o OUTPUT; projects have a default output')
            try:
                resolved_output=output.resolve()
                protected_source=source if project else source.resolve()
            except RuntimeError as error:raise CompileError('input or output contains a link loop') from error
            if resolved_output == protected_source or (project and resolved_output in (project.manifest,project.root/'invariant.toml')):
                raise CompileError('output must differ from the source file and project manifest')
            binary = emit_elf(program)
            if project and args.output is None:
                output=project.publish(binary)
            else:write_executable(output, binary)
            print(output)
        else:
            if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
                raise CompileError('native execution requires Linux x86-64; build/check/ir work on other hosts')
            if not 0 < args.timeout <= 3600:
                raise CompileError('--timeout must be greater than 0 and at most 3600 seconds')
            with tempfile.TemporaryDirectory(prefix='ivc-run-') as temporary:
                binary = emit_elf(program)
                if project:
                    project.publish(binary)
                # Execution uses this invocation's private build, independent of
                # later changes to the retained project output pathname.
                output = Path(temporary) / 'program'
                write_executable(output, binary)
                if args.isolated:
                    return run_isolated(output, timeout=args.timeout).returncode
                process = subprocess.Popen([str(output)], cwd=project.root if project else None, start_new_session=True)
                try:
                    return process.wait(timeout=args.timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    import signal
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    print('ivc: execution timed out or was interrupted', file=sys.stderr)
                    return 124
        return 0
    except (CompileError, ProjectError, SandboxError, OSError, UnicodeError) as error:
        print(f'ivc: {context}: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
