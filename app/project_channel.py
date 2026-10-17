"""Authenticate project messages and immutable contents from a pinned frontend.

Transport only: the caller must also approve the instance/scope, own a bounded
worker and a selected ProjectStore, and close the initial listener. This module
does not grant file access, execute requests or make a UI save acknowledgment.
"""
from __future__ import annotations

import array
from dataclasses import dataclass
import fcntl
import json
import os
import re
import socket
import stat
import struct

from launch_peer import LaunchPeer

MAX_METADATA = 8192
MAX_CONTENTS = 16 * 1024 * 1024
DRAFT_CONTENTS = 2 * 1024 * 1024
REQUIRED_SEALS = fcntl.F_SEAL_SEAL | fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK
ANCILLARY_BYTES = socket.CMSG_SPACE(12) + socket.CMSG_SPACE(4)


class ProjectChannelError(ValueError):
    pass


class ProjectChannelClosed(ProjectChannelError):
    pass


@dataclass
class ProjectRequest:
    operation: str
    path: str
    request_id: str
    revision: str | None = None
    size: int = 0
    descriptor: int = -1
    mode: int | None = None
    sequence: int = 0
    sha256: str | None = None

    def contents(self) -> bytes:
        if self.operation not in ('save','draft') or self.descriptor < 0:
            raise ProjectChannelError('This request has no project contents.')
        _check_contents(self.descriptor, self.size, DRAFT_CONTENTS if self.operation == 'draft' else MAX_CONTENTS)
        data = bytearray()
        while len(data) < self.size:
            # The sender shares the open-file description and can change its
            # offset. pread() keeps each read independent of those changes.
            piece = os.pread(self.descriptor, min(65536, self.size-len(data)), len(data))
            if not piece:
                raise ProjectChannelError('The sealed project contents are incomplete.')
            data.extend(piece)
        return bytes(data)

    def close(self) -> None:
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _check_contents(descriptor: int, size: int, maximum: int) -> None:
    info = os.fstat(descriptor)
    if (not stat.S_ISREG(info.st_mode) or info.st_size != size or size < 0 or size > maximum
            or fcntl.fcntl(descriptor, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY):
        raise ProjectChannelError('The project contents must be a bounded readable regular file.')
    try:
        seals = fcntl.fcntl(descriptor, fcntl.F_GET_SEALS)
    except OSError as error:
        raise ProjectChannelError('The project contents must be an immutable sealed memory file.') from error
    if seals & REQUIRED_SEALS != REQUIRED_SEALS:
        raise ProjectChannelError('The project contents can still be changed.')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectChannelError('A project message contains duplicate fields.')
        result[key] = value
    return result


def _constant(_value):
    raise ProjectChannelError('Non-finite JSON values are not project metadata.')


def _header(data: bytes, maximum: int, *, ready: bool = False) -> dict:
    try:
        request = json.loads(data.decode('utf-8'), object_pairs_hook=_unique,
                             parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ProjectChannelError('The project message is not valid bounded JSON.') from error
    if not isinstance(request, dict) or type(request.get('v')) is not int or request['v'] != 1:
        raise ProjectChannelError('The project message version is invalid.')
    if ready:
        if (set(request) != {'v', 'op', 'id'} or request['op'] != 'ready'
                or not isinstance(request['id'], str) or not re.fullmatch('[0-9a-f]{64}', request['id'])):
            raise ProjectChannelError('The project frontend handshake is invalid.')
        return request
    operation = request.get('op')
    if operation == 'quiesce':
        if (set(request) != {'v', 'op', 'id'} or not isinstance(request['id'], str)
                or not re.fullmatch('[0-9a-f]{64}', request['id'])):
            raise ProjectChannelError('The final checkpoint request is invalid.')
        return request
    expected = {'v', 'op', 'path', 'id'}
    if operation == 'save':
        expected |= {'revision', 'size'}
        size, revision = request.get('size'), request.get('revision')
        if (type(size) is not int or not 0 <= size <= maximum
                or (revision is not None and (not isinstance(revision, str)
                                             or not re.fullmatch('[0-9a-f]{64}', revision)))):
            raise ProjectChannelError('The project save size or revision is invalid.')
        if 'mode' in request:
            expected.add('mode')
            mode = request['mode']
            if type(mode) is not int or not 0 <= mode <= 0o777 or not mode & 0o400:
                raise ProjectChannelError('Use ordinary permission bits with owner read access.')
    elif operation == 'draft':
        expected |= {'size','sequence','sha256'}
        if (type(request.get('size')) is not int or not 0 <= request['size'] <= min(maximum,DRAFT_CONTENTS)
                or type(request.get('sequence')) is not int or not 0 < request['sequence'] < 2**63
                or not isinstance(request.get('sha256'),str) or not re.fullmatch('[0-9a-f]{64}',request['sha256'])):
            raise ProjectChannelError('The recovery draft metadata is invalid.')
    elif operation in ('remove', 'rmdir'):
        expected.add('revision')
        if not isinstance(request.get('revision'), str) or not re.fullmatch('[0-9a-f]{64}', request['revision']):
            raise ProjectChannelError('Removing an entry requires its retained project revision.')
    elif operation not in ('revision', 'mkdir'):
        raise ProjectChannelError('The project operation is not supported.')
    path, identity = request.get('path'), request.get('id')
    if (set(request) != expected or not isinstance(identity, str) or not re.fullmatch('[0-9a-f]{64}', identity)
            or not isinstance(path, str) or not path or '\\' in path
            or any(ord(value) < 32 or ord(value) == 127 for value in path)):
        raise ProjectChannelError('The project message fields are invalid.')
    try:
        encoded = path.encode('utf-8')
        parts = path.split('/')
        if len(encoded) > 4096 or any(part in ('', '.', '..') or len(part.encode('utf-8')) > 255 for part in parts):
            raise ProjectChannelError('The project file name is not relative and bounded.')
    except UnicodeError as error:
        raise ProjectChannelError('The project file name is not valid UTF-8.') from error
    return request


def _assert_frontend(frontend: LaunchPeer) -> None:
    if (type(frontend) is not LaunchPeer or os.getuid() == 0
            or type(frontend.pid) is not int or not 0 < frontend.pid < 2**31):
        raise ProjectChannelError('A pinned ordinary-user frontend is required.')
    frontend.assert_alive()
    with open('/proc/self/fdinfo/'+str(frontend.descriptor), 'rb') as stream:
        info = stream.read(4097)
    fields = [line.split(b':', 1)[1].strip() for line in info.splitlines() if line.startswith(b'Pid:')]
    if len(info) > 4096 or len(fields) != 1 or fields[0] != str(frontend.pid).encode():
        raise ProjectChannelError('The frontend process reference does not match.')


def receive_request(connection: socket.socket, frontend: LaunchPeer,
                    *, maximum: int = MAX_CONTENTS, ready: bool = False) -> ProjectRequest:
    """Check connection AND per-message credentials before inspecting contents.

    SO_PEERCRED alone authenticates the original connection, including after
    its descriptor is transferred. SCM_CREDENTIALS checks the actual sender of
    this message. Caller-enforced scope/anti-injection policy is still required.
    """
    if (type(maximum) is not int or not 0 <= maximum <= MAX_CONTENTS
            or connection.family != socket.AF_UNIX
            or connection.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_SEQPACKET
            or connection.getsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED) != 1
            or connection.gettimeout() is None):
        raise ProjectChannelError('A timed Unix message channel with sender credentials is required.')
    _assert_frontend(frontend)
    expected = frontend.pid, os.getuid(), os.getgid()
    if struct.unpack('=iII', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)) != expected:
        raise ProjectChannelError('The project connection is not the owned frontend.')
    descriptors = []
    try:
        data, ancillary, flags, _address = connection.recvmsg(MAX_METADATA, ANCILLARY_BYTES, socket.MSG_CMSG_CLOEXEC)
        credentials = []
        unexpected = False
        for level, kind, body in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                handles = array.array('i')
                if not body or len(body) % handles.itemsize:
                    unexpected = True
                handles.frombytes(body[:len(body)//handles.itemsize*handles.itemsize])
                descriptors.extend(handles)
            elif level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS:
                if len(body) != 12:
                    unexpected = True
                else:
                    credentials.append(struct.unpack('=iII', body))
            else:
                unexpected = True
        if not data and not ancillary and not (flags & ~socket.MSG_CMSG_CLOEXEC):
            raise ProjectChannelClosed('The project frontend closed its connection.')
        if (not data or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or unexpected
                or credentials != [expected]):
            raise ProjectChannelError('The project message was truncated or sent by another process.')
        _assert_frontend(frontend)
        request = _header(data, maximum, ready=ready)
        required = 1 if request['op'] in ('save','draft') else 0
        if len(descriptors) != required:
            raise ProjectChannelError('The project message has unexpected file descriptors.')
        if required:
            descriptor = descriptors[0]
            if os.get_inheritable(descriptor):
                raise ProjectChannelError('The project descriptor can leak into another program.')
            _check_contents(descriptor, request['size'], maximum)
        _assert_frontend(frontend)
        return ProjectRequest(request['op'], request.get('path', ''), request['id'], request.get('revision'),
                              request.get('size', 0), descriptors.pop() if required else -1, request.get('mode'),
                              request.get('sequence',0),request.get('sha256'))
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
