"""Run the registered Terminal with preflight, attestation and owned cleanup.

Experimental offline programming sessions, optionally with a selected project.
Only a copied workspace and a pinned frontend save service enter the app.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import select
import signal
import stat
import subprocess
import sys
import tempfile
import time

from flatpak_scope import apply_budget
from guard_identity import open_system_guard
from instance_profile import OfflineInstance, _read
from isolation_scope import _OutputLimit
from launch_peer import LaunchPeerError, open_launch_listener, receive_peer
from managed_runtime import ManagedRuntimeError, launch_environment, open_registered_runtime
from security_baseline import flatpak_fix_report
from preparation_view import PreparationView
from session_quiesce import SessionCheckpoint


@dataclass(frozen=True)
class ManagedRun:
    returncode: int
    stdout: bytes
    stderr: bytes
    evidence: dict


@contextmanager
def _project_worker(resource, evidence):
    with resource as worker:
        yield worker
    evidence['project']['worker_scope_empty_after_exit'] = True


@contextmanager
def _preparation_scope(resource, evidence):
    try:
        with resource as lease:
            yield lease
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if isinstance(error, ManagedRuntimeError):
            raise
        raise ManagedRuntimeError('Could not confirm the private launch preparation and its cleanup: '+str(error)) from error
    evidence['preparation_scope_empty_after_exit'] = True


def _reply_project(connection, reply) -> bool:
    """A lost receipt closes file authority, not the user's live draft window."""
    data = json.dumps(reply, separators=(',', ':')).encode('utf-8')
    try:
        written = connection.send(data)
    except ConnectionError:
        connection.close()
        return False
    if written != len(data):
        raise ManagedRuntimeError('The project acknowledgment was incomplete.')
    return True


def _finish_owned_launch(process, scope, captured, peers) -> None:
    """Attempt every owned cleanup even if the manager or one handle fails."""
    peers = tuple(peers)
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
    # Signal delivery is asynchronous. Reaping the wrapper alone does not
    # confirm that an independently pinned guard/frontend has exited.
    try:
        pending = {peer.descriptor for peer in peers if peer is not None and peer.descriptor >= 0}
        poller = select.poll()
        for descriptor in pending:
            poller.register(descriptor, select.POLLIN)
        deadline = time.monotonic()+5
        while pending:
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise ManagedRuntimeError('an owned managed launch process did not exit')
            for descriptor, events in poller.poll(max(1, int(remaining*1000))):
                if events & select.POLLNVAL:
                    raise ManagedRuntimeError('an owned process reference closed before exit confirmation')
                if events & select.POLLIN:
                    pending.remove(descriptor)
                    poller.unregister(descriptor)
    except BaseException as error:
        errors.append(error)
    if errors:
        if not isinstance(errors[0], Exception):
            raise errors[0]
        raise ManagedRuntimeError('could not confirm complete managed launch cleanup') from errors[0]


def _capture_smoke_frame(peer, filename: str = 'invariant-terminal-proof.png', *, directory_fd: int | None = None) -> dict:
    """Export only the known private test frame; grant no host write access."""
    if filename not in ('invariant-terminal-proof.png', 'invariant-editor-proof.png', 'invariant-review-proof.png'):
        raise ManagedRuntimeError('unknown private programming test frame')
    deadline = time.monotonic()+25
    while time.monotonic() < deadline:
        directory = image_fd = -1
        try:
            if directory_fd is not None:
                directory = os.dup(directory_fd)
            else:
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
                 hold_seconds: float = 0, smoke_capture: bool = False, on_started=None,
                 project: Path | None = None, editable: bool = False, project_test: bool = False,
                 draft_test: str | None = None, start_editor: bool = False) -> ManagedRun:
    if sys.platform != 'linux' or os.getuid() == 0 or (wayland is None and not smoke):
        raise ManagedRuntimeError('use an ordinary native Wayland desktop session')
    if not 0 <= hold_seconds <= 10 or (hold_seconds and not smoke):
        raise ManagedRuntimeError('invalid development capture duration')
    if smoke_capture and not smoke:
        raise ManagedRuntimeError('a private frame capture requires the development check')
    if (type(editable) is not bool or type(project_test) is not bool
            or (project is None and (editable or project_test))
            or (project is not None and (not isinstance(project, Path) or not project.is_absolute()))
            or (project_test and (not smoke or not editable))):
        raise ManagedRuntimeError('Select an absolute project folder and explicit access.')
    if (draft_test not in (None,'kill','oom') or (draft_test is not None
            and (not smoke or not editable or project is None or project_test))):
        raise ManagedRuntimeError('Draft termination checks require a separate editable development fixture.')
    if type(start_editor) is not bool or (start_editor and project is None):
        raise ManagedRuntimeError('Choose a project folder before opening the private Editor.')
    measurement_started=time.perf_counter()
    registration = open_registered_runtime()
    if not flatpak_fix_report()['passed']:
        raise ManagedRuntimeError('the reviewed Flatpak security fixes are required')
    from aggregate_scope import prepare_programming_group
    try:
        aggregate = prepare_programming_group()
        aggregate_proof = aggregate.evidence()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ManagedRuntimeError('The shared private-app limits are unavailable: '+str(error)) from error
    runtime = Path('/run/user')/str(os.getuid())
    token = secrets.token_hex(32)
    process = scope = captured = preparation_peer = app_peer = None
    evidence = {'generation': registration.generation.name, 'released': False,
                'aggregate': aggregate_proof,
                'scope_empty_after_exit': False,
                'timings_ms':{'preflight_complete':(time.perf_counter()-measurement_started)*1000}}
    with tempfile.TemporaryDirectory(prefix='invariant-launch-', dir=runtime) as temporary, \
            open_system_guard() as guard, open_launch_listener() as (listener, endpoint), \
            open_launch_listener() as (preparation_listener, preparation_endpoint), ExitStack() as peers:
        environment = launch_environment(registration, Path(temporary), wayland=wayland)
        if wayland is None:
            environment['QT_QPA_PLATFORM'] = 'offscreen'
        display = runtime/wayland if wayland is not None else None
        with ExitStack() as resources:
            worker = workspace = project_connection = project_listener = None
            project_endpoint = None
            project_token = secrets.token_hex(32)
            private_tmp = None
            try:
                registration.assert_current()
                if project is not None:
                    from project_worker_host import ProjectWorker
                    from project_channel import receive_request, ProjectChannelClosed
                    selected = os.open(project, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                    resources.callback(os.close, selected)
                    project_listener, project_endpoint = resources.enter_context(open_launch_listener(sender_credentials=True))
                    project_listener.settimeout(15)
                arguments = ['/usr/bin/flatpak', 'run', '--system', '--sandbox', '--die-with-parent',
                    '--cwd='+str(Path(temporary)/'workspace' if project is not None else environment['HOME']),
                    '--no-documents-portal', '--commit='+registration.expected.app_commit,
                    '--runtime-commit='+registration.expected.runtime_commit,
                    '--filesystem=xdg-run/'+endpoint.name+':ro',
                    '--filesystem='+str(guard.path.parent)+':ro']
                if project is not None:
                    arguments += ['--filesystem='+str(Path(temporary)/'workspace'),
                                  '--filesystem=xdg-run/'+project_endpoint.name+':ro']
                if display is not None:
                    arguments.append('--socket=wayland')
                arguments += ['--command='+str(guard.path),
                    'app/'+registration.expected.application+'/x86_64/'+registration.expected.branch,
                    str(endpoint), token, '/usr/bin/python3', '/app/lib/invariant/terminal.py']
                frontend_arguments = ['/usr/bin/python3', '/app/lib/invariant/terminal.py']
                app_arguments = []
                if start_editor:
                    app_arguments.append('--open-editor')
                if project is not None:
                    label = ''.join(character if ord(character) >= 32 and ord(character) != 127 else ' ' for character in project.name) or 'Project'
                    app_arguments += ['--directory', str(Path(temporary)/'workspace'),
                        '--project-endpoint', str(project_endpoint), '--project-token', project_token,
                        '--project-name', label, '--project-editable', '1' if editable else '0']
                if smoke:
                    app_arguments += ['--smoke-test', '--programming-test', '--isolation-test', '--hold-seconds', str(hold_seconds)]
                    if project_test:
                        app_arguments += ['--project-test']
                    if draft_test is not None:
                        app_arguments += ['--draft-test',draft_test]
                    if smoke_capture:
                        app_arguments += ['--screenshot', '/tmp/invariant-terminal-proof.png']
                arguments += app_arguments
                frontend_arguments += app_arguments
                preparation = PreparationView(guard, preparation_endpoint, secrets.token_hex(32),
                                               arguments, environment, workspace=project is not None)
                preparation_lease = resources.enter_context(
                    _preparation_scope(preparation.resource_lease(aggregate), evidence))
                process, captured = preparation_lease.process, preparation_lease.captured
                with preparation_listener.accept()[0] as connection:
                    connection.settimeout(3)
                    preparation_peer = peers.enter_context(receive_peer(connection, preparation.guard_arguments[2]))
                    evidence['preparation'] = preparation.verify(preparation_peer, guard, process)
                    evidence['preparation_resources'] = preparation.verify_resources(preparation_peer, preparation_lease)
                    evidence['timings_ms']['preparation_verified']=(time.perf_counter()-measurement_started)*1000
                    if project is not None:
                        workspace = resources.enter_context(preparation.pin_workspace(preparation_peer, guard, process))
                        worker = resources.enter_context(_project_worker(ProjectWorker(selected, workspace.descriptor,
                            editable=editable, workspace_context=workspace, aggregate=aggregate), evidence))
                        copied = worker.copy()
                        evidence['project'] = {'files': copied.files, 'bytes': copied.bytes,
                            'editable': editable, 'durable_saves': 0, 'durable_drafts':0,
                            'durable_mutations':0, 'workspace_identity': list(workspace.identity)}
                        aggregate.verify_member(worker.lease.group)
                        evidence['project']['aggregate_group'] = worker.lease.relative
                    preparation_listener.close()
                    registration.assert_current()
                    connection.send(b'G')
                profile = resources.enter_context(OfflineInstance(registration.expected, endpoint, wayland=display,
                    private_home=Path(environment['HOME']), require_filtered_host=True,
                    workspace=workspace, project_endpoint=project_endpoint))
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    app_peer = peers.enter_context(receive_peer(connection, token))
                    preparation_filesystem = evidence['preparation']['private_state_filesystem']
                    verified = profile.verify(app_peer, guard, launcher_pid=preparation_peer.pid,
                                              preparation_filesystem=preparation_filesystem)
                    scope = apply_budget(app_peer, registration.expected.application, verified['instance_id'],
                                         aggregate=aggregate)
                    listener.close()
                    registration.assert_current()
                    evidence['profile'] = profile.verify(app_peer, guard, launcher_pid=preparation_peer.pid,
                                                        preparation_filesystem=preparation_filesystem)
                    scope.verify(app_peer)
                    evidence['aggregate']['app_scope'] = scope.relative
                    evidence['kernel_limits'] = {name: (scope.group/name).read_text().strip() for name in
                        ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max', 'memory.oom.group')}
                    evidence['guard_sha256'] = guard.sha256
                    if smoke_capture:
                        private_tmp = os.open(app_peer.proc/'root/tmp', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
                        resources.callback(os.close, private_tmp)
                    evidence['timings_ms']['frontend_released']=(time.perf_counter()-measurement_started)*1000
                    connection.send(b'G')
                    evidence['released'] = True
                    if project is not None:
                        project_connection = resources.enter_context(project_listener.accept()[0])
                        project_connection.settimeout(2)
                        with receive_request(project_connection, app_peer, ready=True) as ready:
                            if not hmac.compare_digest(ready.request_id, project_token):
                                raise ManagedRuntimeError('The project frontend token did not match this launch.')
                        scope.verify(app_peer)
                        executable = os.stat(app_peer.proc/'exe')
                        interpreter = os.stat(app_peer.proc/'root/usr/bin/python3')
                        if (_read(app_peer.proc/'cmdline', 32768).split(b'\0')
                                != [*(os.fsencode(value) for value in frontend_arguments), b'']
                                or (executable.st_dev, executable.st_ino) != (interpreter.st_dev, interpreter.st_ino)):
                            raise ManagedRuntimeError('The project sender is not the approved programming frontend.')
                        project_listener.close()
                        checkpoint = resources.enter_context(SessionCheckpoint(scope, app_peer))
                        evidence['project']['checkpoint_startup'] = checkpoint.startup
                        evidence['project']['final_checkpoints'] = 0
                        project_connection.send(b'G')
                        evidence['project']['frontend_approved'] = True
                    if on_started is not None:
                        on_started(app_peer, process)
                deadline = time.monotonic()+30 if smoke else None
                while True:
                    if select.select([app_peer.descriptor], [], [], 0)[0]:
                        evidence['timings_ms'].setdefault('frontend_exit_observed',(time.perf_counter()-measurement_started)*1000)
                        scope.finish()
                        if project_connection is not None:
                            project_connection.close()
                            project_connection = None
                    if project_connection is not None and select.select([project_connection], [], [], 0)[0]:
                        try:
                            scope.verify(app_peer)
                            with receive_request(project_connection, app_peer) as request:
                                try:
                                    if request.operation == 'quiesce':
                                        stopped = checkpoint.stop_commands()
                                        reply = {'v':1,'id':request.request_id,'ok':True,'stopped':stopped}
                                        evidence['project']['final_checkpoints'] += 1
                                        evidence['project']['commands_stopped'] = stopped
                                    else:
                                        reply = worker.request(request)
                                except (OSError, ValueError):
                                    reply = {'v': 1, 'id': request.request_id, 'ok': False, 'error': 'unavailable'}
                                if reply['ok'] and request.operation == 'save':
                                    evidence['project']['durable_saves'] += 1
                                elif reply['ok'] and request.operation == 'draft':
                                    evidence['project']['durable_drafts'] += 1
                                elif reply['ok'] and request.operation in ('mkdir','remove','rmdir'):
                                    evidence['project']['durable_mutations'] += 1
                                if not _reply_project(project_connection, reply):
                                    project_connection = None
                        except (ProjectChannelClosed, ConnectionError):
                            project_connection.close()
                            project_connection = None
                        except (OSError, LaunchPeerError):
                            if not select.select([app_peer.descriptor], [], [], 0)[0]:
                                raise
                            project_connection.close()
                            project_connection = None
                    try:
                        captured.pump(.05 if project is not None else .5)
                        break
                    except subprocess.TimeoutExpired:
                        if deadline is not None and time.monotonic() >= deadline:
                            raise ManagedRuntimeError('the managed Terminal check timed out')
                        if process.poll() is not None:
                            # Reap background descendants even if they kept a
                            # pipe open after the main app window exited.
                            scope.finish()
                evidence['timings_ms']['pipes_reaped']=(time.perf_counter()-measurement_started)*1000
                evidence['timings_ms'].setdefault('frontend_exit_observed',evidence['timings_ms']['pipes_reaped'])
                scope.finish()
                evidence['scope_empty_after_exit'] = True
                evidence['timings_ms']['scope_empty']=(time.perf_counter()-measurement_started)*1000
                output, errors = captured.output()
                if smoke and start_editor:
                    evidence['startup_editor_opened'] = b'Invariant Editor startup opened.' in output
                    if not evidence['startup_editor_opened']:
                        raise ManagedRuntimeError('The private Editor did not open its project.')
                if smoke_capture:
                    evidence['frame'] = _capture_smoke_frame(app_peer, directory_fd=private_tmp)
                    evidence['editor_frame'] = _capture_smoke_frame(app_peer, 'invariant-editor-proof.png', directory_fd=private_tmp)
                    if project_test:
                        evidence['review_frame'] = _capture_smoke_frame(app_peer, 'invariant-review-proof.png', directory_fd=private_tmp)
                return ManagedRun(process.returncode, output, errors, evidence)
            except _OutputLimit as error:
                raise ManagedRuntimeError('the managed app exceeded its output limit') from error
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if isinstance(error, ManagedRuntimeError):
                    raise
                raise ManagedRuntimeError('the isolated Terminal could not be approved: '+str(error)) from error
            finally:
                _finish_owned_launch(process, scope, captured, (app_peer, preparation_peer))
                evidence['timings_ms']['owned_cleanup_complete']=(time.perf_counter()-measurement_started)*1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('application', choices=('terminal',))
    parser.add_argument('--project', '--directory', dest='project', type=Path)
    parser.add_argument('--edit', action='store_true')
    parser.add_argument('--choose-project', action='store_true')
    parser.add_argument('--editor', action='store_true', help='Open the project in Invariant Editor and Terminal')
    parser.add_argument('--smoke-test', action='store_true', help='Run the private programming development check')
    args = parser.parse_args()
    application = None
    try:
        from frontend_guard import FrontendGuardError, harden_frontend
        harden_frontend()
        if args.choose_project or (args.project is None and not args.smoke_test):
            if args.project is not None:
                parser.error('choose a project with the picker or --project')
            if not (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')):
                raise ManagedRuntimeError('Open a private project from the Wayland desktop, or provide --project for a development check.')
            from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
            from PySide6.QtCore import Qt
            application = QApplication([sys.argv[0]])
            application.setApplicationName('Invariant Projects')
            from programming_style import apply_programming_style
            apply_programming_style(application)
            if application.platformName()!='wayland':
                raise ManagedRuntimeError('Private projects require the Wayland desktop session. System Terminal is available for maintenance.')
            directory = QFileDialog.getExistingDirectory(None, 'Open project', str(Path.home()))
            if not directory:
                return 0
            choice = QMessageBox(QMessageBox.Icon.Question, 'Open project',
                'Open '+Path(directory).name+' in a fresh programming session.\n\n'
                'Editor saves and reviewed terminal changes can change files in this folder. Other changes stay in this session.')
            choice.setTextFormat(Qt.TextFormat.PlainText)
            edit = choice.addButton('Open for editing', QMessageBox.ButtonRole.AcceptRole)
            read = choice.addButton('Read only', QMessageBox.ButtonRole.ActionRole)
            choice.addButton(QMessageBox.StandardButton.Cancel)
            choice.exec()
            if choice.clickedButton() not in (edit, read):
                return 0
            args.project, args.edit = Path(directory), choice.clickedButton() == edit
        result = run_terminal(wayland=os.environ.get('WAYLAND_DISPLAY'),
            project=args.project.absolute() if args.project else None, editable=args.edit,
            smoke=args.smoke_test, start_editor=args.editor)
        sys.stdout.buffer.write(result.stdout)
        sys.stderr.buffer.write(result.stderr)
        if args.smoke_test:
            sys.stdout.buffer.flush()
            proof=result.evidence
            print('INVARIANT_SESSION_RESULT '+json.dumps({
                'passed':result.returncode==0 and proof.get('scope_empty_after_exit') is True
                    and proof.get('preparation_scope_empty_after_exit') is True,
                'generation':proof['generation'],'scope_empty_after_exit':proof.get('scope_empty_after_exit'),
                'private_state':proof['preparation']['private_state'],
                'private_state_filesystem':proof['preparation']['private_state_filesystem'],
                'instance_id':proof['profile']['instance_id'],
                'native_wayland':proof['profile']['native_wayland'],
                'startup_editor_opened':proof.get('startup_editor_opened',False),
                'aggregate':proof.get('aggregate'),
                'preparation_resources':proof['preparation_resources'],
                'preparation_scope_empty_after_exit':proof['preparation_scope_empty_after_exit'],
                'kernel_limits':proof['kernel_limits'],'project':proof.get('project')}),flush=True)
        return result.returncode
    except (ManagedRuntimeError,FrontendGuardError) as error:
        if application is not None:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(None, 'Open project', str(error))
        print('Invariant isolated session: '+str(error), file=sys.stderr)
        return 125


if __name__ == '__main__':
    raise SystemExit(main())
