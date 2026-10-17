"""One frontend-owned project connection and serialized asynchronous saves.

Connect before starting untrusted children. The host authenticates the exact
frontend and every sender; a token or same-user connection alone is no grant.
"""
from __future__ import annotations

import array
import fcntl
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import struct

from PySide6.QtCore import QObject, QThread, Signal, Slot

MAX_METADATA = 8192
MAX_CONTENTS = 2*1024*1024  # Same first-profile text limit as the Editor.


class ProjectClientError(ValueError):
    pass


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ProjectClientError('The saving service returned invalid metadata.')
        result[key] = value
    return result


def _constant(_value):
    raise ProjectClientError('The saving service returned invalid metadata.')


def _digest(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


class ProjectConnection:
    def __init__(self, endpoint: Path, token: str, root: Path, name: str, editable: bool):
        runtime = Path('/run/user')/str(os.getuid())
        if (os.getuid() == 0 or endpoint.parent != runtime
                or not re.fullmatch('invariant-gate-[0-9a-f]{16}', endpoint.name) or not _digest(token)
                or root.parent.parent != runtime or root.name != 'workspace'
                or not re.fullmatch('invariant-launch-[a-z0-9_]{8}', root.parent.name)
                or type(editable) is not bool or not isinstance(name, str) or not name or len(name) > 255
                or any(ord(character) < 32 or ord(character) == 127 for character in name)):
            raise ProjectClientError('The selected project connection is invalid.')
        self.root, self.name, self.editable = root, name, editable
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.socket.set_inheritable(False)
        self.socket.settimeout(12)
        self.closed = False
        try:
            self.socket.connect(str(endpoint))
            _pid, uid, gid = struct.unpack('=iII', self.socket.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if (uid, gid) != (os.getuid(), os.getgid()):
                raise ProjectClientError('The project connection belongs to another user.')
            self._send({'v': 1, 'op': 'ready', 'id': token})
            data, _ancillary, flags, _ = self.socket.recvmsg(2, 0, socket.MSG_CMSG_CLOEXEC)
            if data != b'G' or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                raise ProjectClientError('The selected project was not approved.')
        except BaseException:
            self.close()
            raise

    def relative(self, path: Path) -> str:
        try:
            value = path.relative_to(self.root).as_posix()
        except ValueError as error:
            raise ProjectClientError('Choose a file inside this project workspace.') from error
        parts = value.split('/')
        if (len(value.encode('utf-8')) > 4096 or '\\' in value
                or any(part in ('', '.', '..') or len(part.encode('utf-8')) > 255 for part in parts)
                or any(ord(character) < 32 or ord(character) == 127 for character in value)):
            raise ProjectClientError('Choose a relative project file name.')
        return value

    def _send(self, value, descriptor=-1):
        data = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        ancillary = [] if descriptor < 0 else [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [descriptor]))]
        if len(data) > MAX_METADATA or self.socket.sendmsg([data], ancillary) != len(data):
            raise ProjectClientError('The save request could not be sent completely.')

    def request(self, value: dict, descriptor=-1) -> dict:
        if self.closed:
            raise ProjectClientError('The saving connection is closed.')
        try:
            self._send(value, descriptor)
            data, _ancillary, flags, _ = self.socket.recvmsg(MAX_METADATA, 0, socket.MSG_CMSG_CLOEXEC)
            if not data or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                raise ProjectClientError('The save acknowledgment was incomplete.')
            reply = json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
            if (not isinstance(reply, dict) or type(reply.get('v')) is not int or reply['v'] != 1
                    or reply.get('id') != value['id'] or type(reply.get('ok')) is not bool):
                raise ProjectClientError('The save acknowledgment did not match this request.')
            base = {'v', 'id', 'ok'}
            if not reply['ok']:
                valid = ((set(reply) == base | {'error'} and reply['error'] in ('project_io', 'unavailable'))
                    or (set(reply) == base | {'error', 'recovery'} and reply['error'] == 'conflict'
                        and (reply['recovery'] is None or _digest(reply['recovery']))))
            elif value['op'] == 'revision':
                valid = set(reply) == base | {'revision'} and (reply['revision'] is None or _digest(reply['revision']))
            else:
                valid = (set(reply) == base | {'revision', 'recovery'} and _digest(reply['revision'])
                         and (reply['recovery'] is None or _digest(reply['recovery'])))
            if not valid:
                raise ProjectClientError('The saving service returned an invalid receipt.')
            return reply
        except BaseException:
            self.close()  # Never reuse a stream after unknown save completion.
            raise

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.socket.close()


class _SaveThread(QThread):
    completed = Signal(str, object)

    def __init__(self, connection: ProjectConnection, parent):
        super().__init__(parent)
        self.connection = connection
        self.tasks = queue.Queue(maxsize=4)
        self.revisions = {}
        self.stopping = False

    def run(self):
        while not self.stopping:
            task = self.tasks.get()
            if task is None:
                return
            identity, path, data = task
            descriptor = -1
            try:
                if path not in self.revisions:
                    reply = self.connection.request({'v': 1, 'op': 'revision', 'path': path, 'id': secrets.token_hex(32)})
                    if not reply['ok']:
                        self.completed.emit(identity, reply)
                        continue
                    self.revisions[path] = reply['revision']
                descriptor = os.memfd_create('invariant-editor-save', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                remaining = memoryview(data)
                while remaining:
                    written = os.write(descriptor, remaining)
                    if written <= 0:
                        raise ProjectClientError('The save contents could not be prepared.')
                    remaining = remaining[written:]
                fcntl.fcntl(descriptor, fcntl.F_ADD_SEALS,
                    fcntl.F_SEAL_SEAL | fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
                reply = self.connection.request({'v': 1, 'op': 'save', 'path': path, 'id': identity,
                    'size': len(data), 'revision': self.revisions[path]}, descriptor)
                if reply['ok']:
                    self.revisions[path] = reply['revision']
            except (OSError, ValueError, RecursionError):
                reply = {'ok': False, 'error': 'unconfirmed'}
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
            self.completed.emit(identity, reply)

    def stop(self):
        self.stopping = True
        self.connection.close()
        try:
            self.tasks.put_nowait(None)
        except queue.Full:
            pass


class ProjectClient(QObject):
    def __init__(self, connection: ProjectConnection, parent=None):
        super().__init__(parent)
        self.connection = connection
        self.callbacks = {}
        self.worker = _SaveThread(connection, self)
        self.worker.completed.connect(self._completed)
        self.worker.start()

    @property
    def root(self):
        return self.connection.root

    @property
    def name(self):
        return self.connection.name

    def save(self, path: Path, data: bytes, callback) -> None:
        relative = self.connection.relative(path)
        if not self.connection.editable:
            raise ProjectClientError('This project was opened for reading only.')
        if type(data) is not bytes or len(data) > MAX_CONTENTS or self.worker.stopping:
            raise ProjectClientError('The project save is unavailable or exceeds the text size limit.')
        identity = secrets.token_hex(32)
        self.callbacks[identity] = callback
        try:
            self.worker.tasks.put_nowait((identity, relative, data))
        except queue.Full as error:
            self.callbacks.pop(identity)
            raise ProjectClientError('Other files are still saving. Try again when they finish.') from error

    @Slot(str, object)
    def _completed(self, identity, reply):
        callback = self.callbacks.pop(identity, None)
        if callback is not None:
            callback(reply)

    def close(self) -> bool:
        self.worker.stop()
        if not self.worker.wait(2500):
            return False
        self.callbacks.clear()
        return True
