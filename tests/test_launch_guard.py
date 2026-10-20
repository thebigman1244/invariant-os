"""Execute the native pre-app gate; mocks cannot prove loader or exec ordering."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import secrets
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from launch_peer import LaunchPeerError, receive_peer
spec = importlib.util.spec_from_file_location('guard_builder', ROOT/'scripts/build-launch-guard.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
LINUX_NATIVE = (platform.system() == 'Linux' and platform.machine().lower() in ('x86_64', 'amd64')
                and Path('/usr/bin/cc').is_file())


@unittest.skipUnless(LINUX_NATIVE, 'Linux x86-64 and C compiler required')
class LaunchGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() == 0:
            raise unittest.SkipTest('ordinary-user launch gate tests; guard refuses root')
        cls.temporary = tempfile.TemporaryDirectory(prefix='guard-tests-')
        cls.root = Path(cls.temporary.name)
        cls.binary = cls.root/'launch-guard'
        cls.layout = builder.build(cls.binary)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='guard-case-')
        self.directory = Path(self.scratch.name)
        self.endpoint = self.directory/'gate'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.listener.bind(str(self.endpoint))
        self.listener.listen(1)
        self.listener.settimeout(3)
        self.token = secrets.token_hex(32)
        self.process = None

    def tearDown(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.communicate(timeout=3)
        self.listener.close()
        self.scratch.cleanup()

    def start(self, command=None, env=None, ignored_alarm=False, consume_request=True):
        command = command or ['/usr/bin/true']
        arguments = [str(self.binary), str(self.endpoint), self.token, *command]
        if ignored_alarm:
            wrapper = ('import os,signal,sys; signal.signal(signal.SIGALRM,signal.SIG_IGN); '
                       'signal.pthread_sigmask(signal.SIG_BLOCK,[signal.SIGALRM]); '
                       'os.execv(sys.argv[1],sys.argv[1:])')
            arguments = [sys.executable, '-I', '-c', wrapper, *arguments]
        self.process = subprocess.Popen(arguments, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        connection, _ = self.listener.accept()
        connection.settimeout(2)
        if consume_request:
            self.assertEqual(connection.recv(100), ('IVG1 ' + self.token + '\n').encode())
        pid, uid, _ = struct.unpack('3i', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        self.assertEqual(pid, self.process.pid)
        self.assertEqual(uid, os.getuid())
        return connection

    def test_authenticated_channel_pins_the_exact_blocked_process_until_exit(self):
        with self.start(consume_request=False) as connection:
            with receive_peer(connection, self.token) as peer:
                self.assertEqual(peer.pid, self.process.pid)
                self.assertFalse(os.get_inheritable(peer.descriptor))
                self.assertEqual((peer.proc/'exe').read_bytes(), self.binary.read_bytes())
                connection.send(b'D')
                self.process.communicate(timeout=3)
                with self.assertRaises(LaunchPeerError):
                    peer.assert_alive()
            self.assertEqual(peer.descriptor, -1)

    def test_wrong_launch_token_cannot_authenticate_or_release_the_app(self):
        marker = self.directory/'wrong-peer-app'
        with self.start(['/usr/bin/touch', str(marker)], consume_request=False) as connection:
            with self.assertRaises(LaunchPeerError):
                receive_peer(connection, secrets.token_hex(32))
            connection.send(b'D')
            self.process.communicate(timeout=3)
        self.assertFalse(marker.exists())

    def test_truncated_packets_and_unexpected_descriptors_are_rejected_without_leaks(self):
        code = '''import array,os,socket,sys
s=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
s.connect(sys.argv[1])
message=('IVG1 '+sys.argv[2]+'\\n').encode()
if sys.argv[3]=='rights':
    fd=os.open('/dev/null',os.O_RDONLY)
    s.sendmsg([message],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[fd]))])
    os.close(fd)
else: s.send(message+b'extra')
s.recv(1)
'''
        for fault in ('rights', 'oversize'):
            with self.subTest(fault=fault):
                self.process = subprocess.Popen([sys.executable, '-I', '-c', code,
                    str(self.endpoint), self.token, fault], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                with self.listener.accept()[0] as connection:
                    before = set(os.listdir('/proc/self/fd'))
                    with self.assertRaises(LaunchPeerError):
                        receive_peer(connection, self.token)
                    self.assertEqual(set(os.listdir('/proc/self/fd')), before)
                self.process.communicate(timeout=3)
                self.assertEqual(self.process.returncode, 0)

    def test_binary_has_no_loader_no_rwx_and_no_executable_stack(self):
        self.assertTrue(self.layout['pie'])
        self.assertFalse(self.layout['interpreter'])
        self.assertFalse(self.layout['executable_stack'])
        self.assertFalse(self.layout['writable_executable_segments'])
        result = subprocess.run(['/usr/bin/readelf', '-r', str(self.binary)], capture_output=True, text=True, check=True,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
        self.assertIn('no relocations', result.stdout)

    def test_app_cannot_run_before_authorization_and_control_socket_does_not_leak(self):
        marker = self.directory/'app-started'
        code = '''import json,os,pathlib,sys
pathlib.Path(sys.argv[1]).write_text('started')
fds=[]
for descriptor in os.listdir('/proc/self/fd'):
    if int(descriptor)>2:
        try: fds.append(os.readlink('/proc/self/fd/'+descriptor))
        except FileNotFoundError: pass
print(json.dumps(fds))
'''
        with self.start([sys.executable, '-I', '-c', code, str(marker)]) as connection:
            self.assertFalse(marker.exists())
            self.assertIsNone(self.process.poll())
            connection.send(b'G')
            output, error = self.process.communicate(timeout=3)
        self.assertEqual(self.process.returncode, 0, error)
        self.assertTrue(marker.exists())
        self.assertEqual(json.loads(output), [])

    def test_denial_malformed_ack_and_disconnect_never_start_app(self):
        for reply in (b'D', b'GO', b''):
            marker = self.directory/'denied-app'
            with self.subTest(reply=reply):
                with self.start(['/usr/bin/touch', str(marker)]) as connection:
                    if reply:
                        connection.send(reply)
                    else:
                        connection.shutdown(socket.SHUT_WR)
                    self.process.communicate(timeout=3)
                self.assertEqual(self.process.returncode, 125)
                self.assertFalse(marker.exists())

    def test_app_loader_code_is_not_run_by_the_guard(self):
        source = self.directory/'preload.c'
        source.write_text('''#include <stdlib.h>
#include <fcntl.h>
#include <unistd.h>
__attribute__((constructor)) static void loaded(void) {
    const char *path=getenv("INVARIANT_GUARD_TEST_MARKER");
    if(path) { int fd=open(path,O_WRONLY|O_CREAT|O_EXCL,0600); if(fd>=0) { write(fd,"loaded",6); close(fd); } }
}
''')
        library = self.directory/'preload.so'
        subprocess.run(['/usr/bin/cc', '-shared', '-fPIC', str(source), '-o', str(library)], check=True)
        marker = self.directory/'constructor-started'
        environment = dict(os.environ, LD_PRELOAD=str(library), INVARIANT_GUARD_TEST_MARKER=str(marker))
        with self.start(env=environment) as connection:
            self.assertFalse(marker.exists(), 'app-controlled loader ran before authorization')
            connection.send(b'G')
            _, error = self.process.communicate(timeout=3)
        self.assertEqual(self.process.returncode, 0, error)
        self.assertEqual(marker.read_text(), 'loaded')

    def test_unresponsive_broker_deadline_works_with_inherited_ignored_blocked_alarm(self):
        before = time.monotonic()
        with self.start(ignored_alarm=True):
            self.process.communicate(timeout=12)
        self.assertEqual(self.process.returncode, -signal.SIGALRM)
        self.assertLess(time.monotonic() - before, 12)

    def test_invalid_contract_and_missing_broker_fail_without_running_app(self):
        cases = [[], [str(self.endpoint), 'bad-token', '/usr/bin/true'],
                 ['relative-socket', self.token, '/usr/bin/true'],
                 ['/'+'x'*108, self.token, '/usr/bin/true'],
                 [str(self.endpoint), self.token, 'relative-program'],
                 [str(self.directory/'missing'), self.token, '/usr/bin/true']]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = subprocess.run([str(self.binary), *arguments], capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 125, result.stderr)
