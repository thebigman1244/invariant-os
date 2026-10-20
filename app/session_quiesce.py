"""Host-owned final checkpoint for an already authenticated application scope.

Capture only at the blocked frontend boundary BEFORE untrusted children exist.
This is process control, not a launch grant. No app-supplied PID/group/command
is accepted. The caller must attest the frontend executable and confinement.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import select
import signal
import stat
import time

from flatpak_scope import FlatpakScope
from isolation_scope import ScopeError, control
from launch_peer import LaunchPeer

SUPERVISORS = ('/usr/bin/bwrap', '/usr/bin/flatpak',
               '/usr/libexec/flatpak-bwrap', '/usr/lib/flatpak/flatpak-bwrap')


def _read(path, maximum=16384):
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        data = os.read(descriptor, maximum+1)
        if len(data) > maximum:
            raise ScopeError('A process control record exceeded its bound.')
        return data
    finally:
        os.close(descriptor)


def _alive(peer):
    poller = select.poll()
    poller.register(peer.descriptor, select.POLLIN)
    return not poller.poll(0)


def _signature(peer, relative):
    if not _alive(peer):
        raise ScopeError('An approved session process has exited.')
    proc = Path('/proc')/str(peer.pid)
    if _read(proc/'cgroup').splitlines() != [('0::'+relative).encode()]:
        raise ScopeError('A session process is outside its approved scope.')
    status = dict(line.split(':',1) for line in _read(proc/'status').decode().splitlines() if ':' in line)
    uid = tuple(int(value) for value in status['Uid'].split())
    if len(uid) != 4 or uid[0] != os.getuid():
        raise ScopeError('A session process belongs to another account.')
    executable = (proc/'exe').stat()
    result = {'exe':(executable.st_dev,executable.st_ino), 'uids':uid,
        'parent':int(status['PPid'].strip()),
        'arguments':hashlib.sha256(_read(proc/'cmdline',256*1024)).hexdigest()}
    if not _alive(peer):
        raise ScopeError('A session process exited during inspection.')
    return result


@dataclass
class _Approved:
    peer: LaunchPeer
    signature: dict


class SessionCheckpoint:
    def __init__(self, scope: FlatpakScope, frontend: LaunchPeer):
        if type(scope) is not FlatpakScope or type(frontend) is not LaunchPeer or os.getuid() == 0:
            raise ScopeError('An owned ordinary-user application scope is required.')
        self.scope = scope
        self.frontend = LaunchPeer(frontend.pid,os.dup(frontend.descriptor))
        self.approved = {}
        self.directory = self.freezer = -1
        self.owns_freeze = False
        self.closed = False
        self.startup = []
        try:
            scope.verify(self.frontend)
            caller = _read('/proc/self/cgroup').decode().splitlines()
            if any(line == '0::'+scope.relative or line.startswith('0::'+scope.relative+'/') for line in caller):
                raise ScopeError('The checkpoint controller must remain outside the application scope.')
            self.directory = os.open(scope.group,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            info = os.fstat(self.directory)
            self.identity = info.st_dev,info.st_ino
            self.freezer = os.open('cgroup.freeze',os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,dir_fd=self.directory)
            trusted = set()
            for name in SUPERVISORS:
                path = Path(name)
                try:
                    info = path.stat()
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                    raise ScopeError('A system session supervisor has unsafe identity.')
                trusted.add((info.st_dev,info.st_ino))
            with self._frozen():
                members = self._members()
                if frontend.pid not in members:
                    raise ScopeError('The approved frontend is missing from its scope.')
                ancestors = set()
                parent = frontend.pid
                while parent in members and parent not in ancestors:
                    ancestors.add(parent)
                    with self._pin(parent) as pinned:
                        parent = _signature(pinned,scope.relative)['parent']
                for pid in members:
                    peer = self._pin(pid)
                    try:
                        signature = _signature(peer,scope.relative)
                        if pid != frontend.pid and (pid not in ancestors or signature['exe'] not in trusted):
                            name = os.path.basename(os.readlink(Path('/proc')/str(pid)/'exe'))
                            raise ScopeError(f'Unapproved startup scope process: {pid} ({name}).')
                        self.approved[pid] = _Approved(peer,signature)
                        self.startup.append({'pid':pid,'parent':signature['parent'],
                            'role':'frontend' if pid == frontend.pid else 'system supervisor'})
                    except BaseException:
                        peer.close()
                        raise
        except BaseException:
            self.close()
            raise

    def _pin(self,pid):
        descriptor = os.pidfd_open(pid)
        peer = LaunchPeer(pid,descriptor)
        try:
            _signature(peer,self.scope.relative)
            return peer
        except BaseException:
            peer.close()
            raise

    def _record(self,name):
        descriptor = os.open(name,os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,dir_fd=self.directory)
        try:
            data = os.read(descriptor,16385)
            if len(data) > 16384:
                raise ScopeError('The application scope record exceeded its bound.')
            return data.decode()
        finally:
            os.close(descriptor)

    def _check(self):
        if self.closed:
            raise ScopeError('This checkpoint controller is closed.')
        self.scope.verify(self.frontend)
        info = self.scope.group.stat()
        if (info.st_dev,info.st_ino) != self.identity:
            raise ScopeError('The application process group was replaced.')
        values = dict(line.split() for line in self._record('cgroup.stat').splitlines())
        if values.get('nr_descendants') != '0':
            raise ScopeError('An unexpected nested process group prevents a final checkpoint.')

    def _state(self):
        values = dict(line.split() for line in self._record('cgroup.events').splitlines())
        if values.get('frozen') not in ('0','1'):
            raise ScopeError('The kernel did not report the application pause state.')
        return values['frozen'] == '1'

    def _write_freeze(self,value):
        os.lseek(self.freezer,0,os.SEEK_SET)
        if os.write(self.freezer,b'1' if value else b'0') != 1:
            raise ScopeError('The application pause request was incomplete.')

    def _wait_state(self,value):
        deadline = time.monotonic()+2
        while self._state() is not value:
            if time.monotonic() >= deadline:
                raise ScopeError('The application pause state could not be confirmed.')
            time.sleep(.005)

    def _thaw(self):
        if not self.owns_freeze:
            return
        try:
            self._write_freeze(False)
            self._wait_state(False)
        except (OSError,ScopeError):
            # Independent recovery path if the direct control operation fails.
            # Manager success alone is never taken as kernel-state proof.
            control(self.scope.environment,'thaw',self.scope.unit)
            self._wait_state(False)
        self.owns_freeze = False

    @contextmanager
    def _frozen(self):
        self._check()
        if self._state():
            raise ScopeError('The application is already paused by another operation.')
        self.owns_freeze = True
        try:
            self._write_freeze(True)
            self._wait_state(True)
            self._check()
            yield
        finally:
            self._thaw()

    def _members(self):
        values = self._record('cgroup.procs').split()
        if (not values or len(values) > self.scope.budget.tasks
                or any(not value.isdecimal() or not 0 < int(value) < 2**31 for value in values)):
            raise ScopeError('The application process membership is invalid or unbounded.')
        return set(map(int,values))

    def stop_commands(self):
        """Pause, stop only non-approved members, thaw, then confirm all exits."""
        targets = []
        try:
            with self._frozen():
                live = {}
                for pid,approved in self.approved.items():
                    if not _alive(approved.peer):
                        if pid == self.frontend.pid:
                            raise ScopeError('The frontend exited before the final checkpoint.')
                        continue
                    if _signature(approved.peer,self.scope.relative) != approved.signature:
                        raise ScopeError('An approved frontend or supervisor changed identity.')
                    live[pid] = approved
                members = self._members()
                if self.frontend.pid not in members:
                    raise ScopeError('The frontend left the application scope.')
                for pid in members-live.keys():
                    try:
                        targets.append(self._pin(pid))
                    except ProcessLookupError:
                        pass
                if not self._state():
                    raise ScopeError('The application resumed before its commands could be stopped.')
                for peer in targets:
                    _signature(peer,self.scope.relative)
                    try:
                        signal.pidfd_send_signal(peer.descriptor,signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            # Never depend on fatal-signal progress while the scope is frozen.
            deadline = time.monotonic()+3
            while any(_alive(peer) for peer in targets):
                if time.monotonic() >= deadline:
                    raise ScopeError('Some commands have not exited. Keep this session open.')
                time.sleep(.005)
            self._check()
            members = self._members()
            if members-live.keys():
                raise ScopeError('Commands are still present after the checkpoint. Keep this session open.')
            if self._state():
                raise ScopeError('The frontend did not resume after the checkpoint.')
            return len(targets)
        finally:
            for peer in targets:
                peer.close()

    def close(self):
        if self.closed:
            return
        try:
            self._thaw()
        finally:
            for approved in self.approved.values():
                approved.peer.close()
            self.approved.clear()
            self.frontend.close()
            for name in ('freezer','directory'):
                descriptor = getattr(self,name)
                setattr(self,name,-1)
                if descriptor >= 0:
                    os.close(descriptor)
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()
