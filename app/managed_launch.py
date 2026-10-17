"""Run the registered Terminal with preflight, attestation and owned cleanup.

This is an experimental offline programming session. Host projects, persistence,
GPU devices, network and host services are not granted by this entry point.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import secrets
import signal
import stat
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
from preparation_view import PreparationView


@dataclass(frozen=True)
class ManagedRun:
    returncode: int
    stdout: bytes
    stderr: bytes
    evidence: dict


def _finish_owned_launch(process, scope, captured, peers) -> None:
    """Attempt every owned cleanup even if the manager or one handle fails."""
    errors = []
    if scope is not None:
        try:
            scope.finish()
        except BaseException as error:
            errors.append(error)
    for peer in peers:
        if peer is not None and peer.descriptor >= 0:
            try:
                signal.pidfd_send_signal(peer.descriptor, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except BaseException as error:
                errors.append(error)
    if process is not None:
        try:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.wait(timeout=5)
        except BaseException as error:
            errors.append(error)
        try:
            if captured is not None:
                captured.close()
            else:
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
        except BaseException as error:
            errors.append(error)
    if errors:
        if not isinstance(errors[0], Exception):
            raise errors[0]
        raise ManagedRuntimeError('could not confirm complete managed launch cleanup') from errors[0]


def _capture_smoke_frame(peer, filename: str = 'invariant-terminal-proof.png') -> dict:
    """Export only the known private test frame; grant no host write access."""
    if filename not in ('invariant-terminal-proof.png', 'invariant-editor-proof.png'):
        raise ManagedRuntimeError('unknown private programming test frame')
    deadline = time.monotonic()+25
    while time.monotonic() < deadline:
        directory = image_fd = -1
        try:
            root = os.open(peer.proc/'root', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                directory = os.open('tmp', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=root)
            finally:
                os.close(root)
            image_fd = os.open(filename,
                os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=directory)
            info = os.fstat(image_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 2*1024*1024:
                raise ManagedRuntimeError('the private Terminal test frame is invalid')
            data = bytearray()
            while piece := os.read(image_fd, min(65536, 2*1024*1024+1-len(data))):
                data.extend(piece)
                if len(data) > 2*1024*1024:
                    raise ManagedRuntimeError('the private Terminal test frame is too large')
            # QImage writes directly. Wait until the complete PNG trailer is
            # visible, rather than exporting a partially written screenshot.
            if data.startswith(b'\x89PNG\r\n\x1a\n') and data.endswith(b'\x00\x00\x00\x00IEND\xaeB`\x82'):
                return {'sha256': hashlib.sha256(data).hexdigest(),
                        'png_base64': base64.b64encode(data).decode('ascii')}
        except FileNotFoundError:
            pass
        finally:
            if image_fd >= 0:
                os.close(image_fd)
            if directory >= 0:
                os.close(directory)
        time.sleep(.02)
    raise ManagedRuntimeError('the private Terminal test frame was not produced')


def run_terminal(*, smoke: bool = False, wayland: str | None = None,
                 hold_seconds: float = 0, smoke_capture: bool = False, on_started=None) -> ManagedRun:
    if sys.platform != 'linux' or os.getuid() == 0 or (wayland is None and not smoke):
        raise ManagedRuntimeError('use an ordinary native Wayland desktop session')
    if not 0 <= hold_seconds <= 10 or (hold_seconds and not smoke):
        raise ManagedRuntimeError('invalid development capture duration')
    if smoke_capture and not smoke:
        raise ManagedRuntimeError('a private frame capture requires the development check')
    registration = open_registered_runtime()
    if not flatpak_fix_report()['passed']:
        raise ManagedRuntimeError('the reviewed Flatpak security fixes are required')
    runtime = Path('/run/user')/str(os.getuid())
    token = secrets.token_hex(32)
    process = scope = captured = preparation_peer = app_peer = None
    evidence = {'generation': registration.generation.name, 'released': False,
                'scope_empty_after_exit': False}
    with tempfile.TemporaryDirectory(prefix='invariant-launch-', dir=runtime) as temporary, \
            open_system_guard() as guard, open_launch_listener() as (listener, endpoint), \
            open_launch_listener() as (preparation_listener, preparation_endpoint), ExitStack() as peers:
        environment = launch_environment(registration, Path(temporary), wayland=wayland)
        if wayland is None:
            environment['QT_QPA_PLATFORM'] = 'offscreen'
        display = runtime/wayland if wayland is not None else None
        with OfflineInstance(registration.expected, endpoint, wayland=display,
                             private_home=Path(environment['HOME']), require_filtered_host=True) as profile:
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
                    arguments += ['--smoke-test', '--programming-test', '--isolation-test', '--hold-seconds', str(hold_seconds)]
                    if smoke_capture:
                        arguments += ['--screenshot', '/tmp/invariant-terminal-proof.png']
                preparation = PreparationView(guard, preparation_endpoint, secrets.token_hex(32),
                                               arguments, environment)
                process = subprocess.Popen(preparation.command(), env=environment, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True, start_new_session=True,
                    umask=0o077)
                with preparation_listener.accept()[0] as connection:
                    connection.settimeout(3)
                    preparation_peer = peers.enter_context(receive_peer(connection, preparation.guard_arguments[2]))
                    evidence['preparation'] = preparation.verify(preparation_peer, guard, process)
                    preparation_listener.close()
                    registration.assert_current()
                    connection.send(b'G')
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    app_peer = peers.enter_context(receive_peer(connection, token))
                    preparation_filesystem = evidence['preparation']['private_state_filesystem']
                    verified = profile.verify(app_peer, guard, launcher_pid=preparation_peer.pid,
                                              preparation_filesystem=preparation_filesystem)
                    scope = apply_budget(app_peer, registration.expected.application, verified['instance_id'])
                    listener.close()
                    registration.assert_current()
                    evidence['profile'] = profile.verify(app_peer, guard, launcher_pid=preparation_peer.pid,
                                                        preparation_filesystem=preparation_filesystem)
                    scope.verify(app_peer)
                    evidence['kernel_limits'] = {name: (scope.group/name).read_text().strip() for name in
                        ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max', 'memory.oom.group')}
                    evidence['guard_sha256'] = guard.sha256
                    connection.send(b'G')
                    evidence['released'] = True
                    if smoke_capture:
                        evidence['frame'] = _capture_smoke_frame(app_peer)
                        evidence['editor_frame'] = _capture_smoke_frame(app_peer, 'invariant-editor-proof.png')
                    if on_started is not None:
                        on_started(app_peer, process)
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
                _finish_owned_launch(process, scope, captured, (app_peer, preparation_peer))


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
