"""Real namespace/mount/authentication failures before Flatpak startup."""
import os
from pathlib import Path
import platform
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from guard_identity import GuardIdentityError, open_system_guard
from launch_peer import open_launch_listener, receive_peer
from preparation_view import PreparationError, PreparationView


class PreparationViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            if platform.system() != 'Linux' or os.getuid() == 0:
                raise GuardIdentityError('ordinary Linux user required')
            from local_worker_policy import use_local_worker_policy
            use_local_worker_policy(cls)
            if fixture := os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT'):
                for name, filename in (('GUARD_PATH', 'guard'), ('MANIFEST_PATH', 'manifest.json')):
                    replacement = patch('guard_identity.'+name, Path(fixture)/filename)
                    replacement.start()
                    cls.addClassCleanup(replacement.stop)
            with open_system_guard():
                pass
            if not Path('/usr/bin/flatpak').is_file():
                raise GuardIdentityError('real Flatpak client required')
        except (OSError, GuardIdentityError) as error:
            if os.environ.get('INVARIANT_REQUIRE_PREPARATION_TESTS') == '1':
                raise
            raise unittest.SkipTest(str(error))

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='invariant-launch-', dir='/run/user/'+str(os.getuid()))
        self.addCleanup(self.temporary.cleanup)
        self.scratch = Path(self.temporary.name)
        self.environment = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
        for key, name in (('HOME', 'home'), ('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache')):
            (self.scratch/name).mkdir(mode=0o700)
            self.environment[key] = str(self.scratch/name)
        self.guard = self.enterContext(open_system_guard())
        self.listener, self.endpoint = self.enterContext(open_launch_listener())
        self.token = secrets.token_hex(32)
        self.view = PreparationView(self.guard, self.endpoint, self.token,
                                    ['/usr/bin/flatpak', '--version'], self.environment)
        self.process = self.peer = None

    def tearDown(self):
        if self.peer is not None:
            try:
                signal.pidfd_send_signal(self.peer.descriptor, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.peer.close()
        if self.process is not None:
            if self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.communicate(timeout=5)

    def start(self, command=None, environment=None):
        self.process = subprocess.Popen(command or self.view.command(), env=environment or self.environment,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        connection, _ = self.listener.accept()
        connection.settimeout(3)
        self.addCleanup(connection.close)
        self.peer = receive_peer(connection, self.token)
        return connection

    def refuse(self, connection):
        connection.send(b'D')
        output, errors = self.process.communicate(timeout=5)
        self.assertEqual(self.process.returncode, 125, errors)
        self.assertNotIn(b'Flatpak ', output)

    def test_owned_guard_verifies_fresh_filtered_state_before_real_flatpak_exec(self):
        marker = self.scratch/'home/host-only-marker'
        marker.write_text('host state must not be imported')
        connection = self.start()
        evidence = self.view.verify(self.peer, self.guard, self.process)
        self.assertTrue(evidence['private_state'])
        self.assertTrue(evidence['private_pseudo_devices'])
        self.assertEqual(evidence['preparer_pid'], self.peer.pid)
        self.assertFalse((self.peer.proc/'root'/marker.relative_to('/')).exists())
        self.assertTrue(marker.is_file())
        self.listener.close()
        connection.send(b'G')
        output, errors = self.process.communicate(timeout=10)
        self.assertEqual(self.process.returncode, 0, errors)
        self.assertIn(b'Flatpak ', output)
        self.assertEqual(marker.read_text(), 'host state must not be imported')

    def test_scoped_preparation_verifies_shared_limits_before_flatpak_exec(self):
        from isolation_scope import populated
        from local_worker_policy import programming_group_for_test
        from managed_launch import _finish_owned_launch, _preparation_scope
        aggregate = programming_group_for_test()
        evidence = {}
        with _preparation_scope(self.view.resource_lease(aggregate), evidence) as lease:
            with self.listener.accept()[0] as connection:
                with receive_peer(connection, self.token) as peer:
                    self.assertTrue(self.view.verify(peer, self.guard, lease.process)['private_state'])
                    proof = self.view.verify_resources(peer, lease)
                    self.assertTrue(proof['verified'])
                    self.assertEqual(proof['aggregate_group'], aggregate.relative)
                    self.assertEqual(lease.group.parent, aggregate.group)
                    self.assertEqual((proof['memory_max'], proof['tasks_max'], proof['cpu_percent']),
                                     (512*1024*1024, 32, 100))
                    connection.send(b'G')
                    lease.captured.pump(10)
                    output, errors = lease.captured.output()
                    self.assertEqual(lease.process.returncode, 0, errors)
                    self.assertIn(b'Flatpak ', output)
                    _finish_owned_launch(lease.process, None, lease.captured, (peer,))
        self.assertTrue(evidence['preparation_scope_empty_after_exit'])
        self.assertFalse(populated(lease.group))
        aggregate.verify()

    def test_changed_preparation_limit_refuses_before_flatpak_exec(self):
        from isolation_scope import populated, ScopeError
        from local_worker_policy import programming_group_for_test
        with patch('preparation_view.ScopeLease') as constructor:
            with self.assertRaises(PreparationError):
                self.view.resource_lease(None)
            constructor.assert_not_called()
        aggregate = programming_group_for_test()
        with self.view.resource_lease(aggregate) as lease:
            with self.listener.accept()[0] as connection:
                with receive_peer(connection, self.token) as peer:
                    self.view.verify(peer, self.guard, lease.process)
                    (lease.group/'pids.max').write_text('33\n')
                    with self.assertRaises(ScopeError):
                        self.view.verify_resources(peer, lease)
                    connection.send(b'D')
                    lease.captured.pump(5)
                    output, errors = lease.captured.output()
                    self.assertEqual(lease.process.returncode, 125, errors)
                    self.assertNotIn(b'Flatpak ', output)
        self.assertFalse(populated(lease.group))
        aggregate.verify()

    def test_plain_root_bind_devices_are_refused_even_with_correct_modes(self):
        command = self.view.command()
        position = command.index('--dev')
        del command[position:position+2]
        connection = self.start(command)
        with self.assertRaisesRegex(PreparationError, 'device directory is not private'):
            self.view.verify(self.peer, self.guard, self.process)
        # Reproduce the actual nested-sandbox failure: looking only at the
        # character inode and access bits would have accepted an unusable node.
        device = self.peer.proc/'root/dev/null'
        self.assertEqual(device.stat().st_mode & 0o777, 0o666)
        with self.assertRaises(PermissionError):
            descriptor = os.open(device, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
            os.close(descriptor)
        self.refuse(connection)

    def enable_workspace(self):
        self.view = PreparationView(self.guard, self.endpoint, self.token,
            ['/usr/bin/flatpak', '--version'], self.environment, workspace=True)

    def test_workspace_is_separate_bounded_and_pinned_after_preparation_exits(self):
        self.enable_workspace()
        connection = self.start()
        evidence = self.view.verify(self.peer, self.guard, self.process)
        with self.view.pin_workspace(self.peer, self.guard, self.process) as workspace:
            self.assertNotEqual(workspace.identity[0], evidence['private_state_filesystem'])
            self.assertEqual(evidence['workspace']['capacity_bytes'], 128*1024*1024)
            descriptor = os.open('draft.iv', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
                                 0o600, dir_fd=workspace.descriptor)
            os.write(descriptor, b'print(42);\n')
            os.close(descriptor)
            self.assertFalse((workspace.path/'draft.iv').exists())
            self.refuse(connection)
            workspace.assert_current()
            reader = os.open('draft.iv', os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=workspace.descriptor)
            try:
                self.assertEqual(os.read(reader, 64), b'print(42);\n')
            finally:
                os.close(reader)

    def test_workspace_sharing_preparation_filesystem_is_refused(self):
        self.enable_workspace()
        command = self.view.command()
        position = command.index(str(self.view.workspace))
        command[position-5:position+1] = ['--perms', '0700', '--dir', str(self.view.workspace)]
        connection = self.start(command)
        with self.assertRaisesRegex(PreparationError, 'project workspace'):
            self.view.pin_workspace(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_populated_workspace_is_refused_before_issuing_a_capability(self):
        self.enable_workspace()
        connection = self.start()
        path = self.peer.proc/'root'/self.view.workspace.relative_to('/')/'unexpected'
        path.write_text('unapproved import')
        with self.assertRaisesRegex(PreparationError, 'project workspace'):
            self.view.pin_workspace(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_workspace_identity_change_rejects_without_leaking_pinned_directory(self):
        self.enable_workspace()
        connection = self.start()
        with self.view.pin_workspace(self.peer, self.guard, self.process) as workspace:
            original = workspace.identity
            workspace.identity = (original[0], original[1]+1)
            with self.assertRaisesRegex(ValueError, 'changed identity'):
                workspace.assert_current()
        self.assertEqual(workspace.descriptor, -1)
        self.refuse(connection)

    def test_real_worker_populates_attested_workspace_and_persists_selected_source(self):
        from contextlib import nullcontext
        from project_channel import ProjectRequest
        from project_worker_host import ProjectWorker
        from sandbox import memory_file, seal
        self.enable_workspace()
        connection = self.start()
        with tempfile.TemporaryDirectory() as selected:
            root = Path(selected)
            (root/'main.iv').write_bytes(b'print(42);\n')
            descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                fixture = os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
                library = patch('project_worker_host.LIBRARY', Path(fixture)) if fixture else nullcontext()
                with library, self.view.pin_workspace(self.peer, self.guard, self.process) as workspace:
                    with ProjectWorker(descriptor, workspace.descriptor, editable=True, workspace_context=workspace) as worker:
                        self.assertEqual(worker.copy().files, 1)
                        copied = self.peer.proc/'root'/workspace.path.relative_to('/')/'main.iv'
                        self.assertEqual(copied.read_bytes(), b'print(42);\n')
                        self.assertFalse((workspace.path/'main.iv').exists())
                        with ProjectRequest('revision', 'main.iv', secrets.token_hex(32)) as request:
                            revision = worker.request(request)['revision']
                        upload = memory_file('workspace-integration-test')
                        os.write(upload, b'print(99);\n')
                        seal(upload)
                        with ProjectRequest('save', 'main.iv', secrets.token_hex(32), revision, 11, upload) as request:
                            self.assertTrue(worker.request(request)['ok'])
                    self.refuse(connection)
                    workspace.assert_current()
                self.assertEqual((root/'main.iv').read_bytes(), b'print(99);\n')
            finally:
                os.close(descriptor)

    def test_unfiltered_host_guard_is_refused(self):
        connection = self.start(self.view.guard_arguments)
        with self.assertRaises(PreparationError):
            self.view.verify(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_missing_private_state_mount_is_refused_by_kernel_identity(self):
        command = self.view.command()
        position = command.index(str(self.scratch))
        del command[position-5:position+1]
        connection = self.start(command)
        with self.assertRaisesRegex(PreparationError, 'private writable filesystem'):
            self.view.verify(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_omitted_integration_mount_is_refused_even_with_correct_guard_and_environment(self):
        self.assertTrue(self.view.hidden)
        path = next(iter(self.view.hidden))
        command = self.view.command()
        position = command.index(str(path))
        del command[position-5:position+3]
        connection = self.start(command)
        with self.assertRaisesRegex(PreparationError, 'was not filtered'):
            self.view.verify(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_unapproved_environment_is_refused_before_exec(self):
        connection = self.start(environment=dict(self.environment, UNAPPROVED_PREPARATION='not inherited'))
        with self.assertRaisesRegex(PreparationError, 'environment'):
            self.view.verify(self.peer, self.guard, self.process)
        self.refuse(connection)

    def test_changed_exec_arguments_are_refused_before_execution(self):
        marker = self.scratch/'should-not-exist'
        command = self.view.command()
        position = command.index('/usr/bin/flatpak')
        command[position:] = ['/usr/bin/touch', str(marker)]
        connection = self.start(command)
        with self.assertRaisesRegex(PreparationError, 'command'):
            self.view.verify(self.peer, self.guard, self.process)
        self.refuse(connection)
        self.assertFalse(marker.exists())

    def test_correct_guard_from_an_unowned_wrapper_is_refused(self):
        connection = self.start()
        other = subprocess.Popen(['/usr/bin/sleep', '10'], start_new_session=True)
        try:
            with self.assertRaisesRegex(PreparationError, 'owned wrapper child'):
                self.view.verify(self.peer, self.guard, other)
        finally:
            other.kill()
            other.wait(timeout=5)
        self.refuse(connection)

    def test_manager_cleanup_failure_still_kills_owned_guard_and_wrapper(self):
        from managed_launch import _finish_owned_launch
        from managed_runtime import ManagedRuntimeError
        self.start()

        class FailedManager:
            def finish(self):
                raise ValueError('injected manager failure')

        with self.assertRaisesRegex(ManagedRuntimeError, 'cleanup'):
            _finish_owned_launch(self.process, FailedManager(), None, (self.peer,))
        self.assertIsNotNone(self.process.poll())
        with self.assertRaises(ValueError):
            self.peer.assert_alive()

    def test_cleanup_waits_for_real_peer_exit_after_delayed_signal_delivery(self):
        from managed_launch import _finish_owned_launch
        from launch_peer import LaunchPeer
        child = subprocess.Popen(['/usr/bin/sleep', '15'], start_new_session=True)
        peer = LaunchPeer(child.pid, os.pidfd_open(child.pid))
        actual_signal = signal.pidfd_send_signal
        delivery, failures = [], []

        def delayed(descriptor, number):
            def send():
                try:
                    threading.Event().wait(.15)
                    actual_signal(descriptor, number)
                except BaseException as error:
                    failures.append(error)
            thread = threading.Thread(target=send)
            delivery.append(thread)
            thread.start()

        try:
            with patch('managed_launch.signal.pidfd_send_signal', side_effect=delayed):
                _finish_owned_launch(None, None, None, (peer,))
            # The old implementation returned while this real child was alive.
            with self.assertRaises(ValueError):
                peer.assert_alive()
            self.assertEqual(child.wait(timeout=2), -signal.SIGKILL)
        finally:
            for thread in delivery:
                thread.join(timeout=2)
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)
            peer.close()
        self.assertFalse(failures)
