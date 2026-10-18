"""Own one private project IO worker, separately from public app authentication.

Only the trusted host picker supplies these directory descriptors. Callers must
authenticate the frontend and its confinement before forwarding ProjectRequest.
There is no application-facing listener, host-path request or fallback here.
One host thread owns the worker and serializes its bounded operations/cleanup.
"""
from __future__ import annotations

import array
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import struct

from guard_identity import _open_root_file, _read as _read_owned
from aggregate_scope import AggregateScope, prepare_programming_group
from instance_profile import _read
from isolation_scope import ScopeBudget, verify_kernel_budget
from launch_peer import LaunchPeer
from project_channel import (ANCILLARY_BYTES, MAX_CONTENTS, MAX_METADATA, ProjectChannelError,
                             ProjectRequest, _check_contents, _constant, _header, _unique)
from project_store import ProjectStoreError, WorkspaceCopy, _mount_id
from recovery_io import RecoveryCopy, display_name, valid_key
from sandbox import memory_file, seal
from scope_lease import ScopeLease
from workspace_grant import ProjectWorkspace

LIBRARY = Path('/usr/lib/invariant')
MODULES = ('project_worker.py', 'project_store.py', 'project_channel.py',
           'launch_peer.py', 'sandbox.py', 'isolation_scope.py', 'recovery_io.py')
BUDGET = ScopeBudget(memory=256*1024*1024, tasks=16, cpu_percent=100)
ENVIRONMENT = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'PWD': '/'}
HIDDEN = ('/usr/local', '/usr/lib/wsl', '/usr/lib/modules', '/usr/share/fonts',
          '/usr/share/icons', '/usr/share/pixmaps', '/usr/lib/fontconfig/cache')


def _identity(info):
    return info.st_dev, info.st_ino


def _mounts(proc: Path) -> dict:
    rows = {}
    for line in _read(proc/'mountinfo', 512*1024).decode().splitlines():
        before, separator, after = line.partition(' - ')
        fields, filesystem = before.split(), after.split()
        if not separator or len(fields) < 6 or len(filesystem) < 3:
            raise ProjectStoreError('The worker mount record is invalid.')
        target = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), fields[4])
        rows.setdefault(target, []).append((int(fields[0]), set(fields[5].split(',')), filesystem[0]))
    result = {}
    for target, entries in rows.items():
        if len(entries) > 1:
            if target not in HIDDEN:
                raise ProjectStoreError('The worker has an unexpected stacked mount.')
            descriptor = os.open(proc/'root'/target.lstrip('/'), os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                mounted = _mount_id(descriptor)
            finally:
                os.close(descriptor)
            entries = [entry for entry in entries if entry[0] == mounted]
            if len(entries) != 1:
                raise ProjectStoreError('The worker visible integration mount could not be identified.')
        result[target] = entries[0][1:]
    return result


class ProjectWorker:
    def __init__(self, project: int, workspace: int | None = None, *, editable: bool = False,
                 workspace_context: ProjectWorkspace | None = None, purpose: str = 'project',
                 aggregate=None):
        if (os.getuid() == 0 or type(editable) is not bool
                or purpose not in ('project', 'recovery', 'export')
                or type(project) is not int or project < 0
                or (purpose == 'project' and (type(workspace) is not int or workspace < 0))
                or (purpose != 'project' and (workspace is not None or workspace_context is not None
                                             or editable != (purpose == 'export')))):
            raise ProjectStoreError('Selected project and workspace handles are required.')
        self.project = self.workspace = -1
        self.context = ()
        self.channel = self.peer = self.lease = None
        self.editable, self.approved, self.closed = editable, False, False
        self.purpose = purpose
        self.aggregate = aggregate
        self.nonce = secrets.token_hex(32)
        self.hashes = {}
        self.hidden = []
        self.namespaces = {name: os.readlink('/proc/self/ns/'+name)
                           for name in ('user', 'mnt', 'pid', 'net', 'ipc', 'uts')}
        try:
            for name, descriptor in (('project', project), ('workspace', workspace)):
                if descriptor is None:
                    continue
                owned = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=descriptor)
                setattr(self, name, owned)
            first = os.fstat(self.project)
            if first.st_uid != os.getuid() and (editable or purpose != 'project'):
                raise ProjectStoreError('Choose a folder owned by your account.')
            self.identities = {'/project': _identity(first)}
            if self.workspace >= 0:
                second = os.fstat(self.workspace)
                if (first.st_dev == second.st_dev or second.st_uid != os.getuid()
                        or stat.S_IMODE(second.st_mode) != 0o700 or os.listdir(self.workspace)):
                    raise ProjectStoreError('The workspace must be private, empty and on a separate filesystem.')
                self.identities['/workspace'] = _identity(second)
            if workspace_context is not None:
                if type(workspace_context) is not ProjectWorkspace:
                    raise ProjectStoreError('An attested workspace context is required.')
                workspace_context.assert_current()
                if workspace_context.identity != self.identities['/workspace']:
                    raise ProjectStoreError('The preparation context belongs to another workspace.')
                for descriptor in workspace_context.namespaces:
                    self.context += (os.dup(descriptor),)
        except BaseException:
            self.close()
            raise

    def _command(self, control: int, modules: dict[str, int]) -> list[str]:
        command = ['/usr/bin/bwrap', '--unshare-user', '--unshare-pid', '--unshare-net',
            '--unshare-ipc', '--unshare-uts', '--disable-userns', '--assert-userns-disabled',
            '--uid', str(os.getuid()), '--gid', str(os.getgid()),
            '--cap-drop', 'ALL', '--die-with-parent', '--new-session', '--as-pid-1',
            '--hostname', 'invariant-project', '--clearenv']
        for name, value in ENVIRONMENT.items():
            command += ['--setenv', name, value]
        command += ['--ro-bind', '/usr', '/usr']
        for name in ('bin', 'sbin', 'lib', 'lib64'):
            path = Path('/')/name
            if path.is_symlink():
                command += ['--symlink', os.readlink(path), str(path)]
            elif path.is_dir():
                command += ['--ro-bind', str(path), str(path)]
        for target in HIDDEN:
            path = Path(target)
            if path.exists() or path.is_symlink():
                info = path.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                    raise ProjectStoreError('A filtered system integration path has unsafe identity.')
                self.hidden.append(target)
                command += ['--size', '4096', '--tmpfs', target, '--remount-ro', target]
        command += ['--proc', '/proc', '--dev', '/dev', '--remount-ro', '/dev',
            '--perms', '0700', '--size', '8388608', '--tmpfs', '/tmp',
            '--dir', '/opt/invariant',
            '--bind-fd' if self.editable else '--ro-bind-fd', str(self.project), '/project']
        if self.workspace >= 0:
            command += ['--bind-fd', str(self.workspace), '/workspace']
        for name, descriptor in modules.items():
            command += ['--perms', '0444', '--ro-bind-data', str(descriptor), '/opt/invariant/'+name]
        self.arguments = ['/usr/bin/python3', '-I', '/opt/invariant/project_worker.py',
                          '--control', str(control), '--editable', '1' if self.editable else '0',
                          '--nonce', self.nonce, '--purpose', self.purpose]
        command += ['--remount-ro', '/', '--chdir', '/', '--', *self.arguments]
        if self.context:
            # bwrap canonicalizes bind-fd paths. A private preparation tmpfs is
            # absent from the host view. Enter its pinned user/mount context in
            # this fresh child first, then build the narrower worker namespace.
            command = ['/usr/bin/nsenter', '--user=/proc/self/fd/'+str(self.context[0]),
                '--mount=/proc/self/fd/'+str(self.context[1]), '--preserve-credentials', '--', *command]
        return command

    def _receive(self, *, initial=False, contents=False):
        descriptors, credentials = [], []
        try:
            data, ancillary, flags, _ = self.channel.recvmsg(MAX_METADATA, ANCILLARY_BYTES, socket.MSG_CMSG_CLOEXEC)
            unexpected = False
            for level, kind, body in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    handles = array.array('i')
                    if not body or len(body) % handles.itemsize:
                        unexpected = True
                    handles.frombytes(body[:len(body)//handles.itemsize*handles.itemsize])
                    descriptors.extend(handles)
                    if not contents:
                        unexpected = True
                elif level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(body) == 12:
                    credentials.append(struct.unpack('=iII', body))
                else:
                    unexpected = True
            if (not data or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or unexpected
                    or len(credentials) != 1 or credentials[0][0] <= 0
                    or credentials[0][1:] != (os.getuid(), os.getgid())):
                raise ProjectChannelError('The project worker reply has invalid credentials or handles.')
            pid = credentials[0][0]
            if initial:
                self.peer = LaunchPeer(pid, os.pidfd_open(pid))
            elif self.peer is None or pid != self.peer.pid:
                raise ProjectChannelError('Another process sent a project worker reply.')
            self.peer.assert_alive()
            value = json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
            if not isinstance(value, dict) or type(value.get('v')) is not int or value['v'] != 1:
                raise ProjectChannelError('The project worker reply is invalid.')
            if contents:
                if value.get('ok') is True:
                    if (len(descriptors) != 1 or type(value.get('size')) is not int
                            or not 0 <= value['size'] <= MAX_CONTENTS):
                        raise ProjectChannelError('The preview must carry exactly one sealed copy.')
                    _check_contents(descriptors[0], value.get('size'), MAX_CONTENTS)
                    descriptor = descriptors.pop()
                    return value, descriptor
                if descriptors:
                    raise ProjectChannelError('A refused preview must not carry a file.')
                return value, -1
            return value
        finally:
            for descriptor in descriptors:
                os.close(descriptor)

    def _verify(self, control: int) -> None:
        self.peer.assert_alive()
        proc = self.peer.proc
        status = dict(line.split(':', 1) for line in _read(proc/'status', 16384).decode().splitlines() if ':' in line)
        if (status.get('NoNewPrivs', '').strip() != '1' or status.get('Seccomp', '').strip() != '2'
                or status.get('TracerPid', '').strip() != '0'
                or any(int(status.get(name, '-1').strip(), 16) != 0
                       for name in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'))
                or status.get('Uid', '').split() != [str(os.getuid())]*4
                or status.get('Gid', '').split() != [str(os.getgid())]*4
                or status.get('NSpid', '').split()[-1:] != ['1']):
            raise ProjectStoreError('The project worker retains unexpected privileges.')
        for name, original in self.namespaces.items():
            if os.readlink(proc/'ns'/name) == original:
                raise ProjectStoreError('The project worker namespace is shared: '+name)
        self._verify_resources()
        if _read(proc/'cmdline', 32768).split(b'\0') != [*(os.fsencode(arg) for arg in self.arguments), b'']:
            raise ProjectStoreError('The project worker command was changed.')
        if _identity((proc/'exe').stat()) != _identity(Path('/usr/bin/python3').stat()):
            raise ProjectStoreError('The project worker is not executing the system interpreter.')
        if sorted(_read(proc/'environ', 32768).split(b'\0')) != sorted(
                [*(os.fsencode(key+'='+value) for key, value in ENVIRONMENT.items()), b'']):
            raise ProjectStoreError('The project worker imported host environment state.')
        if set(os.listdir(proc/'fd')) != {'0', '1', '2', str(control)}:
            raise ProjectStoreError('The project worker retained an unexpected inherited handle.')
        root = proc/'root'
        mounts = _mounts(proc)
        if 'ro' not in mounts.get('/', (set(), ''))[0] or _identity(root.stat()) == _identity(Path('/').stat()):
            raise ProjectStoreError('The project worker root is writable or shared.')
        allowed = {'/', '/usr', '/usr/local', '/bin', '/sbin', '/lib', '/lib64', '/proc',
                   '/dev', '/dev/pts', '/dev/null', '/dev/zero', '/dev/full', '/dev/random',
                   '/dev/urandom', '/dev/tty', '/dev/console', '/tmp', '/project'}
        allowed |= set(self.identities)
        allowed |= set(self.hidden) | {'/opt/invariant/'+name for name in MODULES}
        extra = set(mounts)-allowed
        # mountinfo also lists lower mounts covered by an overmount. WSL puts
        # driver/module submounts below these paths. Admit only unreachable
        # lower records, then independently attest the visible empty tmpfs.
        for target in tuple(extra):
            if any(target.startswith(hidden+'/') for hidden in self.hidden):
                try:
                    (root/target.lstrip('/')).lstat()
                except FileNotFoundError:
                    extra.remove(target)
        if extra:
            raise ProjectStoreError('The project worker has an unexpected host mount: '+', '.join(sorted(extra)))
        for target, identity in self.identities.items():
            path = root/target.lstrip('/')
            if _identity(path.stat()) != identity or target not in mounts:
                raise ProjectStoreError('The project worker directory grant was replaced.')
            readonly = target == '/project' and not self.editable
            if bool(os.statvfs(path).f_flag & os.ST_RDONLY) != readonly:
                raise ProjectStoreError('The project worker directory access differs from its grant.')
        if _identity((root/'usr').stat()) != _identity(Path('/usr').stat()) or 'ro' not in mounts['/usr'][0]:
            raise ProjectStoreError('The project worker system runtime is not the approved read-only runtime.')
        for target in self.hidden:
            path = root/target.lstrip('/')
            if ('ro' not in mounts.get(target, (set(), ''))[0] or mounts[target][1] != 'tmpfs'
                    or any(path.iterdir())
                    or _identity(path.stat()) == _identity(Path(target).stat())):
                raise ProjectStoreError('The project worker imported local host integrations.')
        for name, digest in self.hashes.items():
            path = root/'opt/invariant'/name
            if ('ro' not in mounts.get('/opt/invariant/'+name, (set(), ''))[0]
                    or hashlib.sha256(_read(path, 1024*1024)).hexdigest() != digest):
                raise ProjectStoreError('The project worker module differs from the OS-owned snapshot.')
        self.peer.assert_alive()

    def start(self):
        if self.closed or self.lease is not None:
            raise ProjectStoreError('Use a fresh project worker for each session.')
        modules, child = {}, None
        try:
            if self.aggregate is None:
                self.aggregate = prepare_programming_group()
            if type(self.aggregate) is not AggregateScope:
                raise ProjectStoreError('The worker needs a verified shared programming budget.')
            self.aggregate.verify()
            for name in MODULES:
                source = _open_root_file(LIBRARY/name, 1024*1024, 0o644)
                try:
                    data, _ = _read_owned(source, 1024*1024)
                finally:
                    os.close(source)
                descriptor = memory_file('invariant-project-module')
                modules[name] = descriptor
                remaining = memoryview(data)
                while remaining:
                    written = os.write(descriptor, remaining)
                    if written <= 0:
                        raise ProjectStoreError('The OS worker snapshot could not be completed.')
                    remaining = remaining[written:]
                seal(descriptor)
                self.hashes[name] = hashlib.sha256(data).hexdigest()
            self.channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            self.channel.settimeout(8)
            command = self._command(child.fileno(), modules)
            self.lease = ScopeLease(command, (child.fileno(), self.project,
                *((self.workspace,) if self.workspace >= 0 else ()), *self.context, *modules.values()), BUDGET,
                aggregate=self.aggregate)
            self.lease.start()
            child.close()
            child = None
            hello = self._receive(initial=True)
            if hello != {'v': 1, 'id': self.nonce, 'stage': 'ready'}:
                raise ProjectChannelError('The project worker did not reach its approval gate.')
            self._verify(int(self.arguments[4]))
            if self.channel.send(b'G') != 1:
                raise ProjectChannelError('The project worker approval was incomplete.')
            self.approved = True
            return self
        except BaseException as error:
            self.close()
            if self.lease is not None and self.lease.output[1]:
                error.add_note('Worker startup: '+self.lease.output[1][-2048:].decode('utf-8', errors='replace'))
            raise
        finally:
            if child is not None:
                child.close()
            for descriptor in modules.values():
                os.close(descriptor)

    def _verify_resources(self):
        self.peer.assert_alive()
        if _read(self.peer.proc/'cgroup', 4096).splitlines() != [('0::'+self.lease.relative).encode()]:
            raise ProjectStoreError('The project worker is outside its owned resource scope.')
        verify_kernel_budget(self.lease.group, BUDGET)
        self.aggregate.verify_member(self.lease.group)

    def resource_evidence(self):
        self._verify_resources()
        return dict(self.aggregate.evidence(), worker_scope=self.lease.relative)

    def _exchange(self, value: dict, descriptor=-1, *, timeout=8, contents=False):
        if not self.approved or self.closed:
            raise ProjectStoreError('The project worker is not approved for this session.')
        if type(timeout) not in (int, float) or not 0 < timeout <= 30:
            raise ProjectStoreError('A bounded project deadline is required.')
        received = -1
        try:
            self._verify_resources()
            self.channel.settimeout(timeout)
            encoded = json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
            ancillary = [] if descriptor < 0 else [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [descriptor]))]
            if len(encoded) > MAX_METADATA or self.channel.sendmsg([encoded], ancillary) != len(encoded):
                raise ProjectChannelError('The project worker request was incomplete.')
            result = self._receive(contents=contents)
            reply, received = result if contents else (result, -1)
            if reply.get('id') != value['id'] or type(reply.get('ok')) is not bool:
                raise ProjectChannelError('The project worker replied to another request.')
            return (reply, received) if contents else reply
        except BaseException:
            if received >= 0:
                os.close(received)
            # A timed out save may already have published. Never retry it or
            # report success without a durable acknowledgment; stop the scope.
            self.close()
            raise

    def copy(self, *, timeout=30) -> WorkspaceCopy:
        self._require('project')
        try:
            value = self._exchange({'v': 1, 'op': 'copy', 'id': self.nonce}, timeout=timeout)
        except (OSError, ProjectChannelError) as error:
            raise ProjectStoreError('The selected project could not be copied into the private workspace.') from error
        if (set(value) != {'v', 'id', 'ok', 'files', 'bytes'} or not value['ok']
                or any(type(value[key]) is not int or value[key] < 0 for key in ('files', 'bytes'))):
            self.close()
            raise ProjectStoreError('The selected project could not be copied into the private workspace.')
        return WorkspaceCopy(value['files'], value['bytes'])

    def request(self, request: ProjectRequest, *, timeout=8) -> dict:
        self._require('project')
        if type(request) is not ProjectRequest:
            raise ProjectChannelError('A validated project request is required.')
        if request.operation not in ('revision', 'save', 'draft', 'mkdir', 'remove', 'rmdir'):
            raise ProjectChannelError('This file worker was not granted process control.')
        if request.operation != 'draft' and (request.sequence != 0 or request.sha256 is not None):
            raise ProjectChannelError('Only a recovery draft may carry a draft sequence and digest.')
        value = {'v': 1, 'op': request.operation, 'path': request.path, 'id': request.request_id}
        if request.operation == 'save':
            value.update(revision=request.revision, size=request.size)
            if request.mode is not None:
                value['mode'] = request.mode
        elif request.operation == 'draft':
            value.update(size=request.size,sequence=request.sequence,sha256=request.sha256)
            if request.revision is not None or request.mode is not None:
                raise ProjectChannelError('A draft cannot change project permissions or revisions.')
        elif request.operation in ('remove', 'rmdir'):
            value['revision'] = request.revision
        elif request.revision is not None:
            raise ProjectChannelError('Only a save or removal may carry a project revision.')
        if request.operation not in ('save','draft') and (request.mode is not None or request.size != 0):
            raise ProjectChannelError('Only a file save may carry contents and permission metadata.')
        _header(json.dumps(value).encode(), MAX_CONTENTS)
        if request.operation in ('save','draft'):
            _check_contents(request.descriptor, request.size, 2*1024*1024 if request.operation == 'draft' else MAX_CONTENTS)
        elif request.descriptor != -1:
            raise ProjectChannelError('A project revision request must not carry a handle.')
        reply = self._exchange(value, request.descriptor if request.operation in ('save','draft') else -1, timeout=timeout)
        base = {'v', 'id', 'ok'}
        digest = lambda item: isinstance(item, str) and re.fullmatch('[0-9a-f]{64}', item) is not None
        recovery = lambda item: item is None or digest(item)
        if not reply['ok']:
            valid = ((set(reply) == base | {'error'} and reply['error'] == 'project_io')
                     or (set(reply) == base | {'error', 'recovery'} and reply['error'] == 'conflict'
                         and recovery(reply['recovery'])))
        elif request.operation == 'draft':
            valid = (set(reply) == base | {'sequence','sha256','key'} and type(reply['sequence']) is int
                     and reply['sequence'] == request.sequence and reply['sha256'] == request.sha256 and digest(reply['key']))
        elif request.operation == 'revision':
            valid = set(reply) == base | {'revision'} and (reply['revision'] is None or digest(reply['revision']))
        elif request.operation in ('remove', 'rmdir'):
            valid = (set(reply) == base | {'revision', 'recovery'} and reply['revision'] is None
                     and digest(reply['recovery']))
        else:
            valid = (set(reply) == base | {'revision', 'recovery'} and digest(reply['revision'])
                     and (reply['recovery'] is None if request.operation == 'mkdir' else recovery(reply['recovery'])))
        if not valid:
            self.close()
            raise ProjectChannelError('The project worker returned an invalid save or revision receipt.')
        return reply

    def _require(self, purpose):
        if self.purpose != purpose:
            raise ProjectChannelError('This worker was not granted that operation.')

    def recovery_page(self, offset=0):
        self._require('recovery')
        if type(offset) is not int or not 0 <= offset <= 512:
            raise ProjectChannelError('Invalid recovery page.')
        value = self._exchange({'v': 1, 'op': 'recovery_list', 'id': secrets.token_hex(32), 'offset': offset})
        try:
            if not value['ok']:
                raise ProjectStoreError('The retained copies could not be listed. Check the project recovery folder.')
            if (set(value) != {'v', 'id', 'ok', 'items', 'next'} or not isinstance(value['items'], list)
                    or len(value['items']) > 4 or (value['next'] is not None
                        and (type(value['next']) is not int or value['next'] != offset+4 or value['next'] > 512))):
                raise ProjectChannelError('Invalid recovery catalog.')
            for row in value['items']:
                if (not isinstance(row, dict) or set(row) != {'key', 'label', 'kind', 'bytes', 'modified_ns'}
                        or not valid_key(row['key']) or row['label'] != display_name(row['label'])
                        or row['kind'] not in ('file', 'draft', 'unsupported')
                        or type(row['bytes']) is not int or not 0 <= row['bytes'] <= 256*1024*1024
                        or type(row['modified_ns']) is not int):
                    raise ProjectChannelError('Invalid recovery candidate.')
            return {'items': value['items'], 'next': value['next']}
        except BaseException:
            self.close()
            raise

    def recovery_preview(self, key, *, draft=False):
        self._require('recovery')
        if not valid_key(key) or type(draft) is not bool:
            raise ProjectChannelError('Invalid recovery candidate.')
        value, descriptor = self._exchange({'v': 1, 'op': 'draft_preview' if draft else 'recovery_preview',
            'id': secrets.token_hex(32), 'key': key}, contents=True)
        try:
            if not value['ok']:
                raise ProjectStoreError('This candidate could not be previewed. Refresh and choose a regular file.')
            if set(value) != {'v', 'id', 'ok', 'size', 'sha256'} or not valid_key(value['sha256']):
                raise ProjectChannelError('Invalid recovery preview.')
            digest, offset = hashlib.sha256(), 0
            while piece := os.pread(descriptor, 65536, offset):
                digest.update(piece)
                offset += len(piece)
            if offset != value['size'] or digest.hexdigest() != value['sha256']:
                raise ProjectChannelError('The recovery preview did not match its receipt.')
            result = RecoveryCopy(descriptor, value['size'], value['sha256'])
            descriptor = -1
            return result
        except BaseException:
            self.close()
            raise
        finally:
            if descriptor >= 0:
                os.close(descriptor)

    def export_copy(self, name, preview):
        self._require('export')
        if type(preview) is not RecoveryCopy:
            raise ProjectChannelError('A sealed recovery preview is required.')
        _check_contents(preview.descriptor, preview.size, MAX_CONTENTS)
        value = self._exchange({'v': 1, 'op': 'recovery_export', 'id': secrets.token_hex(32),
            'name': name, 'size': preview.size}, preview.descriptor)
        if not value['ok']:
            raise ProjectStoreError('The copy was not confirmed. Choose a new name on a supported filesystem; an existing file is never replaced.')
        if (set(value) != {'v', 'id', 'ok', 'sha256'} or value['sha256'] != preview.sha256):
            self.close()
            raise ProjectChannelError('The saved copy did not match the preview.')
        return value['sha256']

    def close(self):
        if self.closed:
            return
        self.approved = False
        if self.channel is not None:
            self.channel.close()
            self.channel = None
        if self.peer is not None:
            self.peer.close()
            self.peer = None
        try:
            if self.lease is not None:
                self.lease.close()
        finally:
            for name in ('project', 'workspace'):
                descriptor = getattr(self, name)
                setattr(self, name, -1)
                if descriptor >= 0:
                    os.close(descriptor)
            descriptors, self.context = self.context, ()
            for descriptor in descriptors:
                os.close(descriptor)
        self.closed = True

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.close()
