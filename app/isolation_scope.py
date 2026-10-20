"""Verified cgroup-v2 budgets and synchronous lifetime for one console instance.

The unprivileged systemd user manager creates the scope. A trusted bootstrap
checks the *kernel's* limits before it execs bubblewrap. The app never receives
the manager socket, attestation pipe or cgroup filesystem.
"""
from __future__ import annotations

from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path, PurePosixPath
import re
import selectors
import signal
import stat
import subprocess
import sys
import time
import uuid

SYSTEMD_RUN = Path('/usr/bin/systemd-run')
SYSTEMCTL = Path('/usr/bin/systemctl')
CGROUP_ROOT = Path('/sys/fs/cgroup')
UNIT_PATTERN = re.compile(r'invariant-app-[0-9a-f]{32}\.scope\Z')
APP_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
CAPTURE_BYTES = 4 * 1024 * 1024


class ScopeError(ValueError):
    pass


class _OutputLimit(Exception):
    pass


class _CapturedPipes:
    """Bound the trusted parent's buffers, independently of child memory limits."""
    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.selector = selectors.DefaultSelector()
        self.buffers = [bytearray(), bytearray()]
        self.total = 0
        try:
            for index, stream in enumerate((process.stdout, process.stderr)):
                os.set_blocking(stream.fileno(), False)
                self.selector.register(stream, selectors.EVENT_READ, index)
        except BaseException:
            self.close()
            raise

    def pump(self, timeout: float, enforce_limit: bool = True) -> None:
        deadline = time.monotonic()+timeout
        while self.selector.get_map():
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(self.process.args, timeout)
            for key, _ in self.selector.select(min(remaining, .1)):
                try:
                    data = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not data:
                    self.selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                room = CAPTURE_BYTES-self.total
                piece = data[:room]
                self.buffers[key.data].extend(piece)
                self.total += len(piece)
                if enforce_limit and len(data) > room:
                    raise _OutputLimit()
        self.process.wait(timeout=max(.001, deadline-time.monotonic()))

    def output(self) -> tuple[bytes, bytes]:
        return bytes(self.buffers[0]), bytes(self.buffers[1])

    def close(self) -> None:
        self.selector.close()
        for stream in (self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()


@dataclass(frozen=True)
class ScopeBudget:
    memory: int = 1024 * 1024 * 1024
    tasks: int = 64
    cpu_percent: int = 200

    def __post_init__(self):
        if (type(self.memory) is not int or not 32 * 1024 * 1024 <= self.memory <= 1024 * 1024 * 1024
                or type(self.tasks) is not int or not 8 <= self.tasks <= 64
                or type(self.cpu_percent) is not int or not 1 <= self.cpu_percent <= 200):
            raise ScopeError('invalid instance resource budget')


DEFAULT_BUDGET = ScopeBudget()


def manager_environment() -> dict[str, str]:
    """Use only the caller's real local session, never caller-supplied bus URLs."""
    if not SYSTEMD_RUN.is_file() or not SYSTEMCTL.is_file():
        raise ScopeError('systemd user scopes are required; the program was not started')
    runtime = Path('/run/user') / str(os.getuid())
    try:
        info = runtime.lstat()
        bus = (runtime / 'bus').lstat()
    except OSError as error:
        raise ScopeError('a local user session is required for instance resource limits') from error
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
            or not stat.S_ISSOCK(bus.st_mode) or bus.st_uid != os.getuid()):
        raise ScopeError('the local user session is not safe for instance resource limits')
    return dict(APP_ENV, XDG_RUNTIME_DIR=str(runtime),
                DBUS_SESSION_BUS_ADDRESS=f'unix:path={runtime}/bus')


def group_path(relative: str, unit: str) -> Path:
    path = PurePosixPath(relative)
    if (not UNIT_PATTERN.fullmatch(unit) or not path.is_absolute()
            or '..' in path.parts or path.name != unit):
        raise ScopeError('invalid instance cgroup path')
    result = CGROUP_ROOT.joinpath(*path.parts[1:])
    if not result.resolve().is_relative_to(CGROUP_ROOT.resolve()):
        raise ScopeError('instance cgroup escaped the unified hierarchy')
    return result


def verify_budget(unit: str, budget: ScopeBudget) -> str:
    entries = [line[3:] for line in Path('/proc/self/cgroup').read_text().splitlines()
               if line.startswith('0::')]
    if len(entries) != 1:
        raise ScopeError('a unified cgroup-v2 hierarchy is required')
    group = group_path(entries[0], unit)
    verify_kernel_budget(group, budget)
    return entries[0]


def verify_kernel_budget(group: Path, budget: ScopeBudget) -> None:
    """Read the actual kernel controls after the caller validates group identity."""
    expected = {'memory.max': budget.memory, 'memory.swap.max': 0,
                'pids.max': budget.tasks, 'memory.oom.group': 1}
    for name, limit in expected.items():
        if (group / name).read_text().strip() != str(limit):
            raise ScopeError(f'kernel instance limit was not enforced: {name}')
    quota, period = (group / 'cpu.max').read_text().split()
    if quota == 'max' or int(period) <= 0 or int(quota) * 100 != int(period) * budget.cpu_percent:
        raise ScopeError('kernel instance CPU limit was not enforced')


def bootstrap(arguments: list[str]) -> None:
    unit, memory, tasks, cpu, descriptor, *command = arguments
    budget = ScopeBudget(int(memory), int(tasks), int(cpu))
    if not command:
        raise ScopeError('missing instance command')
    relative = verify_budget(unit, budget)
    descriptor = int(descriptor)
    # This private pipe is closed before executing any app-controlled code.
    # Its single small record cannot fill the pipe or be forged by the app.
    record = (json.dumps({'group': relative}) + '\n').encode('ascii')
    if len(record) > 4096 or os.write(descriptor, record) != len(record):
        raise ScopeError('could not attest instance resource limits')
    os.close(descriptor)
    os.execve(command[0], command, APP_ENV)


def control(environment: dict, *arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([str(SYSTEMCTL), '--user', *arguments], env=environment,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired as error:
        raise ScopeError('the local instance manager did not respond') from error


def populated(group: Path) -> bool:
    try:
        events = dict(line.split() for line in (group / 'cgroup.events').read_text().splitlines())
    except OSError as error:
        # cgroupfs can return ENODEV if collection races a read on an already
        # opened file. Both errors mean the kernel removed the empty group.
        if error.errno in (errno.ENOENT, errno.ENODEV):
            return False
        raise
    if events.get('populated') not in ('0', '1'):
        raise ScopeError('kernel did not report instance process state')
    return events['populated'] == '1'


def finish_scope(unit: str, environment: dict, relative: str | None) -> None:
    if relative is not None:
        group = group_path(relative, unit)
        if not populated(group):
            return  # --collect reclaims the already empty transient unit.
    # SIGKILL covers processes that changed session/group inside bubblewrap.
    # Stop waits for the manager's job; then independently check kernel state.
    control(environment, 'kill', '--signal=KILL', '--kill-whom=all', unit)
    control(environment, 'stop', unit)
    info = control(environment, 'show', unit, '--property=LoadState,ActiveState,ControlGroup')
    properties = dict(line.split('=', 1) for line in info.stdout.splitlines() if '=' in line)
    if relative is None:
        relative = properties.get('ControlGroup') or None
    if relative is not None:
        group = group_path(relative, unit)
        deadline = time.monotonic() + 2
        while populated(group):
            if time.monotonic() >= deadline:
                raise ScopeError('instance processes are still present after shutdown')
            time.sleep(.01)
    if properties.get('LoadState') != 'not-found' and (
            info.returncode != 0 or properties.get('ActiveState') not in ('inactive', 'failed')):
        raise ScopeError('could not confirm instance shutdown')


def run_scoped(command: list[str], descriptors: tuple[int, ...], timeout: float,
               capture_output: bool, budget: ScopeBudget = DEFAULT_BUDGET) -> subprocess.CompletedProcess:
    environment = manager_environment()
    unit = 'invariant-app-' + uuid.uuid4().hex + '.scope'
    read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
    os.set_blocking(read_fd, False)
    launcher = [str(SYSTEMD_RUN), '--user', '--scope', '--quiet', '--collect', '--unit=' + unit,
                f'--property=MemoryMax={budget.memory}', '--property=MemorySwapMax=0',
                f'--property=TasksMax={budget.tasks}', f'--property=CPUQuota={budget.cpu_percent}%',
                '--property=OOMPolicy=kill', '--property=TimeoutStopSec=2s',
                '/usr/bin/python3', '-I', str(Path(__file__).resolve()), unit,
                str(budget.memory), str(budget.tasks), str(budget.cpu_percent), str(write_fd), *command]
    process = None
    output = error = None
    code = 1
    interrupted = False
    captured = None
    interruption_message = b'invariant: isolated execution timed out or was interrupted\n'
    try:
        process = subprocess.Popen(launcher, pass_fds=(*descriptors, write_fd),
                                   start_new_session=True, env=environment,
                                   stdout=subprocess.PIPE if capture_output else None,
                                   stderr=subprocess.PIPE if capture_output else None)
        os.close(write_fd)
        write_fd = None
        try:
            if capture_output:
                captured = _CapturedPipes(process)
                captured.pump(timeout)
            else:
                process.communicate(timeout=timeout)
            code = process.returncode if process.returncode >= 0 else 128 - process.returncode
        except (subprocess.TimeoutExpired, KeyboardInterrupt, _OutputLimit) as interruption:
            interrupted = True
            if isinstance(interruption, _OutputLimit):
                code = 125
                interruption_message = b'invariant: isolated output exceeded the 4 MiB capture limit\n'
            else:
                code = 124 if isinstance(interruption, subprocess.TimeoutExpired) else 130
        finally:
            # Kill the launcher first so a startup race cannot create a scope
            # after cleanup. Child sessions are handled by the scope itself.
            relative = None
            try:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait(timeout=3)
                try:
                    record = os.read(read_fd, 4097)
                except BlockingIOError:
                    record = b''
                relative = json.loads(record)['group'] if record else None
            finally:
                finish_scope(unit, environment, relative)
        if captured is not None:
            # The verified-empty scope has no writers left. Drain without ever
            # extending the buffers past the same combined limit.
            captured.pump(3, enforce_limit=False)
            output, error = captured.output()
        if interrupted:
            if not capture_output:
                process.communicate(timeout=3)
            if capture_output:
                error = (error or b'') + interruption_message
            else:
                sys.stderr.write(interruption_message.decode())
        elif not record:
            raise ScopeError('instance limits were not verified; the program was not started')
        return subprocess.CompletedProcess(command, code, output, error)
    finally:
        if captured is not None:
            captured.close()
        os.close(read_fd)
        if write_fd is not None:
            os.close(write_fd)


if __name__ == '__main__':
    try:
        bootstrap(sys.argv[1:])
    except (ScopeError, OSError, ValueError) as error:
        print(f'invariant: {error}', file=sys.stderr)
        raise SystemExit(125)
