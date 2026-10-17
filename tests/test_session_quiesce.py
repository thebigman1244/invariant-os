"""Real cgroup freezer/pidfd checks, separate from the installed Flatpak gate."""
import os
import hashlib
from pathlib import Path
import secrets
import select
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_MANAGED_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
from flatpak_scope import apply_budget, scope_name
from isolation_scope import ScopeBudget, ScopeError, control, manager_environment, populated
from launch_peer import receive_peer
from session_quiesce import SessionCheckpoint
import session_quiesce


FRONTEND = r'''import ctypes,os,signal,socket,sys,time
assert ctypes.CDLL(None).prctl(4,0,0,0,0)==0
def reap(*args):
    while True:
        try:
            if os.waitpid(-1,os.WNOHANG)[0]==0: return
        except ChildProcessError: return
signal.signal(signal.SIGCHLD,reap)
connection=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
connection.connect(sys.argv[1])
connection.send(('IVG1 '+sys.argv[2]+'\n').encode())
while True:
    command=connection.recv(128)
    if command==b'ping': connection.send(b'alive')
    elif command in (b'spawn',b'fork-storm'):
        children=[]
        for number in range(64 if command==b'fork-storm' else 3):
            try: pid=os.fork()
            except OSError: break
            if pid==0:
                connection.close()
                os.setsid()
                with open(sys.argv[3]+'/writer-'+str(number),'ab',buffering=0) as output:
                    while True:
                        output.write(b'x')
                        time.sleep(.005)
                os._exit(0)
            children.append(pid)
        connection.send(str(len(children)).encode())
    elif command==b'exec':
        os.execv('/usr/bin/sleep',['/usr/bin/sleep','30'])
    else: break
'''


class SessionCheckpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if REQUIRE_INSTALLED:
            path = LIBRARY/'session_quiesce.py'
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                    or Path(session_quiesce.__file__) != path
                    or hashlib.sha256(path.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app'/path.name).read_bytes()).digest()):
                raise RuntimeError('The installed checkpoint module differs from verified source.')
        try:
            if (sys.platform != 'linux' or os.getuid() == 0
                    or not Path('/usr/bin/bwrap').is_file()):
                raise ScopeError('ordinary Linux user and bubblewrap required')
            cls.environment = manager_environment()
        except (OSError, ScopeError) as error:
            if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS') == '1':
                raise
            raise unittest.SkipTest(str(error))
        cls.application = 'org.invariant.QuiesceTest'+secrets.token_hex(8)
        cls.slice = 'app-invarianttest'+secrets.token_hex(8)+'.slice'
        cls.addClassCleanup(lambda: control(cls.environment, 'stop', cls.slice))
        cls.dropin = Path('/run/user')/str(os.getuid())/'systemd/user'/('app-flatpak-'+cls.application+'-.scope.d')
        cls.dropin.mkdir(parents=True, exist_ok=False)
        def remove_policy():
            shutil.rmtree(cls.dropin)
            control(cls.environment, 'daemon-reload')
        cls.addClassCleanup(remove_policy)
        policy = ROOT/'packaging/root/usr/lib/systemd/user/app-flatpak-.scope.d/50-invariant.conf'
        (cls.dropin/'50-test.conf').write_text(policy.read_text())
        result = control(cls.environment, 'daemon-reload')
        if result.returncode:
            raise RuntimeError(result.stderr)

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='quiesce-')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.listener.close)
        self.endpoint = self.root/'gate'
        self.listener.bind(str(self.endpoint))
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.token = secrets.token_hex(32)
        self.instance = str(secrets.randbits(32))
        self.unit = scope_name(self.application, self.instance)
        self.process = self.scope = self.checkpoint = None
        self.addCleanup(self.finish)

    def finish(self):
        if self.checkpoint is not None:
            self.checkpoint.close()
        if self.scope is not None:
            self.scope.finish()
            self.assertFalse(populated(self.scope.group))
        if self.process is not None:
            if self.process.poll() is None:
                control(self.environment, 'kill', '--signal=KILL', '--kill-whom=all', self.unit)
                self.process.kill()
            self.process.communicate(timeout=5)

    def start(self, *, capture=True):
        self.process = subprocess.Popen(['/usr/bin/systemd-run', '--user', '--scope', '--quiet',
            '--collect', '--slice='+self.slice, '--unit='+self.unit,
            '/usr/bin/bwrap', '--bind', '/', '/', '--dev', '/dev', '--unshare-user',
            '--uid', str(os.getuid()), '--gid', str(os.getgid()), '--cap-drop', 'ALL',
            '--unshare-pid', '--as-pid-1', '--die-with-parent', '--',
            '/usr/bin/python3', '-I', '-c', FRONTEND, str(self.endpoint), self.token, str(self.root)],
            env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.connection = self.listener.accept()[0]
        self.addCleanup(self.connection.close)
        self.connection.settimeout(5)
        self.peer = receive_peer(self.connection, self.token)
        self.addCleanup(self.peer.close)
        self.scope = apply_budget(self.peer, self.application, self.instance, ScopeBudget(tasks=16))
        if capture:
            self.checkpoint = SessionCheckpoint(self.scope, self.peer)
        return self.checkpoint

    def command(self, value):
        self.connection.send(value)
        return self.connection.recv(128)

    def spawn(self, *, storm=False):
        count = int(self.command(b'fork-storm' if storm else b'spawn'))
        self.assertGreater(count, 0)
        deadline = time.monotonic()+2
        while not list(self.root.glob('writer-*')):
            if time.monotonic() > deadline:
                self.fail('A real detached command did not start writing.')
            time.sleep(.005)
        return count

    def assert_resumed(self):
        self.assertEqual((self.scope.group/'cgroup.freeze').read_text().strip(), '0')
        self.assertEqual(self.command(b'ping'), b'alive')

    def test_stops_detached_writers_preserves_frontend_supervisors_and_outside_process(self):
        checkpoint = self.start()
        self.assertIn('system supervisor', {item['role'] for item in checkpoint.startup})
        with subprocess.Popen(['/usr/bin/sleep', '30']) as outside:
            try:
                count = self.spawn()
                self.assertEqual(checkpoint.stop_commands(), count)
                self.assert_resumed()
                before = {path.name:path.read_bytes() for path in self.root.glob('writer-*')}
                time.sleep(.04)
                self.assertEqual(before, {path.name:path.read_bytes() for path in self.root.glob('writer-*')})
                self.assertIsNone(outside.poll())
                self.assertEqual(checkpoint.stop_commands(), 0)
            finally:
                outside.terminate()
                outside.wait(timeout=5)

    def test_task_limited_fork_storm_is_stopped_and_scope_remains_usable(self):
        checkpoint = self.start()
        count = self.spawn(storm=True)
        self.assertLess(count, 16)
        self.assertEqual(checkpoint.stop_commands(), count)
        self.assert_resumed()

    def test_unknown_startup_member_refuses_capture_and_always_resumes(self):
        self.start(capture=False)
        self.spawn()
        with self.assertRaisesRegex(ScopeError, 'Unapproved startup'):
            SessionCheckpoint(self.scope, self.peer)
        self.assert_resumed()

    def test_inspection_failure_after_pause_always_resumes_without_success(self):
        checkpoint = self.start()
        self.spawn()
        with patch.object(checkpoint, '_members', side_effect=ScopeError('injected inspection failure')):
            with self.assertRaisesRegex(ScopeError, 'inspection failure'):
                checkpoint.stop_commands()
        self.assert_resumed()
        self.assertGreater(checkpoint.stop_commands(), 0)

    def test_signal_failure_always_resumes_and_next_checkpoint_can_retry(self):
        checkpoint = self.start()
        self.spawn()
        with patch('session_quiesce.signal.pidfd_send_signal', side_effect=PermissionError('injected refusal')):
            with self.assertRaises(PermissionError):
                checkpoint.stop_commands()
        self.assert_resumed()
        self.assertGreater(checkpoint.stop_commands(), 0)

    def test_direct_thaw_failure_uses_independent_manager_and_confirms_kernel_state(self):
        checkpoint = self.start()
        self.spawn()
        real_write = checkpoint._write_freeze
        def fail_thaw(value):
            if not value:
                raise PermissionError('injected direct thaw refusal')
            real_write(value)
        with patch.object(checkpoint, '_write_freeze', side_effect=fail_thaw):
            self.assertGreater(checkpoint.stop_commands(), 0)
        self.assert_resumed()

    def test_replaced_frontend_executable_refuses_command_kill_and_resumes(self):
        checkpoint = self.start()
        self.connection.send(b'exec')
        self.assertEqual(self.connection.recv(128), b'')
        with self.assertRaisesRegex(ScopeError, 'changed identity'):
            checkpoint.stop_commands()
        self.assertEqual((self.scope.group/'cgroup.freeze').read_text().strip(), '0')
        self.assertFalse(select.select([self.peer.descriptor], [], [], 0)[0])

    def test_repeated_failed_capture_and_close_do_not_leak_descriptors(self):
        self.start(capture=False)
        before = len(list(Path('/proc/self/fd').iterdir()))
        for _ in range(5):
            with SessionCheckpoint(self.scope, self.peer) as checkpoint:
                self.assertEqual(checkpoint.stop_commands(), 0)
            with self.assertRaisesRegex(ScopeError, 'closed'):
                checkpoint.stop_commands()
        self.assertEqual(len(list(Path('/proc/self/fd').iterdir())), before)
        self.assertEqual(self.command(b'ping'), b'alive')

    def test_outside_frontend_is_refused_without_pausing_either_process(self):
        from launch_peer import LaunchPeer
        self.start()
        with LaunchPeer(os.getpid(),os.pidfd_open(os.getpid())) as outside:
            with self.assertRaises(ScopeError):
                SessionCheckpoint(self.scope,outside)
        self.assert_resumed()

    def test_another_operations_pause_is_never_claimed_or_thawed(self):
        checkpoint = self.start()
        checkpoint._write_freeze(True)
        checkpoint._wait_state(True)
        try:
            with self.assertRaisesRegex(ScopeError, 'already paused'):
                checkpoint.stop_commands()
            self.assertTrue(checkpoint._state())
        finally:
            checkpoint._write_freeze(False)
            checkpoint._wait_state(False)
        self.assert_resumed()
