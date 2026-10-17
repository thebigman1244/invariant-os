"""Real kernel boundaries, not just assertions about sandbox command strings."""
import ctypes
import json
import os
from pathlib import Path
import platform
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import sandbox
import isolation_scope
from ivcompiler import compile_source, write_executable

LINUX = platform.system() == 'Linux'


def namespace_survivors(namespace, processes=None):
    """Keep kernel process identity while /proc entries disappear or get reused."""
    survivors=[]
    for process in Path('/proc').iterdir() if processes is None else processes:
        if not process.name.isdigit():
            continue
        try:
            descriptor=os.pidfd_open(int(process.name))
        except ProcessLookupError:
            continue
        try:
            poller=select.poll()
            poller.register(descriptor,select.POLLIN)
            def exited(milliseconds):
                events=poller.poll(milliseconds)
                if any(flags & select.POLLNVAL for _,flags in events):
                    raise RuntimeError('The teardown audit lost its process handle.')
                return any(flags & select.POLLIN for _,flags in events)
            if exited(0):
                continue
            try:
                current=os.readlink(process/'ns/pid')
            except OSError:
                continue
            if current!=namespace or exited(250):
                continue
            try:
                detail=(process/'status').read_text()+(process/'cgroup').read_text()
            except OSError as error:
                detail=str(error)
            if not exited(0):
                survivors.append((process.name,detail))
        finally:
            os.close(descriptor)
    return survivors


class SandboxSetupTests(unittest.TestCase):
    @unittest.skipUnless(LINUX,'Linux pidfd and namespace handles required')
    def test_namespace_audit_detects_a_live_child_and_confirms_a_racing_exit(self):
        process=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(30)'])
        try:
            path=Path('/proc')/str(process.pid)
            namespace=os.readlink(path/'ns/pid')
            self.assertEqual([pid for pid,_ in namespace_survivors(namespace,[path])],[str(process.pid)])
            real_readlink=os.readlink
            def exit_after_readlink(candidate):
                value=real_readlink(candidate)
                if candidate==path/'ns/pid':
                    process.kill()
                    process.wait(timeout=3)
                return value
            with patch.object(os,'readlink',side_effect=exit_after_readlink):
                self.assertEqual(namespace_survivors(namespace,[path]),[])
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)

    def test_unsupported_host_never_launches_a_process(self):
        with patch.object(sandbox.platform, 'system', return_value='Windows'):
            with patch.object(sandbox.subprocess, 'Popen') as start:
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.run_isolated(Path('/bin/true'))
                start.assert_not_called()

    def test_missing_filter_library_is_a_hard_failure(self):
        with patch.object(sandbox.ctypes, 'CDLL', side_effect=OSError('not installed')):
            with self.assertRaisesRegex(sandbox.SandboxError, 'libseccomp2'):
                sandbox.seccomp_filter()

    @unittest.skipUnless(LINUX, 'Linux session resources required')
    def test_missing_resource_manager_never_starts_the_program(self):
        with patch.object(isolation_scope, 'SYSTEMD_RUN', Path('/missing/invariant-test-systemd')):
            with patch.object(isolation_scope.subprocess, 'Popen') as start:
                with self.assertRaisesRegex(isolation_scope.ScopeError, 'not started'):
                    isolation_scope.run_scoped(['/usr/bin/true'], (), 3, True)
                start.assert_not_called()

    @unittest.skipUnless(LINUX, 'Linux cgroup bootstrap required')
    def test_bootstrap_refuses_execution_without_actual_kernel_limits(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'must-not-exist'
            result = subprocess.run(['/usr/bin/python3', '-I', isolation_scope.__file__,
                'invariant-app-' + '0' * 32 + '.scope', '67108864', '16', '100', '1',
                '/usr/bin/touch', str(target)], capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 125, result.stderr)
            self.assertFalse(target.exists())

    @unittest.skipUnless(LINUX, 'Linux descriptor and privilege APIs required')
    def test_missing_backend_and_root_do_not_fall_back_to_host_execution(self):
        with patch.object(sandbox.subprocess, 'Popen') as start:
            with patch.object(sandbox.os, 'geteuid', return_value=0):
                with self.assertRaisesRegex(sandbox.SandboxError, 'ordinary user'):
                    sandbox.run_isolated(Path('/bin/true'))
            with patch.object(sandbox.os, 'geteuid', return_value=1000):
                with patch.object(sandbox, 'BWRAP', Path('/missing/invariant-test-bwrap')):
                    with self.assertRaisesRegex(sandbox.SandboxError, 'not started'):
                        sandbox.run_isolated(Path('/bin/true'))
            start.assert_not_called()

    @unittest.skipUnless(LINUX, 'Linux files and memfd required')
    def test_fifo_and_nonexecutables_are_refused_without_reading(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fifo = root / 'fifo'
            os.mkfifo(fifo)
            with self.assertRaisesRegex(sandbox.SandboxError, 'regular executable'):
                sandbox.program_snapshot(fifo)
            plain = root / 'plain'
            plain.write_text('not executable')
            with self.assertRaisesRegex(sandbox.SandboxError, 'not executable'):
                sandbox.program_snapshot(plain)


@unittest.skipUnless(LINUX, 'Linux kernel sandbox required')
class SandboxRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        required = os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS') == '1'
        try:
            result = sandbox.run_isolated(Path('/usr/bin/true'), timeout=3, capture_output=True)
            if result.returncode != 0:
                raise sandbox.SandboxError(result.stderr.decode(errors='replace'))
        except (sandbox.SandboxError, OSError) as error:
            if required:
                raise AssertionError(f'Mandatory kernel sandbox test unavailable: {error}') from error
            raise unittest.SkipTest(f'kernel sandbox unavailable in this environment: {error}') from error

    def probe(self, source, arguments=None, timeout=3):
        result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', source, *(arguments or [])],
                                      timeout, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return json.loads(result.stdout)

    def test_a_scope_name_without_enforced_budgets_cannot_start_the_app(self):
        unit = 'invariant-app-' + uuid.uuid4().hex + '.scope'
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'must-not-exist'
            result = subprocess.run(['/usr/bin/systemd-run', '--user', '--scope', '--quiet',
                '--collect', '--unit=' + unit, '/usr/bin/python3', '-I', isolation_scope.__file__,
                unit, '67108864', '16', '100', '1', '/usr/bin/touch', str(target)],
                env=isolation_scope.manager_environment(), capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 125, result.stderr)
            self.assertIn(b'limit was not enforced', result.stderr)
            self.assertFalse(target.exists())

    def test_application_exit_codes_are_not_misreported_as_deadlines(self):
        for code in (124, 130):
            result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', f'raise SystemExit({code})'],
                                          capture_output=True)
            self.assertEqual(result.returncode, code)
            self.assertNotIn(b'timed out', result.stderr)

    def test_host_files_credentials_environment_and_desktop_sockets_are_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            secret = Path(temporary) / 'private-key'
            secret.write_text('host-only-sentinel')
            source = '''import json, os, pathlib, sys
target = pathlib.Path(sys.argv[1])
denied = False
try:
    target.write_text('changed')
except OSError:
    denied = True
print(json.dumps({'visible': target.exists(), 'write_denied': denied,
    'credentials': os.environ.get('INVARIANT_TEST_SECRET'),
    'display': os.environ.get('DISPLAY'), 'wayland': os.environ.get('WAYLAND_DISPLAY'),
    'bus': os.environ.get('DBUS_SESSION_BUS_ADDRESS'), 'agent': os.environ.get('SSH_AUTH_SOCK'),
    'home': os.environ['HOME'], 'root_home': pathlib.Path('/root').exists()}))
'''
            with patch.dict(os.environ, {'INVARIANT_TEST_SECRET': 'must-not-cross',
                                         'SSH_AUTH_SOCK': '/tmp/fake-agent', 'DISPLAY': ':0'}):
                result = self.probe(source, [str(secret)])
            self.assertFalse(result['visible'])
            self.assertTrue(result['write_denied'])
            self.assertFalse(result['root_home'])
            for key in ('credentials', 'display', 'wayland', 'bus', 'agent'):
                self.assertIsNone(result[key], key)
            self.assertEqual(result['home'], '/home/user')
            self.assertEqual(secret.read_text(), 'host-only-sentinel')

    def test_each_instance_has_new_bounded_home_and_temporary_storage(self):
        first = self.probe('''import json, os, pathlib
paths = [pathlib.Path('/home/user/previous-instance'), pathlib.Path('/tmp/previous-instance')]
before = [p.exists() for p in paths]
for p in paths: p.write_text('private')
size = os.statvfs('/tmp')
print(json.dumps({'before': before, 'after': [p.exists() for p in paths],
                  'capacity': size.f_blocks * size.f_frsize}))
''')
        second = self.probe("import json,pathlib; print(json.dumps([pathlib.Path(p).exists() for p in ['/home/user/previous-instance','/tmp/previous-instance']]))")
        self.assertEqual(first['before'], [False, False])
        self.assertEqual(first['after'], [True, True])
        self.assertLessEqual(first['capacity'], sandbox.PRIVATE_BYTES)
        self.assertEqual(second, [False, False])

    def test_pid_mount_network_ipc_user_and_uts_namespaces_are_separate(self):
        namespaces = ('pid', 'mnt', 'net', 'ipc', 'user', 'uts')
        host = {name: os.readlink('/proc/self/ns/' + name) for name in namespaces}
        guest = self.probe("import json,os; print(json.dumps({n:os.readlink('/proc/self/ns/'+n) for n in ['pid','mnt','net','ipc','user','uts']}))")
        for name in namespaces:
            self.assertNotEqual(host[name], guest[name], name)

    def test_host_network_listener_cannot_be_reached(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            result = self.probe('''import json,socket,sys
try:
    socket.create_connection(('127.0.0.1',int(sys.argv[1])), timeout=.2).close()
    blocked = False
except OSError:
    blocked = True
print(json.dumps(blocked))
''', [str(listener.getsockname()[1])])
            self.assertTrue(result)
            listener.setblocking(False)
            with self.assertRaises(BlockingIOError):
                listener.accept()

    def test_runtime_directories_cannot_be_used_for_unbounded_writes(self):
        result = self.probe('''import json,os,pathlib
denied={}
for directory in ['/run','/dev','/usr/local']:
    try:
        (pathlib.Path(directory)/'invariant-write-probe').write_text('unexpected')
        denied[directory]=False
    except OSError: denied[directory]=True
size=os.statvfs('/dev/shm')
print(json.dumps({'denied':denied,'shm_size':size.f_blocks*size.f_frsize}))
''')
        self.assertTrue(all(result['denied'].values()))
        self.assertLessEqual(result['shm_size'], sandbox.PRIVATE_BYTES)

    def test_no_privilege_gain_filter_enforcement_and_no_inherited_host_fds(self):
        result = self.probe('''import ctypes,errno,json,os,pathlib
status = dict(line.split(':',1) for line in pathlib.Path('/proc/self/status').read_text().splitlines() if ':' in line)
libc=ctypes.CDLL(None,use_errno=True)
trace=libc.ptrace(0,0,0,0)
trace_errno=ctypes.get_errno()
library=ctypes.CDLL('libseccomp.so.2')
library.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
number=library.seccomp_syscall_resolve_name(b'io_uring_setup')
ring=libc.syscall(number,0,0)
ring_errno=ctypes.get_errno()
fds=[]
for fd in os.listdir('/proc/self/fd'):
    if int(fd)>2:
        try: fds.append(os.readlink('/proc/self/fd/'+fd))
        except FileNotFoundError: pass
print(json.dumps({'nnp':status['NoNewPrivs'].strip(),'seccomp':status['Seccomp'].strip(),
    'caps':status['CapEff'].strip(),'ptrace':[trace,trace_errno],'io_uring':[ring,ring_errno],'fds':fds}))
''')
        self.assertEqual(result['nnp'], '1')
        self.assertEqual(result['seccomp'], '2')
        self.assertEqual(int(result['caps'], 16), 0)
        self.assertEqual(result['ptrace'], [-1, 1])
        self.assertEqual(result['io_uring'], [-1, 1])
        self.assertEqual(result['fds'], [])

    def test_resource_limits_apply_to_the_payload_and_cannot_be_raised(self):
        result = self.probe('''import json,resource
limits={name:list(resource.getrlimit(getattr(resource,name))) for name in
    ['RLIMIT_AS','RLIMIT_CORE','RLIMIT_NOFILE','RLIMIT_NPROC','RLIMIT_FSIZE','RLIMIT_CPU']}
try:
    resource.setrlimit(resource.RLIMIT_CORE,(1,1))
    raised=True
except (ValueError,OSError): raised=False
print(json.dumps({'limits':limits,'raised':raised}))
''')
        limits = result['limits']
        self.assertEqual(limits['RLIMIT_AS'], [sandbox.MEMORY_BYTES] * 2)
        self.assertEqual(limits['RLIMIT_CORE'], [0, 0])
        self.assertEqual(limits['RLIMIT_NOFILE'], [64, 64])
        self.assertEqual(limits['RLIMIT_FSIZE'], [16777216] * 2)
        self.assertEqual(limits['RLIMIT_CPU'], [3, 3])
        self.assertFalse(result['raised'])

    @unittest.skipUnless(platform.machine().lower() in ('x86_64', 'amd64'), 'x86 alternate syscall ABI required')
    def test_legacy_x86_syscall_abi_cannot_bypass_the_filter(self):
        from ivnative import CODE_OFFSET
        with tempfile.TemporaryDirectory() as temporary:
            binary = bytearray(compile_source('return 0;'))
            # 32-bit getpid via int 0x80 from a 64-bit program, then ud2 if
            # allowed. A native-only seccomp policy must kill this with SIGSYS.
            code = bytes.fromhex('b8 14 00 00 00 cd 80 0f 0b')
            binary[CODE_OFFSET:CODE_OFFSET + len(code)] = code
            program = Path(temporary) / 'legacy-abi'
            write_executable(program, bytes(binary))
            result = sandbox.run_isolated(program, capture_output=True)
            self.assertEqual(result.returncode, 128 + 31, result.stderr)

    def test_source_snapshot_cannot_change_and_is_read_only_inside_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            program = Path(temporary) / 'program'
            program.write_text('#!/usr/bin/python3\nprint("original")\n')
            program.chmod(0o755)
            with sandbox.prepared_command(program, [], 3) as (command, descriptors):
                program.write_text('#!/usr/bin/python3\nprint("replaced")\n')
                result = subprocess.run(command, pass_fds=descriptors, capture_output=True, timeout=3)
            self.assertEqual((result.returncode, result.stdout), (0, b'original\n'), result.stderr)
        self.assertTrue(self.probe('''import json
try:
    open('/app/program','wb').write(b'changed')
    denied=False
except OSError: denied=True
print(json.dumps(denied))
'''))

    def test_timeout_reaps_the_instance_and_descendants(self):
        code = "import os,time; print(os.readlink('/proc/self/ns/pid'),flush=True); child=os.fork(); time.sleep(30)"
        before = time.monotonic()
        result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', code], .3, capture_output=True)
        self.assertEqual(result.returncode, 124)
        self.assertLess(time.monotonic() - before, 3)
        namespace = result.stdout.decode().strip()
        self.assertTrue(namespace.startswith('pid:['), result.stderr)
        survivors = []
        for process in Path('/proc').iterdir():
            if process.name.isdigit():
                try:
                    if os.readlink(process / 'ns/pid') == namespace:
                        survivors.append(process.name)
                except OSError:
                    pass
        self.assertEqual(survivors, [])

    def test_captured_output_flood_is_bounded_and_reaps_the_instance(self):
        code = '''import os,threading,time
print(os.readlink('/proc/self/ns/pid'),flush=True)
ready=threading.Barrier(3)
def flood(fd,letter):
    ready.wait()
    while True: os.write(fd,letter*65536)
for fd,letter in ((1,b'x'),(2,b'y')):
    threading.Thread(target=flood,args=(fd,letter),daemon=True).start()
ready.wait()
time.sleep(30)
'''
        result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', code], 5, capture_output=True)
        self.assertEqual(result.returncode, 125, result.stderr[-512:])
        self.assertLessEqual(len(result.stdout)+len(result.stderr), isolation_scope.CAPTURE_BYTES+128)
        self.assertIn(b'output exceeded the 4 MiB capture limit', result.stderr[-128:])
        namespace = result.stdout.split(b'\n', 1)[0].decode()
        self.assertTrue(namespace.startswith('pid:['), result.stdout[:128])
        for process in Path('/proc').iterdir():
            if process.name.isdigit():
                try: current = os.readlink(process/'ns/pid')
                except OSError: continue
                self.assertNotEqual(current, namespace, 'output-flooding instance survived cleanup')
        self.assertEqual(sandbox.run_isolated(Path('/usr/bin/true'), capture_output=True).returncode, 0)

    def test_task_budget_applies_to_all_children_together(self):
        code = '''import errno,json,os,signal,time
children=[]
blocked=False
try:
    for _ in range(100):
        try: child=os.fork()
        except OSError as error:
            if error.errno != errno.EAGAIN: raise
            blocked=True
            break
        if child == 0:
            time.sleep(30)
            os._exit(0)
        children.append(child)
finally:
    for child in children: os.kill(child,signal.SIGKILL)
    for child in children: os.waitpid(child,0)
print(json.dumps({'children':len(children),'blocked':blocked}))
'''
        result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', code], 5,
            capture_output=True, budget=isolation_scope.ScopeBudget(tasks=16))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report['blocked'])
        self.assertGreater(report['children'], 0)
        self.assertLess(report['children'], 16)

    def test_other_host_threads_do_not_consume_the_instance_task_budget(self):
        stopped = threading.Event()
        threads = []
        try:
            for _ in range(300):
                thread = threading.Thread(target=stopped.wait)
                thread.start()
                threads.append(thread)
            source = ('import os\nchild=os.fork()\n'
                      'if child==0: os._exit(0)\n'
                      'os.waitpid(child,0)\nprint("fork-ok")')
            result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', source], capture_output=True)
            self.assertEqual((result.returncode, result.stdout), (0, b'fork-ok\n'), result.stderr)
        finally:
            stopped.set()
            for thread in threads:
                thread.join(timeout=1)

    def test_combined_child_memory_exhaustion_kills_only_the_instance(self):
        environment = isolation_scope.manager_environment()
        slice_name = 'app-invariantoomtest' + uuid.uuid4().hex + '.slice'
        result = isolation_scope.control(environment, 'start', slice_name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(lambda: isolation_scope.control(environment, 'stop', slice_name))
        result = isolation_scope.control(environment, 'set-property', '--runtime',
                                        slice_name, 'MemoryAccounting=yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = isolation_scope.control(environment, 'show', slice_name,
                                        '--property=ControlGroup', '--value')
        self.assertEqual(result.returncode, 0, result.stderr)
        relative = result.stdout.strip()
        self.assertTrue(relative.startswith('/') and Path(relative).name == slice_name)
        group = isolation_scope.CGROUP_ROOT / relative.lstrip('/')
        events = group / 'memory.events'
        before = dict(line.split() for line in events.read_text().splitlines())
        real_popen = subprocess.Popen

        def launch_in_private_slice(command, *arguments, **options):
            # All processes still run for real. Route only the launcher into
            # a unique parent whose OOM events survive child-scope collection.
            if command[0] == str(isolation_scope.SYSTEMD_RUN):
                command = [command[0], '--slice=' + slice_name, *command[1:]]
            return real_popen(command, *arguments, **options)

        code = '''import os,time
print(os.readlink('/proc/self/ns/pid'),flush=True)
for _ in range(3):
    if os.fork() == 0:
        memory=bytearray(24*1024*1024)
        for offset in range(0,len(memory),4096): memory[offset]=1
        time.sleep(30)
        os._exit(0)
time.sleep(30)
'''
        with patch.object(isolation_scope.subprocess, 'Popen', side_effect=launch_in_private_slice):
            result = sandbox.run_isolated(Path('/usr/bin/python3'), ['-c', code], 5,
                capture_output=True, budget=isolation_scope.ScopeBudget(memory=64*1024*1024))
        after = dict(line.split() for line in events.read_text().splitlines())
        self.assertGreater(int(after['oom_group_kill']), int(before['oom_group_kill']))
        self.assertNotIn(result.returncode, (0, 124, 125), result.stderr)
        self.assertFalse(isolation_scope.populated(group), 'OOM instance is still populated')
        namespace = result.stdout.decode().strip()
        self.assertTrue(namespace.startswith('pid:['), result.stderr)
        survivors=namespace_survivors(namespace)
        self.assertFalse(survivors,'memory-killed child survived teardown: '+repr(survivors))
        # A subsequent unrelated instance must still be available.
        self.assertEqual(sandbox.run_isolated(Path('/usr/bin/true'), capture_output=True).returncode, 0)

    @unittest.skipUnless(platform.machine().lower() in ('x86_64', 'amd64'), 'native x86-64 compiler required')
    def test_both_native_languages_run_inside_the_boundary(self):
        cases = [('print("isolated high"); print(6*7);', 'high', b'isolated high\n42\n'),
                 ('push 6\npush 7\nmul\nprint\npush 0\nexit', 'low', b'42\n')]
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'native'
            for source, language, expected in cases:
                write_executable(output, compile_source(source, language))
                result = sandbox.run_isolated(output, capture_output=True)
                self.assertEqual((result.returncode, result.stdout), (0, expected), result.stderr)

    @unittest.skipUnless(platform.machine().lower() in ('x86_64', 'amd64'), 'native x86-64 compiler required')
    def test_public_cli_entrypoints_preserve_the_boundary(self):
        command = [sys.executable, str(ROOT / 'app/cli.py'), 'sandbox', '--timeout', '3',
                   '/usr/bin/python3', '--', '-c', 'import os; print(os.environ.get("SSH_AUTH_SOCK"))']
        with patch.dict(os.environ, {'SSH_AUTH_SOCK': '/tmp/must-not-cross'}):
            result = subprocess.run(command, capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout), (0, b'None\n'), result.stderr)
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / 'program.iv'
            source.write_text('print("isolated compiler CLI"); print(42);')
            result = subprocess.run([sys.executable, str(ROOT / 'app/ivcompiler.py'), 'run', str(source),
                                     '--isolated', '--timeout', '3'], capture_output=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout), (0, b'isolated compiler CLI\n42\n'), result.stderr)
