"""Real namespace/mount/authentication failures before Flatpak startup."""
import os
from pathlib import Path
import platform
import secrets
import signal
import subprocess
import sys
import tempfile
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
