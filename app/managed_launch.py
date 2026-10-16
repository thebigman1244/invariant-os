"""Run the registered Terminal with preflight, attestation and owned cleanup.

This is an experimental offline programming session. Host projects, persistence,
GPU devices, network and host services are not granted by this entry point.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

from flatpak_scope import apply_budget
from guard_identity import open_system_guard
from instance_profile import OfflineInstance
from isolation_scope import _CapturedPipes, _OutputLimit
from launch_peer import open_launch_listener, receive_peer
from managed_runtime import ManagedRuntimeError, launch_environment, open_registered_runtime
from security_baseline import flatpak_fix_report


@dataclass(frozen=True)
class ManagedRun:
    returncode: int
    stdout: bytes
    stderr: bytes
    evidence: dict


def run_terminal(*, smoke: bool = False, wayland: str | None = None,
                 hold_seconds: float = 0, on_started=None) -> ManagedRun:
    if sys.platform != 'linux' or os.getuid() == 0 or (wayland is None and not smoke):
        raise ManagedRuntimeError('use an ordinary native Wayland desktop session')
    if not 0 <= hold_seconds <= 10 or (hold_seconds and not smoke):
        raise ManagedRuntimeError('invalid development capture duration')
    registration = open_registered_runtime()
    if not flatpak_fix_report()['passed']:
        raise ManagedRuntimeError('the reviewed Flatpak security fixes are required')
    runtime = Path('/run/user')/str(os.getuid())
    token = secrets.token_hex(32)
    process = scope = captured = None
    evidence = {'generation': registration.generation.name, 'released': False,
                'scope_empty_after_exit': False}
    with tempfile.TemporaryDirectory(prefix='invariant-launch-', dir=runtime) as temporary, \
            open_system_guard() as guard, open_launch_listener() as (listener, endpoint):
        environment = launch_environment(registration, Path(temporary), wayland=wayland)
        if wayland is None:
            environment['QT_QPA_PLATFORM'] = 'offscreen'
        display = runtime/wayland if wayland is not None else None
        with OfflineInstance(registration.expected, endpoint, wayland=display,
                             private_home=Path(environment['HOME'])) as profile:
            try:
                registration.assert_current()
                arguments = ['/usr/bin/flatpak', 'run', '--system', '--sandbox', '--die-with-parent',
                    '--cwd='+environment['HOME'],
                    '--no-documents-portal', '--commit='+registration.expected.app_commit,
                    '--runtime-commit='+registration.expected.runtime_commit,
                    '--filesystem=xdg-run/'+endpoint.name+':ro',
                    '--filesystem='+str(guard.path.parent)+':ro']
                if display is not None:
                    arguments.append('--socket=wayland')
                arguments += ['--command='+str(guard.path),
                    'app/'+registration.expected.application+'/x86_64/'+registration.expected.branch,
                    str(endpoint), token, '/usr/bin/python3', '/app/lib/invariant/terminal.py']
                if smoke:
                    arguments += ['--smoke-test', '--programming-test', '--hold-seconds', str(hold_seconds)]
                process = subprocess.Popen(arguments, env=environment, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True, start_new_session=True)
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    with receive_peer(connection, token) as peer:
                        verified = profile.verify(peer, guard)
                        scope = apply_budget(peer, registration.expected.application, verified['instance_id'])
                        listener.close()
                        registration.assert_current()
                        evidence['profile'] = profile.verify(peer, guard)
                        scope.verify(peer)
                        evidence['kernel_limits'] = {name: (scope.group/name).read_text().strip() for name in
                            ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max', 'memory.oom.group')}
                        evidence['guard_sha256'] = guard.sha256
                        connection.send(b'G')
                        evidence['released'] = True
                        if on_started is not None:
                            on_started(peer, process)
                captured = _CapturedPipes(process)
                deadline = time.monotonic()+30 if smoke else None
                while True:
                    try:
                        captured.pump(.5)
                        break
                    except subprocess.TimeoutExpired:
                        if deadline is not None and time.monotonic() >= deadline:
                            raise ManagedRuntimeError('the managed Terminal check timed out')
                        if process.poll() is not None:
                            # Reap background descendants even if they kept a
                            # pipe open after the main app window exited.
                            scope.finish()
                scope.finish()
                evidence['scope_empty_after_exit'] = True
                output, errors = captured.output()
                return ManagedRun(process.returncode, output, errors, evidence)
            except _OutputLimit as error:
                raise ManagedRuntimeError('the managed app exceeded its output limit') from error
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if isinstance(error, ManagedRuntimeError):
                    raise
                raise ManagedRuntimeError('the isolated Terminal could not be approved: '+str(error)) from error
            finally:
                if scope is not None:
                    scope.finish()
                if process is not None and process.poll() is None:
                    # Before approval the native guard times out/refuses; after
                    # approval scope.finish kills the complete process group.
                    process.kill()
                    process.wait(timeout=5)
                if captured is not None:
                    captured.close()
                elif process is not None:
                    process.stdout.close()
                    process.stderr.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('application', choices=('terminal',))
    parser.parse_args()
    try:
        result = run_terminal(wayland=os.environ.get('WAYLAND_DISPLAY'))
        sys.stdout.buffer.write(result.stdout)
        sys.stderr.buffer.write(result.stderr)
        return result.returncode
    except ManagedRuntimeError as error:
        print('Invariant isolated session: '+str(error), file=sys.stderr)
        return 125


if __name__ == '__main__':
    raise SystemExit(main())
