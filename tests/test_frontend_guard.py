"""Actual same-namespace child injection and ancestor inspection checks."""
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import struct
import stat
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_FRONTEND_GUARD_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'

ATTACKER = r'''
import ctypes,errno,json,os,sys
pid,address,target_fd=int(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3])
libc=ctypes.CDLL(None,use_errno=True)
class Vector(ctypes.Structure):
    _fields_=[('base',ctypes.c_void_p),('length',ctypes.c_size_t)]
local=ctypes.create_string_buffer(32)
source=Vector(address,32)
destination=Vector(ctypes.addressof(local),32)
libc.process_vm_readv.argtypes=[ctypes.c_int,ctypes.POINTER(Vector),ctypes.c_ulong,
                              ctypes.POINTER(Vector),ctypes.c_ulong,ctypes.c_ulong]
libc.process_vm_readv.restype=ctypes.c_ssize_t
ctypes.set_errno(0)
read=libc.process_vm_readv(pid,ctypes.byref(destination),1,ctypes.byref(source),1,0)
read_errno=ctypes.get_errno()
libc.process_vm_writev.argtypes=libc.process_vm_readv.argtypes
libc.process_vm_writev.restype=ctypes.c_ssize_t
ctypes.set_errno(0)
write=libc.process_vm_writev(pid,ctypes.byref(destination),1,ctypes.byref(source),1,0)
write_errno=ctypes.get_errno()
libc.ptrace.argtypes=[ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,ctypes.c_void_p]
libc.ptrace.restype=ctypes.c_long
ctypes.set_errno(0)
trace=libc.ptrace(16,pid,None,None)
trace_errno=ctypes.get_errno()
if trace==0:
    os.waitpid(pid,os.WUNTRACED)
    assert libc.ptrace(17,pid,None,None)==0
library=ctypes.CDLL('libseccomp.so.2',use_errno=True)
library.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
library.seccomp_syscall_resolve_name.restype=ctypes.c_int
number=library.seccomp_syscall_resolve_name(b'pidfd_getfd')
assert number>=0
pidfd=os.pidfd_open(pid)
libc.syscall.restype=ctypes.c_long
ctypes.set_errno(0)
copied=libc.syscall(ctypes.c_long(number),ctypes.c_long(pidfd),ctypes.c_long(target_fd),ctypes.c_long(0))
copied_errno=ctypes.get_errno()
if copied>=0: os.close(copied)
os.close(pidfd)
print(json.dumps({'read':read,'read_errno':read_errno,'write':write,'write_errno':write_errno,
                 'trace':trace,'trace_errno':trace_errno,'copied':copied,'copied_errno':copied_errno}))
'''

VICTIM = r'''
import ctypes,errno,json,os,socket,subprocess,sys
sys.path.insert(0,'/opt/invariant')
from frontend_guard import harden_frontend
attacker=sys.argv[1]
libc=ctypes.CDLL(None,use_errno=True)
libc.prctl.argtypes=[ctypes.c_int,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong]
libc.prctl.restype=ctypes.c_int
# Deliberately grant Yama's debugger exception before the positive control.
# Nondumpability must protect the frontend even with this existing exception.
result=libc.prctl(0x59616d61,ctypes.c_ulong(-1).value,0,0,0)  # PR_SET_PTRACER_ANY
assert result==0 or ctypes.get_errno()==errno.EINVAL
secret=ctypes.create_string_buffer(b'FRONTEND_PRIVATE_MEMORY'.ljust(32,b'!'))
fd=os.open('/tmp/protected-draft',os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC,0o600)
os.write(fd,b'kept private')
def probe():
    result=subprocess.run(['/usr/bin/python3','-I','-c',attacker,str(os.getpid()),
        str(ctypes.addressof(secret)),str(fd)],capture_output=True,text=True,timeout=8)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)
before=probe()
assert before['read']==32 and before['write']==32 and before['trace']==0,before
harden_frontend()
assert libc.prctl(3,0,0,0,0)==0
after=probe()
assert all(after[name]==-1 and after[name+'_errno']==errno.EPERM
           for name in ('read','write','trace','copied')),after
assert secret.raw.startswith(b'FRONTEND_PRIVATE_MEMORY')
print(json.dumps({'before':before,'after':after}),flush=True)
if len(sys.argv)>2:
    connection=socket.socket(fileno=int(sys.argv[2]))
    connection.send(b'protected')
    assert connection.recv(1)==b'G'
os.close(fd)
'''


@unittest.skipUnless(platform.system() == 'Linux' and hasattr(os, 'getuid') and os.getuid() != 0,
                     'ordinary Linux user and real process-protection checks required')
class FrontendGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Path('/usr/bin/bwrap').is_file():
            if REQUIRE_INSTALLED:
                raise RuntimeError('The required frontend protection backend is unavailable.')
            raise unittest.SkipTest('bubblewrap required for actual namespace protection checks')
        probe = subprocess.run(['/usr/bin/bwrap', '--ro-bind', '/usr', '/usr',
            '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
            '--unshare-user', '--', '/usr/bin/true'], capture_output=True, timeout=5)
        if probe.returncode:
            if REQUIRE_INSTALLED:
                raise RuntimeError('The required frontend namespace backend could not run: '+probe.stderr.decode(errors='replace'))
            raise unittest.SkipTest('the actual user-namespace backend is unavailable in this environment')
        if REQUIRE_INSTALLED:
            path = LIBRARY/'frontend_guard.py'
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                    or hashlib.sha256(path.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app/frontend_guard.py').read_bytes()).digest()):
                raise RuntimeError('The OS-owned frontend protection differs from verified source.')

    def command(self, *extra):
        return ['/usr/bin/bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
                '--symlink', 'usr/lib64', '/lib64', '--ro-bind', str(LIBRARY), '/opt/invariant',
                '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--unshare-user',
                '--unshare-pid', '--cap-drop', 'ALL', '--', '/usr/bin/python3', '-I', '-c', VICTIM,
                ATTACKER, *extra]

    def test_child_memory_write_read_ptrace_and_descriptor_theft_denied_after_hardening(self):
        result = subprocess.run(self.command(), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)
        self.assertEqual(evidence['before']['read'], 32)
        self.assertEqual(evidence['after']['write_errno'], 1)

    def test_trusted_ancestor_can_still_inspect_private_root_after_hardening(self):
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(parent.close)
        self.addCleanup(child.close)
        parent.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        parent.settimeout(15)
        process = subprocess.Popen(self.command(str(child.fileno())), pass_fds=(child.fileno(),),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            child.close()
            data, ancillary, flags, _ = parent.recvmsg(16, socket.CMSG_SPACE(12))
            self.assertEqual(data, b'protected')
            self.assertEqual(flags, 0)
            self.assertEqual(len(ancillary), 1)
            self.assertEqual(ancillary[0][:2], (socket.SOL_SOCKET, socket.SCM_CREDENTIALS))
            pid, uid, gid = struct.unpack('=iII', ancillary[0][2])
            self.assertEqual((uid, gid), (os.getuid(), os.getgid()))
            self.assertEqual((Path('/proc')/str(pid)/'root/tmp/protected-draft').read_bytes(), b'kept private')
            parent.send(b'G')
            output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(json.loads(output)['after']['trace_errno'], 1)
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)
