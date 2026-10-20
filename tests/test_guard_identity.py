"""Authenticate actual blocked processes against the installed OS-owned guard."""
import hashlib
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from guard_identity import GuardIdentityError, open_system_guard
from launch_peer import open_launch_listener, receive_peer
from instance_profile import ExpectedDeployment, InstanceProfileError, OfflineInstance


class SystemGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            if platform.system() != 'Linux' or os.getuid() == 0:
                raise GuardIdentityError('ordinary Linux user required')
            if fixture := os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT'):
                # Local tests use real root-owned files under /run. Production
                # has no environment override; Debian CI uses installed paths.
                for name, path in (('GUARD_PATH', Path(fixture)/'guard'),
                                   ('MANIFEST_PATH', Path(fixture)/'manifest.json')):
                    replacement = patch('guard_identity.'+name, path)
                    replacement.start()
                    cls.addClassCleanup(replacement.stop)
            with open_system_guard() as guard:
                cls.guard_path = guard.path
                cls.digest = guard.sha256
            if not (Path('/run/user')/str(os.getuid())).is_dir():
                raise GuardIdentityError('an ordinary-user runtime directory is required')
        except (OSError, GuardIdentityError) as error:
            if os.environ.get('INVARIANT_REQUIRE_SYSTEM_GUARD_TESTS') == '1':
                raise
            raise unittest.SkipTest(str(error))

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='system-guard-peer-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        listener_context = open_launch_listener()
        self.listener, self.endpoint = listener_context.__enter__()
        self.addCleanup(listener_context.__exit__, None, None, None)
        self.token = secrets.token_hex(32)
        self.process = None

    def tearDown(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.communicate(timeout=5)

    def start(self, binary=None):
        self.marker = self.root/'app-started'
        self.process = subprocess.Popen([str(binary or self.guard_path), str(self.endpoint), self.token,
            '/usr/bin/touch', str(self.marker)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        connection, _ = self.listener.accept()
        return connection

    def denied(self):
        _, error = self.process.communicate(timeout=5)
        self.assertEqual(self.process.returncode, 125, error)
        self.assertFalse(self.marker.exists())

    def test_exact_os_guard_is_pinned_and_no_application_runs_during_inspection(self):
        with open_system_guard() as guard, self.start() as connection, receive_peer(connection, self.token) as peer:
            guard.assert_peer(peer)
            self.assertEqual(hashlib.sha256((peer.proc/'exe').read_bytes()).hexdigest(), self.digest)
            self.assertFalse(self.marker.exists())
            connection.send(b'D')
        self.denied()

    def test_identical_app_supplied_copy_is_refused_despite_matching_hash(self):
        copy = self.root/'app-supplied-guard'
        shutil.copyfile(self.guard_path, copy)
        copy.chmod(0o755)
        self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), self.digest)
        with open_system_guard() as guard, self.start(copy) as connection, receive_peer(connection, self.token) as peer:
            with self.assertRaisesRegex(GuardIdentityError, 'not executing the pinned'):
                guard.assert_peer(peer)
            connection.send(b'D')
        self.denied()

    def test_closed_identity_cannot_authenticate_or_release_a_peer(self):
        guard = open_system_guard()
        guard.close()
        guard.close()
        with self.start() as connection, receive_peer(connection, self.token) as peer:
            with self.assertRaisesRegex(GuardIdentityError, 'closed'):
                guard.assert_peer(peer)
            connection.send(b'D')
        self.denied()

    def test_peer_identity_alone_never_sends_approval(self):
        with open_system_guard() as guard, self.start() as connection, receive_peer(connection, self.token) as peer:
            guard.assert_peer(peer)
            connection.close()
        self.denied()

    def test_a_real_os_guard_outside_the_sandbox_is_refused_by_the_instance_profile(self):
        app_files, runtime_files = self.root/'app', self.root/'runtime'
        app_files.mkdir()
        runtime_files.mkdir()
        expected = ExpectedDeployment('org.invariant.GuardTest',
            'runtime/org.invariant.TestRuntime/x86_64/test', 'test', '0'*64, '0'*64,
            app_files, runtime_files)
        with (open_system_guard() as guard, OfflineInstance(expected, self.endpoint) as profile,
              self.start() as connection, receive_peer(connection, self.token) as peer):
            guard.assert_peer(peer)
            with self.assertRaisesRegex(InstanceProfileError, 'privilege or OOM|shares the host'):
                profile.verify(peer, guard)
            connection.send(b'D')
        self.denied()

    def test_pins_and_inspection_descriptors_close_without_leaks(self):
        before = len(list(Path('/proc/self/fd').iterdir()))
        for _ in range(20):
            with open_system_guard() as guard:
                guard.assert_current()
                self.assertFalse(os.get_inheritable(guard._guard_fd))
                self.assertFalse(os.get_inheritable(guard._manifest_fd))
        self.assertEqual(len(list(Path('/proc/self/fd').iterdir())), before)

    def test_launch_socket_is_private_even_with_a_group_writable_login_umask(self):
        code = '''import json,stat,sys
sys.path.insert(0,sys.argv[1])
from launch_peer import open_launch_listener
with open_launch_listener() as (listener,path):
    result={'mode':stat.S_IMODE(path.lstat().st_mode),'inheritable':listener.get_inheritable()}
result['exists_after']=path.exists()
print(json.dumps(result))
'''
        result = subprocess.run([sys.executable, '-I', '-c', code, str(ROOT/'app')],
                                umask=0o002, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        import json
        self.assertEqual(json.loads(result.stdout), {'mode': 0o600, 'inheritable': False, 'exists_after': False})
