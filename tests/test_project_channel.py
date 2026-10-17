"""Real per-message process identity and sealed-FD project transport checks."""
import json
import hashlib
import os
from pathlib import Path
import platform
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REQUIRE_INSTALLED = os.environ.get('INVARIANT_REQUIRE_PROJECT_CHANNEL_TESTS') == '1'
LIBRARY = Path('/usr/lib/invariant') if REQUIRE_INSTALLED else ROOT/'app'
if platform.system() == 'Linux':
    sys.path.insert(0, str(LIBRARY))
    import project_channel as transport
    from launch_peer import LaunchPeer, LaunchPeerError
    from project_channel import ProjectChannelError, receive_request
    from project_store import ProjectStore

CLIENT = r'''
import array,fcntl,json,os,socket,struct,subprocess,sys
path,mode,metadata=sys.argv[1:4]
sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM if mode=='stream' else socket.SOCK_SEQPACKET)
sock.settimeout(5)
sock.connect(path)
contents=b'authenticated project contents\n'
handles=[]
kind=[]
seal=fcntl.F_SEAL_SEAL|fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK
if mode in ('sealed','offset','unsealed','partial','mismatch','oversize','extra','many'):
    for _ in range(6 if mode=='many' else 2 if mode=='extra' else 1):
        fd=os.memfd_create('project-channel-test',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
        os.write(fd,contents)
        if mode=='oversize': os.ftruncate(fd,16*1024*1024+1)
        if mode!='unsealed': fcntl.fcntl(fd,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE if mode=='partial' else seal)
        if mode=='offset': os.lseek(fd,len(contents),os.SEEK_SET)
        handles.append(fd)
elif mode=='file':
    handles.append(os.open(sys.argv[4],os.O_RDONLY|os.O_CLOEXEC))
elif mode=='pipe':
    reader,writer=os.pipe2(os.O_CLOEXEC)
    handles.append(reader)
    os.close(writer)
if handles: kind=[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',handles))]
if mode=='fork':
    pid=os.fork()
    if pid==0:
        sock.sendmsg([metadata.encode()])
        os._exit(0)
    os.waitpid(pid,0)
elif mode=='spoof':
    pid=os.fork()
    if pid==0:
        try:
            sock.sendmsg([metadata.encode()],[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,
                struct.pack('=iII',os.getppid(),os.getuid(),os.getgid()))])
        except OSError as error:
            if error.errno!=1: raise
            print('KERNEL_FORGERY_REFUSED',flush=True)
        else: raise AssertionError('kernel allowed unprivileged parent PID forgery')
        os._exit(0)
    _,status=os.waitpid(pid,0)
    if status: raise AssertionError('forgery child failed')
    sock.sendmsg([metadata.encode()])
elif mode=='namespacespoof':
    code="""import errno,os,socket,struct,sys
status=dict(line.split(":",1) for line in open("/proc/self/status") if ":" in line)
assert int(status["CapEff"].strip(),16)&(1<<21),"namespace admin capability was not present"
connection=socket.socket(fileno=int(sys.argv[3]))
try:
    connection.sendmsg([sys.argv[2].encode()],[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,
        struct.pack("=iII",int(sys.argv[1]),os.getuid(),os.getgid()))])
except OSError as error:
    assert error.errno in (errno.EPERM,errno.ESRCH),error
    print("NAMESPACE_FORGERY_REFUSED",flush=True)
else: raise AssertionError("namespace administrator forged the ancestor frontend PID")
"""
    result=subprocess.run(['/usr/bin/bwrap','--ro-bind','/','/','--dev','/dev','--unshare-user',
        '--uid','0','--gid','0','--cap-add','CAP_SYS_ADMIN','--unshare-pid',
        '--',sys.executable,'-I','-c',code,str(os.getpid()),metadata,str(sock.fileno())],
        pass_fds=(sock.fileno(),),capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    print(result.stdout,end='',flush=True)
    sock.sendmsg([metadata.encode()])
else:
    sock.sendmsg([metadata.encode()],kind)
for fd in handles: os.close(fd)
if mode!='exit':
    try: sock.recv(16)
    except (ConnectionResetError,BrokenPipeError): pass
sock.close()
'''


@unittest.skipUnless(platform.system() == 'Linux' and hasattr(os,'getuid') and os.getuid() != 0,
                     'ordinary Linux user and kernel Unix credentials required')
class ProjectChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if REQUIRE_INSTALLED:
            installed = LIBRARY/'project_channel.py'
            info = installed.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                    or Path(transport.__file__) != installed
                    or hashlib.sha256(installed.read_bytes()).digest()
                       != hashlib.sha256((ROOT/'app/project_channel.py').read_bytes()).digest()):
                raise RuntimeError('The installed OS-owned project transport does not match verified source.')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.endpoint = self.root/'channel'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.endpoint))
        self.endpoint.chmod(0o600)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.processes = []
        self.addCleanup(self.cleanup_processes)
        self.identity = secrets.token_hex(32)

    def cleanup_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)

    def metadata(self, save=False, **changes):
        result = {'v':1, 'op':'save' if save else 'revision', 'path':'src/main.iv', 'id':self.identity}
        if save:
            result.update(revision=None, size=len(b'authenticated project contents\n'))
        result.update(changes)
        return json.dumps(result,separators=(',',':'))

    def connect(self, mode='revision', metadata=None):
        if metadata is None:
            metadata = self.metadata(save=mode not in ('revision','fork','spoof','exit','stream'))
        regular = self.root/'regular-file'
        regular.write_bytes(b'authenticated project contents\n')
        process = subprocess.Popen([sys.executable, '-I', '-c', CLIENT, str(self.endpoint), mode,
                                    metadata, str(regular)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(process)
        peer = LaunchPeer(process.pid,os.pidfd_open(process.pid))
        self.addCleanup(peer.close)
        connection,_ = self.listener.accept()
        connection.settimeout(2)
        self.addCleanup(connection.close)
        return connection,peer,process

    def finish(self, connection, process):
        connection.send(b'OK')
        output,error = process.communicate(timeout=5)
        self.assertEqual(process.returncode,0,error.decode(errors='replace'))
        return output

    def test_owned_frontend_revision_message_has_no_descriptor(self):
        connection,peer,process = self.connect()
        with receive_request(connection,peer) as request:
            self.assertEqual((request.operation,request.path,request.request_id),('revision','src/main.iv',self.identity))
            self.assertEqual(request.descriptor,-1)
        self.finish(connection,process)

    def test_checkpoint_accepts_only_the_authenticated_frontend_and_no_target_fields_or_handles(self):
        value = {'v':1,'op':'quiesce','id':self.identity}
        connection,peer,process = self.connect('revision',json.dumps(value))
        with receive_request(connection,peer) as request:
            self.assertEqual((request.operation,request.path,request.descriptor),('quiesce','',-1))
        self.finish(connection,process)
        for field in ('path','pid','scope','command','revision'):
            connection,peer,process = self.connect('revision',json.dumps(dict(value,**{field:'target'})))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            self.finish(connection,process)
        for mode in ('sealed','fork'):
            connection,peer,process = self.connect(mode,json.dumps(value))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            self.finish(connection,process)

    def test_drafts_require_exact_metadata_sealed_bytes_and_the_actual_frontend_sender(self):
        data=b'authenticated project contents\n'
        value={'v':1,'op':'draft','path':'main.iv','id':self.identity,'size':len(data),
               'sequence':1,'sha256':hashlib.sha256(data).hexdigest()}
        connection,peer,process=self.connect('sealed',json.dumps(value))
        with receive_request(connection,peer) as request:
            self.assertEqual(request.operation,'draft')
            self.assertEqual(request.contents(),data)
            self.assertEqual(request.sequence,1)
        self.finish(connection,process)
        for changed in ({'sequence':True},{'sequence':0},{'size':2*1024*1024+1},
                        {'sha256':'invalid'},{'mode':0o600},{'revision':None},{'namespace':'chosen-by-app'}):
            connection,peer,process=self.connect('sealed',json.dumps(value | changed))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            self.finish(connection,process)
        for mode in ('revision','unsealed','fork'):
            connection,peer,process=self.connect(mode,json.dumps(value))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            self.finish(connection,process)
    def test_tree_operations_keep_exact_fields_revisions_and_descriptor_rules(self):
        for operation in ('mkdir', 'remove', 'rmdir'):
            value = {'v':1,'op':operation,'path':'src/item','id':self.identity}
            if operation != 'mkdir':
                value['revision'] = 'a'*64
            connection, peer, process = self.connect('revision', json.dumps(value))
            with receive_request(connection, peer) as request:
                self.assertEqual(request.operation, operation)
                self.assertEqual(request.descriptor, -1)
                self.assertEqual(request.revision, None if operation == 'mkdir' else 'a'*64)
            self.finish(connection, process)
            connection, peer, process = self.connect('sealed', json.dumps(value))
            baseline = len(os.listdir('/proc/self/fd'))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection, peer)
            self.assertEqual(len(os.listdir('/proc/self/fd')), baseline)
            self.finish(connection, process)

    def test_new_permission_fields_cannot_smuggle_privileges_or_untyped_values(self):
        for mode in (0o4755, 0o2755, -1, True, None, 0):
            value = json.loads(self.metadata(True))
            value['mode'] = mode
            connection, peer, process = self.connect('sealed', json.dumps(value))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection, peer)
            self.finish(connection, process)
        for operation in ('remove','rmdir'):
            for revision in (None, 'short', True):
                value = {'v':1,'op':operation,'path':'src/item','id':self.identity,'revision':revision}
                connection, peer, process = self.connect('revision', json.dumps(value))
                with self.assertRaises(ProjectChannelError):
                    receive_request(connection, peer)
                self.finish(connection, process)
        value = json.loads(self.metadata(True))
        value['mode'] = 0o750
        connection, peer, process = self.connect('sealed', json.dumps(value))
        with receive_request(connection, peer) as request:
            self.assertEqual(request.mode, 0o750)
        self.finish(connection, process)

    def test_ready_handshake_is_explicit_and_cannot_be_used_as_a_file_operation(self):
        metadata = json.dumps({'v': 1, 'op': 'ready', 'id': self.identity})
        connection, peer, process = self.connect('revision', metadata)
        with receive_request(connection, peer, ready=True) as request:
            self.assertEqual((request.operation, request.path, request.request_id), ('ready', '', self.identity))
            self.assertEqual(request.descriptor, -1)
        self.finish(connection, process)
        connection, peer, process = self.connect('revision', metadata)
        with self.assertRaises(ProjectChannelError):
            receive_request(connection, peer)
        self.finish(connection, process)

    def test_fully_sealed_contents_are_received_with_close_on_exec(self):
        connection,peer,process = self.connect('sealed')
        with receive_request(connection,peer) as request:
            descriptor = request.descriptor
            self.assertFalse(os.get_inheritable(descriptor))
            self.assertEqual(request.contents(),b'authenticated project contents\n')
        with self.assertRaises(OSError):
            os.fstat(descriptor)
        self.finish(connection,process)

    def test_sender_file_offset_cannot_change_the_received_contents(self):
        connection,peer,process = self.connect('offset')
        with receive_request(connection,peer) as request:
            self.assertEqual(request.contents(),b'authenticated project contents\n')
        self.finish(connection,process)

    def test_authenticated_contents_save_through_the_selected_store(self):
        project = self.root/'project'
        (project/'src').mkdir(parents=True)
        (project/'src/main.iv').write_bytes(b'original')
        with ProjectStore(project,writable=True) as store:
            revision = store.read_file('src/main.iv').revision
            connection,peer,process = self.connect('sealed',self.metadata(True,revision=revision))
            with receive_request(connection,peer) as request:
                receipt = store.save_file(request.path,request.contents(),request.revision,request.request_id)
            self.assertTrue(receipt.recovery_id)
            self.assertEqual((project/'src/main.iv').read_bytes(),b'authenticated project contents\n')
            self.finish(connection,process)
        # This tests transport +storage only, not approved app/scope/UI policy.

    def test_unsealed_partial_regular_and_pipe_descriptors_are_refused(self):
        for mode in ('unsealed','partial','file','pipe','mismatch','oversize','extra','many'):
            metadata = self.metadata(True,size=0) if mode in ('pipe','mismatch') else self.metadata(True)
            with self.subTest(mode=mode):
                connection,peer,process = self.connect(mode,metadata)
                with self.assertRaises(ProjectChannelError):
                    receive_request(connection,peer)
                connection.close()
                process.communicate(timeout=5)

    def test_truncated_metadata_with_rights_never_leaks_received_descriptors(self):
        for _ in range(8):
            connection,peer,process = self.connect('many',self.metadata(True)+' '*8193)
            before = len(os.listdir('/proc/self/fd'))
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            self.assertEqual(len(os.listdir('/proc/self/fd')),before)
            connection.close()
            process.communicate(timeout=5)

    def test_fork_inherited_connection_cannot_use_the_original_frontend_identity(self):
        connection,peer,process = self.connect('fork')
        with self.assertRaisesRegex(ProjectChannelError,'another process'):
            receive_request(connection,peer)
        connection.close()
        process.communicate(timeout=5)

    def test_unprivileged_sender_cannot_forge_its_parents_pid(self):
        connection,peer,process = self.connect('spoof')
        with receive_request(connection,peer) as request:
            self.assertEqual(request.operation,'revision')
        self.assertIn(b'KERNEL_FORGERY_REFUSED',self.finish(connection,process))

    @unittest.skipUnless(shutil.which('bwrap'), 'real nested user/PID namespace required')
    def test_namespace_administrator_cannot_forge_the_ancestor_frontend_pid(self):
        connection,peer,process = self.connect('namespacespoof',self.metadata())
        try:
            with receive_request(connection,peer) as request:
                self.assertEqual(request.operation,'revision')
        except (ProjectChannelError,TimeoutError):
            connection.close()
            output,error=process.communicate(timeout=5)
            self.fail('Namespace attack client failed: '+repr((process.returncode,output,error)))
        self.assertIn(b'NAMESPACE_FORGERY_REFUSED',self.finish(connection,process))

    def test_revision_messages_cannot_smuggle_a_descriptor(self):
        connection,peer,process = self.connect('sealed',self.metadata())
        with self.assertRaises(ProjectChannelError):
            receive_request(connection,peer)
        connection.close()
        process.communicate(timeout=5)

    def test_stream_socket_has_no_message_boundary_fallback(self):
        self.listener.close()
        self.endpoint.unlink()
        self.listener = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.endpoint))
        self.listener.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
        self.listener.listen(1)
        self.listener.settimeout(5)
        connection,peer,process = self.connect('stream',self.metadata())
        with self.assertRaises(ProjectChannelError):
            receive_request(connection,peer)
        connection.close()
        process.communicate(timeout=5)

    def test_duplicate_nonfinite_unsupported_and_traversal_metadata_are_refused(self):
        cases = [self.metadata()[:-1]+',"op":"revision"}',
                 self.metadata(True).replace('null','NaN'), self.metadata(op='execute'),
                 self.metadata(v=True), self.metadata(path='../escape'), self.metadata(path='/etc/passwd'),
                 self.metadata(path='src//file'), self.metadata(path='bad\nname'),
                 self.metadata(id='short'), '[]', '['*2000+']'*2000]
        for metadata in cases:
            with self.subTest(metadata=metadata[:80]):
                connection,peer,process = self.connect('revision',metadata)
                with self.assertRaises(ProjectChannelError):
                    receive_request(connection,peer)
                connection.close()
                process.communicate(timeout=5)

    def test_required_credentials_and_receive_deadline_cannot_be_disabled(self):
        for mode in ('credentials','deadline'):
            connection,peer,process = self.connect()
            if mode=='credentials':
                connection.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,0)
            else:
                connection.settimeout(None)
            with self.assertRaises(ProjectChannelError):
                receive_request(connection,peer)
            connection.close()
            process.communicate(timeout=5)

    def test_wrong_pid_reference_and_exited_frontend_are_refused(self):
        connection,peer,process = self.connect()
        original = peer.pid
        peer.pid += 1
        with self.assertRaisesRegex(ProjectChannelError,'reference'):
            receive_request(connection,peer)
        peer.pid = original
        connection.close()
        process.communicate(timeout=5)
        connection,peer,process = self.connect('exit')
        process.wait(timeout=5)
        with self.assertRaises(LaunchPeerError):
            receive_request(connection,peer)
