"""One frontend-owned project connection and serialized asynchronous saves.

Connect before starting untrusted children. The host authenticates the exact
frontend and every sender; a token or same-user connection alone is no grant.
"""
from __future__ import annotations

import array
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import struct
import stat
from types import MappingProxyType

from PySide6.QtCore import QObject, QThread, Signal, Slot
from workspace_changes import FileState, SealedUpload, WorkspaceReview, WorkspaceState

MAX_METADATA = 8192
MAX_CONTENTS = 2*1024*1024  # Same first-profile text limit as the Editor.
MAX_UPLOAD = 16*1024*1024


class ProjectClientError(ValueError):
    pass


class DraftBusy(ProjectClientError):
    """No request was enqueued; retaining and coalescing the latest edit is safe."""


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
        self.socket.settimeout(20)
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
            # Capture original private contents before Qt/PTY children start.
            with WorkspaceReview(root) as review:
                self.baseline = review.scan()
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
            elif value['op'] == 'draft':
                valid = (set(reply) == base | {'sequence','sha256','key'} and type(reply['sequence']) is int
                         and reply['sequence'] == value['sequence'] and reply['sha256'] == value['sha256']
                         and _digest(reply['key']))
            elif value['op'] == 'quiesce':
                valid = (set(reply) == base | {'stopped'} and type(reply['stopped']) is int
                         and 0 <= reply['stopped'] <= 64)
            elif value['op'] == 'revision':
                valid = set(reply) == base | {'revision'} and (reply['revision'] is None or _digest(reply['revision']))
            elif value['op'] in ('remove', 'rmdir'):
                valid = (set(reply) == base | {'revision', 'recovery'} and reply['revision'] is None
                         and _digest(reply['recovery']))
            else:
                valid = (set(reply) == base | {'revision', 'recovery'} and _digest(reply['revision'])
                         and (reply['recovery'] is None if value['op'] == 'mkdir'
                              else reply['recovery'] is None or _digest(reply['recovery'])))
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


@dataclass
class _Task:
    identity: str
    operation: str
    path: str
    data: bytes | None = None
    descriptor: int = -1
    size: int = 0
    mode: int | None = None
    sequence: int = 0

    def close(self):
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)


class _SaveThread(QThread):
    completed = Signal(str, object)

    def __init__(self, connection: ProjectConnection, parent):
        super().__init__(parent)
        self.connection = connection
        self.tasks = queue.Queue(maxsize=4)
        self.drafts = queue.Queue(maxsize=4)
        self.revisions = {}
        self.stopping = False

    def run(self):
        try:
            while not self.stopping:
                # Explicit project saves/mutations take priority over queued
                # recovery copies. Never interrupt an in-flight publication.
                try:
                    task = self.tasks.get(timeout=.05)
                except queue.Empty:
                    try:
                        task = self.drafts.get_nowait()
                    except queue.Empty:
                        continue
                if task is None:
                    return
                try:
                    if task.operation not in ('mkdir', 'quiesce', 'draft') and task.path not in self.revisions:
                        reply = self.connection.request({'v':1,'op':'revision','path':task.path,'id':secrets.token_hex(32)})
                        if not reply['ok']:
                            self.completed.emit(task.identity, reply)
                            continue
                        self.revisions[task.path] = reply['revision']
                    if task.operation in ('remove', 'rmdir') and self.revisions[task.path] is None:
                        reply = {'ok':False,'error':'conflict','recovery':None}
                    else:
                        value = {'v':1,'op':task.operation,'path':task.path,'id':task.identity}
                        if task.operation == 'quiesce':
                            del value['path']
                        elif task.operation not in ('mkdir','draft'):
                            value['revision'] = self.revisions[task.path]
                        if task.operation in ('save','draft'):
                            if task.descriptor < 0:
                                task.descriptor = os.memfd_create('invariant-editor-save', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                                remaining = memoryview(task.data)
                                while remaining:
                                    written = os.write(task.descriptor, remaining)
                                    if written <= 0:
                                        raise ProjectClientError('The save contents could not be prepared.')
                                    remaining = remaining[written:]
                                fcntl.fcntl(task.descriptor, fcntl.F_ADD_SEALS,
                                    fcntl.F_SEAL_SEAL | fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
                            value['size'] = task.size
                            if task.operation == 'draft':
                                value.update(sequence=task.sequence,sha256=hashlib.sha256(task.data).hexdigest())
                            if task.mode is not None:
                                value['mode'] = task.mode
                        reply = self.connection.request(value, task.descriptor)
                        if reply['ok'] and task.operation not in ('quiesce','draft'):
                            self.revisions[task.path] = reply['revision']
                            if task.operation == 'rmdir':
                                for path in tuple(self.revisions):
                                    if path.startswith(task.path+'/'):
                                        self.revisions.pop(path)
                except (OSError, ValueError, RecursionError):
                    reply = {'ok':False,'error':'unconfirmed'}
                finally:
                    task.close()
                self.completed.emit(task.identity, reply)
        finally:
            # Queued sealed uploads are owned too, including cancellation
            # before the worker starts or while a previous save is in flight.
            for tasks in (self.tasks,self.drafts):
                while True:
                    try:
                        task = tasks.get_nowait()
                    except queue.Empty:
                        break
                    if task is not None:
                        task.close()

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
        self.baseline = connection.baseline
        self.review_owner = None
        self.draft_sequences = {}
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
        prior = self.baseline.files.get(relative)
        state = FileState((), hashlib.sha256(data).hexdigest(), prior.mode if prior else 0o600, len(data))
        self._enqueue(_Task(secrets.token_hex(32), 'save', relative, data=data, size=len(data)), callback, state)

    def begin_review(self, owner):
        if self.review_owner is not None or self.callbacks or self.connection.closed:
            raise ProjectClientError('Wait for current saves to finish before reviewing changes.')
        self.review_owner = owner

    def draft(self, path: Path, data: bytes, callback):
        relative = self.connection.relative(path)
        if self.review_owner is not None:
            raise DraftBusy('Recovery waits while a project review is open.')
        if type(data) is not bytes or len(data) > MAX_CONTENTS:
            raise ProjectClientError('The recovery copy exceeds the text size limit.')
        if relative not in self.draft_sequences and len(self.draft_sequences) >= 64:
            raise ProjectClientError('This session has reached its recovery document limit.')
        sequence = self.draft_sequences.get(relative,0)+1
        self._enqueue(_Task(secrets.token_hex(32),'draft',relative,data=data,size=len(data),sequence=sequence),callback,None)
        self.draft_sequences[relative] = sequence

    def end_review(self, owner):
        if self.review_owner is owner and not self.callbacks:
            self.review_owner = None

    def save_upload(self, path: Path, upload: SealedUpload, callback, *, owner=None):
        relative = self.connection.relative(path)
        if type(upload) is not SealedUpload or type(upload.state) is not FileState:
            raise ProjectClientError('A sealed reviewed file is required.')
        info = os.fstat(upload.descriptor)
        required = fcntl.F_SEAL_SEAL | fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK
        if (not stat.S_ISREG(info.st_mode) or not 0 <= info.st_size == upload.state.size <= MAX_UPLOAD
                or fcntl.fcntl(upload.descriptor, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY
                or fcntl.fcntl(upload.descriptor, fcntl.F_GET_SEALS) & required != required
                or not upload.state.mode & 0o400 or upload.state.mode & ~0o777):
            raise ProjectClientError('The reviewed upload is not a bounded immutable readable file.')
        task = _Task(secrets.token_hex(32), 'save', relative, descriptor=os.dup(upload.descriptor),
                     size=upload.state.size, mode=upload.state.mode)
        self._enqueue(task, callback, upload.state, owner=owner)

    def mutate(self, operation, path: Path, callback, *, owner=None):
        if operation not in ('mkdir', 'remove', 'rmdir'):
            raise ProjectClientError('Choose a supported project-tree change.')
        relative = self.connection.relative(path)
        self._enqueue(_Task(secrets.token_hex(32), operation, relative), callback, None, owner=owner)

    def quiesce(self, callback, *, owner):
        if self.review_owner is not owner or owner is None:
            raise ProjectClientError('A final project review must own this checkpoint.')
        self._enqueue(_Task(secrets.token_hex(32), 'quiesce', ''), callback, None, owner=owner)

    def _enqueue(self, task, callback, state, *, owner=None):
        try:
            if (not self.connection.editable or self.connection.closed or self.worker.stopping
                    or (self.review_owner is not None and self.review_owner is not owner)):
                raise ProjectClientError('Saving is unavailable while another review is in progress or this project is read only.')
            self.callbacks[task.identity] = callback, task.operation, task.path, state
            (self.worker.drafts if task.operation=='draft' else self.worker.tasks).put_nowait(task)
        except queue.Full as error:
            self.callbacks.pop(task.identity, None)
            task.close()
            kind = DraftBusy if task.operation=='draft' else ProjectClientError
            raise kind('Other files are still saving. Try again when they finish.') from error
        except BaseException:
            self.callbacks.pop(task.identity, None)
            task.close()
            raise

    @Slot(str, object)
    def _completed(self, identity, reply):
        pending = self.callbacks.pop(identity, None)
        if pending is not None:
            callback, operation, path, state = pending
            if reply.get('ok') is True and operation not in ('quiesce','draft'):
                files, directories = dict(self.baseline.files), set(self.baseline.directories)
                if operation == 'save':
                    files[path] = state
                elif operation == 'mkdir':
                    directories.add(path)
                elif operation == 'remove':
                    files.pop(path, None)
                elif operation == 'rmdir':
                    files = {name:value for name,value in files.items() if not name.startswith(path+'/')}
                    directories = {name for name in directories if name != path and not name.startswith(path+'/')}
                self.baseline = WorkspaceState(MappingProxyType(files), frozenset(directories), self.baseline.unsupported)
            callback(reply)

    def close(self) -> bool:
        self.worker.stop()
        if not self.worker.wait(2500):
            return False
        self.callbacks.clear()
        return True
