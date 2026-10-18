"""Real selected-directory IO through the owned, attested private worker."""
import hashlib
import os
from pathlib import Path
import platform
import secrets
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_PROJECT_WORKER_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'
sys.path.insert(0, str(LIBRARY))
if platform.system() == 'Linux':
    import project_worker_host as host
    from isolation_scope import populated, verify_kernel_budget
    from project_channel import ProjectRequest
    from project_store import ProjectStoreError, RECOVERY
    from sandbox import memory_file, seal


class ProjectWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if platform.system() != 'Linux' or os.getuid() == 0:
            raise unittest.SkipTest('ordinary Linux user with systemd scopes required')
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if fixture:
            replacement = patch('project_worker_host.LIBRARY', Path(fixture))
            replacement.start()
            cls.addClassCleanup(replacement.stop)
        elif not REQUIRE_INSTALLED:
            raise unittest.SkipTest('root-owned worker fixture required')
        if REQUIRE_INSTALLED:
            for name in (*host.MODULES, 'scope_lease.py', 'project_worker_host.py'):
                path = LIBRARY/name
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                        or hashlib.sha256(path.read_bytes()).digest()
                           != hashlib.sha256((ROOT/'app'/name).read_bytes()).digest()):
                    raise RuntimeError('The installed project worker differs from verified source: '+name)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.project = self.base/'project'
        (self.project/'src').mkdir(parents=True)
        (self.project/'src/main.iv').write_bytes(b'print(42);\n')
        (self.base/'outside.txt').write_bytes(b'outside unchanged')
        self.workspace_tmp = tempfile.TemporaryDirectory(prefix='invariant-worker-workspace-', dir='/dev/shm')
        self.addCleanup(self.workspace_tmp.cleanup)
        self.workspace = Path(self.workspace_tmp.name)
        self.fds = [os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                    for path in (self.project, self.workspace)]
        self.addCleanup(lambda: [os.close(fd) for fd in self.fds])

    def worker(self, *, editable=True, start=True):
        worker = host.ProjectWorker(*self.fds, editable=editable)
        self.addCleanup(worker.close)
        if start:
            worker.start()
        return worker

    def revision(self, worker, name='src/main.iv'):
        with ProjectRequest('revision', name, secrets.token_hex(32)) as request:
            reply = worker.request(request)
        self.assertTrue(reply['ok'], reply)
        return reply['revision']

    def save(self, worker, data, revision, name='src/main.iv'):
        descriptor = memory_file('worker-test-save')
        os.write(descriptor, data)
        seal(descriptor)
        with ProjectRequest('save', name, secrets.token_hex(32), revision, len(data), descriptor) as request:
            return worker.request(request)

    def test_real_copy_save_close_and_fresh_session_reopen(self):
        worker = self.worker()
        self.assertEqual(worker.copy().files, 1)
        self.assertEqual((self.workspace/'src/main.iv').read_bytes(), b'print(42);\n')
        before = self.revision(worker)
        receipt = self.save(worker, b'print(99);\n', before)
        self.assertTrue(receipt['ok'], receipt)
        self.assertNotEqual(receipt['revision'], before)
        self.assertEqual((self.project/'src/main.iv').read_bytes(), b'print(99);\n')
        self.assertEqual((self.project/RECOVERY/('version-'+receipt['recovery'])).read_bytes(), b'print(42);\n')
        group = worker.lease.group
        worker.close()
        self.assertFalse(populated(group))
        # A fresh worker has independent state and copies the acknowledged file.
        (self.workspace/'src/main.iv').unlink()
        (self.workspace/'src').rmdir()
        with host.ProjectWorker(*self.fds) as fresh:
            fresh.copy()
            self.assertEqual((self.workspace/'src/main.iv').read_bytes(), b'print(99);\n')
        self.assertEqual((self.base/'outside.txt').read_bytes(), b'outside unchanged')

    def test_kernel_controls_namespaces_and_no_original_directory_handles(self):
        worker = self.worker(start=False)
        verify = worker._verify
        observed = []

        def check_blocked(control):
            verify(control)
            observed.extend(stat.S_ISDIR(entry.stat().st_mode) for entry in (worker.peer.proc/'fd').iterdir())

        with patch.object(worker, '_verify', side_effect=check_blocked):
            worker.start()
        self.assertEqual(observed, [False]*4)
        verify_kernel_budget(worker.lease.group, host.BUDGET)
        proof = worker.resource_evidence()
        self.assertTrue(proof['verified'])
        self.assertEqual(Path(proof['worker_scope']).parent.as_posix(), proof['group'])
        proc = worker.peer.proc
        root = proc/'root'
        self.assertFalse((root/self.base.relative_to('/')).exists())
        self.assertFalse((root/'project/../outside.txt').exists())
        self.assertFalse((root/'workspace/../outside.txt').exists())
        self.assertFalse((root/'sys').exists())
        self.assertFalse((root/'run').exists())
        self.assertFalse((root/'home').exists())
        self.assertEqual(list((root/'usr/local').iterdir()), [])
        self.assertEqual([name for name in os.listdir(root/'proc') if name.isdigit()], ['1'])

    def test_read_only_grant_refuses_save_and_creates_no_recovery(self):
        worker = self.worker(editable=False)
        worker.copy()
        reply = self.save(worker, b'changed', self.revision(worker))
        self.assertFalse(reply['ok'])
        self.assertFalse((self.project/RECOVERY).exists())
        self.assertEqual((self.project/'src/main.iv').read_bytes(), b'print(42);\n')

    def test_default_policy_refusal_precedes_worker_code_and_process_creation(self):
        from isolation_scope import ScopeError
        before = len(os.listdir('/proc/self/fd'))
        worker = host.ProjectWorker(*self.fds)
        with patch('project_worker_host.prepare_programming_group', side_effect=ScopeError('policy refused')), \
                patch('project_worker_host._open_root_file') as snapshot, \
                patch('project_worker_host.ScopeLease') as lease:
            with self.assertRaisesRegex(ScopeError, 'policy refused'):
                worker.start()
            snapshot.assert_not_called()
            lease.assert_not_called()
        self.assertTrue(worker.closed)
        self.assertIsNone(worker.lease)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(list(self.workspace.iterdir()), [])

    def test_changed_shared_limit_refuses_io_and_cleans_only_its_worker(self):
        from isolation_scope import ScopeError
        worker = self.worker()
        parent = worker.aggregate
        sibling = self.worker(editable=False)
        group = worker.lease.group
        path = parent.group/'pids.max'
        original = path.read_text()
        try:
            path.write_text(str(parent.policy.tasks+1)+'\n')
            with self.assertRaisesRegex(ScopeError, 'pids.max'):
                worker.copy()
            self.assertTrue(worker.closed)
            self.assertFalse(populated(group))
            self.assertTrue(populated(sibling.lease.group))
            self.assertEqual(list(self.workspace.iterdir()), [])
        finally:
            path.write_text(original)
        sibling.copy()
        self.assertEqual((self.workspace/'src/main.iv').read_bytes(), b'print(42);\n')
        parent.verify()

    def test_outside_change_keeps_original_revision_and_refuses_overwrite(self):
        worker = self.worker()
        worker.copy()
        before = self.revision(worker)
        (self.project/'src/main.iv').write_bytes(b'another editor changed this')
        self.assertEqual(self.revision(worker), before)
        reply = self.save(worker, b'my edit', before)
        self.assertEqual(reply['error'], 'conflict')
        self.assertEqual((self.project/'src/main.iv').read_bytes(), b'another editor changed this')

    def test_refused_attestation_does_no_project_work_and_cleans_scope(self):
        worker = self.worker(start=False)
        with patch.object(worker, '_verify', side_effect=ProjectStoreError('refused actual worker')):
            with self.assertRaisesRegex(ProjectStoreError, 'refused actual'):
                worker.start()
        self.assertFalse((self.project/RECOVERY).exists())
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.assertFalse(populated(worker.lease.group))

    def test_actual_shared_network_namespace_is_refused_before_project_work(self):
        worker = self.worker(start=False)
        command = worker._command

        def shared_network(*args):
            result = command(*args)
            result.remove('--unshare-net')
            return result

        with patch.object(worker, '_command', side_effect=shared_network):
            with self.assertRaisesRegex(ProjectStoreError, 'namespace is shared: net'):
                worker.start()
        self.assertFalse((self.project/RECOVERY).exists())
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.assertFalse(populated(worker.lease.group))

    def test_actual_writable_root_is_refused_before_project_work(self):
        worker = self.worker(start=False)
        command = worker._command

        def writable_root(*args):
            result = command(*args)
            index = result.index('--remount-ro', result.index('/opt/invariant/'+host.MODULES[-1]))
            self.assertEqual(result[index+1], '/')
            del result[index:index+2]
            return result

        with patch.object(worker, '_command', side_effect=writable_root):
            with self.assertRaisesRegex(ProjectStoreError, 'root is writable'):
                worker.start()
        self.assertFalse((self.project/RECOVERY).exists())
        self.assertFalse(populated(worker.lease.group))

    def test_user_owned_worker_modules_are_refused_before_starting_a_scope(self):
        worker = self.worker(start=False)
        with patch('project_worker_host.LIBRARY', self.project):
            with self.assertRaises(ValueError):
                worker.start()
        self.assertIsNone(worker.lease)
        self.assertFalse((self.project/RECOVERY).exists())

    def test_stopped_worker_request_deadline_kills_the_whole_scope(self):
        worker = self.worker()
        worker.copy()
        group = worker.lease.group
        signal.pidfd_send_signal(worker.peer.descriptor, signal.SIGSTOP)
        started = time.monotonic()
        with ProjectRequest('revision', 'src/main.iv', secrets.token_hex(32)) as request:
            with self.assertRaises(TimeoutError):
                worker.request(request, timeout=.15)
        self.assertLess(time.monotonic()-started, 5)
        self.assertFalse(populated(group))
        self.assertTrue(worker.closed)

    def test_symlink_outside_project_is_refused_without_following_it(self):
        (self.project/'outside-link').symlink_to(self.base/'outside.txt')
        worker = self.worker()
        with self.assertRaises(ProjectStoreError):
            worker.copy()
        self.assertEqual((self.base/'outside.txt').read_bytes(), b'outside unchanged')
        self.assertFalse((self.project/RECOVERY).exists())

    def test_constructor_clones_picker_handles_and_preserves_renamed_selection(self):
        worker = self.worker(start=False)
        moved = self.base/'renamed-selected'
        self.project.rename(moved)
        self.project.mkdir()
        (self.project/'keep').write_bytes(b'unselected')
        worker.start()
        worker.copy()
        self.assertEqual((self.workspace/'src/main.iv').read_bytes(), b'print(42);\n')
        reply = self.save(worker, b'print(7);\n', self.revision(worker))
        self.assertTrue(reply['ok'], reply)
        self.assertEqual((moved/'src/main.iv').read_bytes(), b'print(7);\n')
        self.assertEqual((self.project/'keep').read_bytes(), b'unselected')

    def test_worker_filter_denies_process_network_injection_and_namespace_syscalls(self):
        code = r'''
import ctypes,errno,os,sys
sys.path.insert(0,'/opt/invariant')
from project_worker import install_filter
library=ctypes.CDLL('libseccomp.so.2',use_errno=True)
library.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
library.seccomp_syscall_resolve_name.restype=ctypes.c_int
names=('fork','socket','execve','mount','unshare','ptrace','process_vm_writev','pidfd_getfd')
numbers=[library.seccomp_syscall_resolve_name(name.encode()) for name in names]
assert all(number>=0 for number in numbers)
libc=ctypes.CDLL(None,use_errno=True)
libc.syscall.restype=ctypes.c_long
install_filter()
for name,number in zip(names,numbers):
    ctypes.set_errno(0)
    result=libc.syscall(ctypes.c_long(number),*[ctypes.c_long(0)]*6)
    if name=='fork' and result==0: os._exit(98)
    assert result==-1 and ctypes.get_errno()==errno.EPERM,(name,result,ctypes.get_errno())
print('WORKER_SYSCALL_POLICY_PASSED')
'''
        result = subprocess.run(['/usr/bin/bwrap', '--ro-bind', '/usr', '/usr',
            '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
            '--ro-bind', str(host.LIBRARY), '/opt/invariant', '--proc', '/proc', '--dev', '/dev',
            '--unshare-user', '--unshare-pid', '--unshare-net', '--cap-drop', 'ALL',
            '--', '/usr/bin/python3', '-I', '-c', code], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), b'WORKER_SYSCALL_POLICY_PASSED')


if __name__ == '__main__':
    unittest.main()
