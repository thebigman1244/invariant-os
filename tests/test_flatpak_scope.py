"""Exercise the post-launch scope controller against real systemd/kernel state."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import secrets
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from flatpak_scope import apply_budget, scope_name
import flatpak_scope
from isolation_scope import ScopeBudget, ScopeError, control, manager_environment, populated
from launch_peer import receive_peer


class FlatpakScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            if (platform.system() != 'Linux' or platform.machine().lower() not in ('x86_64', 'amd64')
                    or os.getuid() == 0 or not Path('/usr/bin/cc').is_file()):
                raise ScopeError('ordinary Linux x86-64 user required')
            cls.environment = manager_environment()
        except (OSError, ScopeError) as error:
            if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS') == '1':
                raise
            raise unittest.SkipTest(str(error))
        cls.temporary = tempfile.TemporaryDirectory(prefix='flatpak-scope-tests-')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        spec = importlib.util.spec_from_file_location('scope_guard_builder', ROOT/'scripts/build-launch-guard.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        cls.binary = cls.root/'launch-guard'
        builder.build(cls.binary)
        cls.application = 'org.invariant.ScopeTest'+secrets.token_hex(8)
        cls.slice = 'app-invarianttest'+secrets.token_hex(8)+'.slice'
        cls.addClassCleanup(lambda: control(cls.environment, 'stop', cls.slice))
        cls.dropin = Path('/run/user')/str(os.getuid())/'systemd/user'/('app-flatpak-'+cls.application+'-.scope.d')
        cls.dropin.mkdir(parents=True, exist_ok=False)
        def remove_policy():
            shutil.rmtree(cls.dropin)
            control(cls.environment, 'daemon-reload')
        cls.addClassCleanup(remove_policy)
        (cls.dropin/'50-test.conf').write_text((ROOT/'packaging/root/usr/lib/systemd/user/app-flatpak-.scope.d/50-invariant.conf').read_text())
        result = control(cls.environment, 'daemon-reload')
        if result.returncode:
            raise RuntimeError(result.stderr)

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='scope-peer-')
        self.endpoint = Path(self.scratch.name)/'gate'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.listener.bind(str(self.endpoint))
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.token = secrets.token_hex(32)
        self.instance = str(secrets.randbits(32))
        self.unit = scope_name(self.application, self.instance)
        self.process = None
        self.scope = None

    def tearDown(self):
        if self.scope is not None:
            self.scope.finish()
        if self.process is not None and self.process.poll() is None:
            control(self.environment, 'kill', '--signal=KILL', '--kill-whom=all', self.unit)
            self.process.kill()
            self.process.communicate(timeout=5)
        self.listener.close()
        self.scratch.cleanup()

    def start(self, command):
        self.process = subprocess.Popen(['/usr/bin/systemd-run', '--user', '--scope', '--quiet',
            '--collect', '--slice='+self.slice, '--unit='+self.unit,
            str(self.binary), str(self.endpoint), self.token, *command],
            env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        return self.listener.accept()[0]

    def test_budget_is_verified_before_exec_and_empty_scope_is_confirmed_after_exit(self):
        with self.start(['/usr/bin/true']) as connection, receive_peer(connection, self.token) as peer:
            self.assertFalse(select.select([self.process.stdout], [], [], .05)[0])
            self.scope = apply_budget(peer, self.application, self.instance)
            self.scope.verify(peer)
            self.assertEqual((self.scope.group/'memory.oom.group').read_text().strip(), '1')
            connection.send(b'G')
        output, error = self.process.communicate(timeout=5)
        self.assertEqual(self.process.returncode, 0, error)
        self.scope.finish()
        self.assertFalse(populated(self.scope.group))

    def test_wrong_instance_identity_refuses_execution(self):
        marker = Path(self.scratch.name)/'started'
        with self.start(['/usr/bin/touch', str(marker)]) as connection, receive_peer(connection, self.token) as peer:
            with self.assertRaises(ScopeError):
                apply_budget(peer, self.application, str((int(self.instance)+1)&0xffffffff))
            connection.send(b'D')
        self.process.communicate(timeout=5)
        self.assertFalse(marker.exists())

    def test_missing_creation_time_oom_policy_refuses_execution(self):
        self.application += 'Unsafe'+secrets.token_hex(4)
        self.unit = scope_name(self.application, self.instance)
        dropin = Path('/run/user')/str(os.getuid())/'systemd/user'/('app-flatpak-'+self.application+'-.scope.d')
        dropin.mkdir(parents=True, exist_ok=False)
        def cleanup():
            shutil.rmtree(dropin)
            control(self.environment, 'daemon-reload')
        self.addCleanup(cleanup)
        (dropin/'99-test.conf').write_text('[Scope]\nOOMPolicy=continue\n')
        result = control(self.environment, 'daemon-reload')
        self.assertEqual(result.returncode, 0, result.stderr)
        marker = Path(self.scratch.name)/'unbudgeted-app'
        with self.start(['/usr/bin/touch', str(marker)]) as connection, receive_peer(connection, self.token) as peer:
            with self.assertRaisesRegex(ScopeError, 'OOM policy'):
                apply_budget(peer, self.application, self.instance)
            connection.send(b'D')
        self.process.communicate(timeout=5)
        self.assertFalse(marker.exists())

    def test_manager_success_without_kernel_limits_never_releases_the_app(self):
        real_control = flatpak_scope.control
        def lying_control(environment, *arguments):
            if arguments[0] == 'set-property':
                return subprocess.CompletedProcess(arguments, 0, '', '')
            return real_control(environment, *arguments)
        marker = Path(self.scratch.name)/'unverified-app'
        with self.start(['/usr/bin/touch', str(marker)]) as connection, receive_peer(connection, self.token) as peer:
            _, group = flatpak_scope.peer_group(peer, self.unit)
            with patch('flatpak_scope.control', side_effect=lying_control):
                with self.assertRaises(ScopeError):
                    apply_budget(peer, self.application, self.instance)
        self.process.communicate(timeout=5)
        self.assertFalse(marker.exists())
        self.assertFalse(populated(group))

    def test_task_budget_covers_all_children(self):
        code = '''import errno,json,os,signal
children=[]
blocked=False
try:
    for _ in range(64):
        try: pid=os.fork()
        except OSError as error:
            if error.errno!=errno.EAGAIN: raise
            blocked=True
            break
        if pid==0:
            signal.pause()
            os._exit(0)
        children.append(pid)
    print(json.dumps({'blocked':blocked,'children':len(children)}),flush=True)
finally:
    for pid in children: os.kill(pid,signal.SIGKILL)
    for pid in children: os.waitpid(pid,0)
'''
        with self.start(['/usr/bin/python3', '-I', '-c', code]) as connection, receive_peer(connection, self.token) as peer:
            self.scope = apply_budget(peer, self.application, self.instance, ScopeBudget(tasks=16))
            connection.send(b'G')
        output, error = self.process.communicate(timeout=5)
        self.assertEqual(self.process.returncode, 0, error)
        report = json.loads(output)
        self.assertTrue(report['blocked'])
        self.assertGreater(report['children'], 0)
        self.assertLess(report['children'], 16)
        self.scope.finish()
        self.assertFalse(populated(self.scope.group))

    def test_combined_memory_exhaustion_kills_the_whole_instance(self):
        code = '''import os,signal,time
print('memory-test-started',flush=True)
for _ in range(4):
    if os.fork()==0:
        data=bytearray(48*1024*1024)
        for i in range(0,len(data),4096): data[i]=1
        signal.pause()
        os._exit(0)
time.sleep(10)
'''
        with self.start(['/usr/bin/python3', '-I', '-c', code]) as connection, receive_peer(connection, self.token) as peer:
            self.scope = apply_budget(peer, self.application, self.instance, ScopeBudget(memory=64*1024*1024))
            # This private parent slice survives collection of its empty child
            # scope. Hierarchical kernel counters preserve the actual OOM event.
            events = self.scope.group.parent/'memory.events'
            before = dict(line.split() for line in events.read_text().splitlines())
            connection.send(b'G')
        output, error = self.process.communicate(timeout=5)
        after = dict(line.split() for line in events.read_text().splitlines())
        self.assertGreater(int(after['oom_group_kill']), int(before['oom_group_kill']))
        self.assertNotEqual(self.process.returncode, 0, error)
        self.assertIn(b'memory-test-started', output)
        self.scope.finish()
        self.assertFalse(populated(self.scope.group))
