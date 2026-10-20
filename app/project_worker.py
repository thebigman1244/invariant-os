"""Private project IO worker; only its trusted parent owns the control socket.

No public listener or app authentication lives here. The host authenticates the
frontend and approves its scope before forwarding any request to this worker.
"""
from __future__ import annotations

import argparse
import array
import ctypes
from contextlib import ExitStack
import errno
import json
import os
from pathlib import Path
import re
import socket
import sys

# -I deliberately excludes script-directory imports. This fixed directory is
# an OS-owned read-only bind, not a project or caller-controlled search path.
if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from project_channel import (ANCILLARY_BYTES, MAX_METADATA, ProjectChannelError,
                             ProjectRequest, _check_contents, _constant, _header, _unique)
from project_store import DraftStore, ProjectConflict, ProjectStore, ProjectStoreError
from recovery_io import RecoveryCatalog, export_copy, valid_key
from sandbox import seccomp_filter

WORKER_DENIED = ('fork', 'vfork', 'clone', 'clone3', 'socket', 'socketpair',
    'connect', 'bind', 'listen', 'accept', 'accept4', 'execve', 'execveat',
    'kill', 'tkill', 'tgkill', 'pidfd_open', 'pidfd_getfd', 'pidfd_send_signal')


def install_filter() -> None:
    descriptor = seccomp_filter(WORKER_DENIED)
    try:
        policy = os.pread(descriptor, 32769, 0)
    finally:
        os.close(descriptor)
    if not policy or len(policy) > 32768 or len(policy) % 8:
        raise ProjectStoreError('The worker syscall policy is invalid.')
    buffer = ctypes.create_string_buffer(policy)

    class Program(ctypes.Structure):
        _fields_ = [('length', ctypes.c_ushort), ('instructions', ctypes.c_void_p)]

    program = Program(len(policy)//8, ctypes.addressof(buffer))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    if libc.prctl(39, 0, 0, 0, 0) != 1:  # PR_GET_NO_NEW_PRIVS
        raise ProjectStoreError('The project worker still permits privilege changes.')
    if libc.prctl(22, 2, ctypes.addressof(program), 0, 0):  # PR_SET_SECCOMP, FILTER
        raise OSError(ctypes.get_errno(), 'The project worker syscall restrictions could not be installed')


def _reply(connection: socket.socket, value: dict, descriptor=-1) -> None:
    data = json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    ancillary = [] if descriptor < 0 else [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [descriptor]))]
    if len(data) > MAX_METADATA or connection.sendmsg([data], ancillary) != len(data):
        raise ProjectChannelError('The private worker reply was incomplete.')


def _receive(connection: socket.socket):
    """Private inherited pair only; never use this as a public app receiver."""
    descriptors = []
    try:
        data, ancillary, flags, _address = connection.recvmsg(MAX_METADATA, ANCILLARY_BYTES, socket.MSG_CMSG_CLOEXEC)
        unexpected = False
        for level, kind, body in ancillary:
            if level != socket.SOL_SOCKET or kind != socket.SCM_RIGHTS:
                unexpected = True
                continue
            handles = array.array('i')
            if not body or len(body) % handles.itemsize:
                unexpected = True
            handles.frombytes(body[:len(body)//handles.itemsize*handles.itemsize])
            descriptors.extend(handles)
        if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or unexpected:
            raise ProjectChannelError('The private worker request was truncated or invalid.')
        if not data:
            return None, []
        value = json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
        result, descriptors = descriptors, []
        return value, result
    finally:
        for descriptor in descriptors:
            os.close(descriptor)


def _recovery_request(connection, value, descriptors, purpose, catalog, root):
    if (not isinstance(value, dict) or type(value.get('v')) is not int or value['v'] != 1
            or not valid_key(value.get('id'))):
        raise ProjectChannelError('Invalid private recovery request.')
    base = {'v', 'op', 'id'}
    reply = {'v': 1, 'id': value['id'], 'ok': True}
    if (purpose == 'recovery' and value.get('op') == 'recovery_list'
            and set(value) == base | {'offset'} and not descriptors):
        _reply(connection, reply | catalog.page(value['offset']))
    elif (purpose == 'recovery' and value.get('op') in ('recovery_preview','draft_preview')
            and set(value) == base | {'key'} and not descriptors):
        with catalog.snapshot(value['key'],draft=value['op']=='draft_preview') as preview:
            _reply(connection, reply | {'size': preview.size, 'sha256': preview.sha256}, preview.descriptor)
    elif (purpose == 'export' and value.get('op') == 'recovery_export'
            and set(value) == base | {'name', 'size'} and len(descriptors) == 1):
        digest = export_copy(root, value['name'], descriptors[0], value['size'])
        _reply(connection, reply | {'sha256': digest})
    else:
        raise ProjectChannelError('This worker was not granted that recovery operation.')


def serve(connection: socket.socket, editable: bool, nonce: str, purpose='project') -> int:
    if (os.getuid() == 0 or os.getpid() != 1 or not re.fullmatch('[0-9a-f]{64}', nonce)
            or purpose not in ('project', 'recovery', 'export')
            or (purpose != 'project' and editable != (purpose == 'export'))
            or connection.family != socket.AF_UNIX
            or connection.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_SEQPACKET):
        raise ProjectStoreError('An ordinary isolated worker and private parent channel are required.')
    connection.set_inheritable(False)
    # Do not retain the source directory descriptions used by bwrap to make
    # binds. Those descriptions could still walk host ancestors with '..'.
    # The new /project bind root and /workspace are reopened only after approval.
    for entry in os.listdir('/proc/self/fd'):
        descriptor = int(entry)
        if descriptor > 2 and descriptor != connection.fileno():
            try:
                os.close(descriptor)
            except OSError as error:
                if error.errno != errno.EBADF:
                    raise
    install_filter()
    connection.settimeout(8)
    _reply(connection, {'v': 1, 'id': nonce, 'stage': 'ready'})
    if connection.recv(2) != b'G':
        return 125
    # No project is scanned, copied or modified before the parent verifies
    # actual namespaces, fixed mounts, privileges, descriptor table and budget.
    root = os.open('/project', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with ExitStack() as stack:
        stack.callback(os.close, root)
        store = stack.enter_context(ProjectStore.from_directory_fd(root, writable=editable)) if purpose == 'project' else None
        drafts = DraftStore(store,nonce) if store is not None else None
        catalog = stack.enter_context(RecoveryCatalog(root)) if purpose == 'recovery' else None
        connection.settimeout(None)  # Parent owns request deadlines and kills the whole scope.
        while True:
            value, descriptors = _receive(connection)
            try:
                if value is None:
                    return 0
                if purpose != 'project':
                    _recovery_request(connection, value, descriptors, purpose, catalog, root)
                    continue
                if (isinstance(value, dict) and set(value) == {'v', 'op', 'id'}
                        and type(value['v']) is int and value['v'] == 1 and value['op'] == 'copy'
                        and value['id'] == nonce and not descriptors):
                    workspace = os.open('/workspace', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                    try:
                        copied = store.copy_to(workspace)
                    finally:
                        os.close(workspace)
                    _reply(connection, {'v': 1, 'id': nonce, 'ok': True, 'files': copied.files, 'bytes': copied.bytes})
                    continue
                encoded = json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
                header = _header(encoded, 16*1024*1024)
                if header['op'] not in ('revision', 'save', 'draft', 'mkdir', 'remove', 'rmdir'):
                    raise ProjectChannelError('This file worker was not granted process control.')
                required = 1 if header['op'] in ('save','draft') else 0
                if len(descriptors) != required:
                    raise ProjectChannelError('Unexpected private worker handles.')
                if header['op'] == 'revision':
                    _reply(connection, {'v': 1, 'id': header['id'], 'ok': True,
                                        'revision': store.revision_for(header['path'])})
                elif header['op'] == 'draft':
                    _check_contents(descriptors[0],header['size'],2*1024*1024)
                    with ProjectRequest('draft',header['path'],header['id'],size=header['size'],
                                        descriptor=descriptors.pop()) as request:
                        receipt = drafts.save(request.path,request.contents(),header['sequence'],request.request_id,header['sha256'])
                    _reply(connection,{'v':1,'id':header['id'],'ok':True,'sequence':receipt.sequence,
                                       'sha256':receipt.sha256,'key':receipt.key})
                elif header['op'] == 'save':
                    _check_contents(descriptors[0], header['size'], 16*1024*1024)
                    request = ProjectRequest('save', header['path'], header['id'], header['revision'],
                                             header['size'], descriptors.pop(), header.get('mode'))
                    with request:
                        receipt = store.save_file(request.path, request.contents(), request.revision, request.request_id,
                                                  mode=request.mode)
                    _reply(connection, {'v': 1, 'id': header['id'], 'ok': True,
                                        'revision': receipt.revision, 'recovery': receipt.recovery_id})
                else:
                    if header['op'] == 'mkdir':
                        receipt = store.create_directory(header['path'], header['id'])
                    else:
                        receipt = store.remove_entry(header['path'], header['revision'], header['id'],
                                                     folder=header['op'] == 'rmdir')
                    _reply(connection, {'v': 1, 'id': header['id'], 'ok': True,
                                        'revision': receipt.revision, 'recovery': receipt.recovery_id})
            except ProjectConflict as error:
                _reply(connection, {'v': 1, 'id': value.get('id'), 'ok': False, 'error': 'conflict',
                                    'recovery': error.recovery_id})
            except (ProjectStoreError, ProjectChannelError, OSError, ValueError):
                _reply(connection, {'v': 1, 'id': value.get('id') if isinstance(value, dict) else None,
                                    'ok': False, 'error': 'project_io'})
            finally:
                for descriptor in descriptors:
                    os.close(descriptor)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control', type=int, required=True)
    parser.add_argument('--editable', choices=('0', '1'), required=True)
    parser.add_argument('--nonce', required=True)
    parser.add_argument('--purpose', choices=('project', 'recovery', 'export'), default='project')
    args = parser.parse_args()
    if args.control < 3:
        parser.error('the control handle must be explicitly inherited')
    with socket.socket(fileno=args.control) as connection:
        return serve(connection, args.editable == '1', args.nonce, args.purpose)


if __name__ == '__main__':
    raise SystemExit(main())
