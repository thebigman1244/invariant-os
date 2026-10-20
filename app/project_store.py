"""Scoped regular-file storage and recovery for the trusted project broker.

Not a launch permission or network service. Callers must select the root,
authenticate the instance, own a cancellable worker and provide save/recovery UI.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import threading

RECOVERY = '.invariant-recovery'


class ProjectStoreError(ValueError):
    pass


class ProjectConflict(ProjectStoreError):
    def __init__(self, message: str, recovery_id: str | None = None):
        super().__init__(message)
        self.recovery_id = recovery_id


@dataclass(frozen=True)
class ProjectLimits:
    file_bytes: int = 16 * 1024 * 1024
    project_bytes: int = 128 * 1024 * 1024
    entries: int = 10000
    depth: int = 32
    recovery_bytes: int = 256 * 1024 * 1024
    recovery_entries: int = 512

    def __post_init__(self):
        if any(type(value) is not int or value <= 0 for value in vars(self).values()):
            raise ProjectStoreError('Project limits must be positive whole numbers.')


@dataclass(frozen=True)
class ProjectFile:
    data: bytes
    revision: str


@dataclass(frozen=True)
class SaveReceipt:
    revision: str | None
    recovery_id: str | None


@dataclass(frozen=True)
class WorkspaceCopy:
    files: int
    bytes: int


@dataclass(frozen=True)
class _Snapshot:
    identity: tuple
    sha256: str
    mode: int
    uid: int
    gid: int

    def same_displaced_file(self, other) -> bool:
        # rename changes ctime. Every other identity/content/access field still
        # has to match; a pre-rename check alone is not a compare-and-swap.
        return (self.identity[:-1] == other.identity[:-1] and self.sha256 == other.sha256
                and (self.mode, self.uid, self.gid) == (other.mode, other.uid, other.gid))


@dataclass(frozen=True)
class _DirectorySnapshot:
    identity: tuple
    mode: int
    uid: int
    gid: int
    size: int = field(compare=False)


def _directory_snapshot(info):
    return _DirectorySnapshot((info.st_dev, info.st_ino), stat.S_IMODE(info.st_mode),
                              info.st_uid, info.st_gid, info.st_size)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _mount_id(descriptor: int) -> int:
    with open('/proc/self/fdinfo/'+str(descriptor), 'rb') as stream:
        record = stream.read(4097)
    fields = [line.split(b':', 1)[1].strip() for line in record.splitlines() if line.startswith(b'mnt_id:')]
    if len(record) > 4096 or len(fields) != 1 or not fields[0].isdigit():
        raise ProjectStoreError('The project filesystem could not be identified.')
    return int(fields[0])


def _write_all(descriptor: int, data: bytes) -> None:
    remaining = memoryview(data)
    while remaining:
        count = os.write(descriptor, remaining)
        if count <= 0:
            raise OSError(errno.EIO, 'Project write did not make progress')
        remaining = remaining[count:]


def _exchange(first_dir: int, first: str, second_dir: int, second: str) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        operation = libc.renameat2
    except AttributeError as error:
        raise ProjectStoreError('This system cannot preserve the displaced file safely.') from error
    operation.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    operation.restype = ctypes.c_int
    if operation(first_dir, os.fsencode(first), second_dir, os.fsencode(second), 2):  # RENAME_EXCHANGE
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _move_new(first_dir: int, first: str, second_dir: int, second: str) -> None:
    """Move the actual inode without replacing an existing recovery/destination."""
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        operation = libc.renameat2
    except AttributeError as error:
        raise ProjectStoreError('This system cannot retain the removed entry safely.') from error
    operation.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    operation.restype = ctypes.c_int
    if operation(first_dir, os.fsencode(first), second_dir, os.fsencode(second), 1):  # RENAME_NOREPLACE
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


class ProjectStore:
    def __init__(self, root: Path, *, writable: bool = False, limits: ProjectLimits = ProjectLimits()):
        self._check_access(writable, limits)
        if not isinstance(root, Path) or not root.is_absolute() or '..' in root.parts:
            raise ProjectStoreError('Choose an absolute project folder and explicit access.')
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self._initialise(descriptor, writable, limits)

    @staticmethod
    def _check_access(writable, limits):
        if sys.platform != 'linux' or os.getuid() == 0:
            raise ProjectStoreError('Project storage requires an ordinary Linux user.')
        if type(writable) is not bool or type(limits) is not ProjectLimits:
            raise ProjectStoreError('Choose explicit project access and limits.')

    @classmethod
    def from_directory_fd(cls, descriptor: int, *, writable: bool = False,
                          limits: ProjectLimits = ProjectLimits()) -> 'ProjectStore':
        cls._check_access(writable, limits)
        if type(descriptor) is not int or descriptor < 0:
            raise ProjectStoreError('An owned project directory descriptor is required.')
        owned = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=descriptor)
        result = cls.__new__(cls)
        result._initialise(owned, writable, limits)
        return result

    def _initialise(self, descriptor: int, writable: bool, limits: ProjectLimits):
        self.root = self.recovery = -1
        self.writable, self.limits = writable, limits
        self._versions = {}
        self._directory_versions = {}
        self._receipts = {}
        self._exported = False
        self._lock = threading.RLock()
        try:
            self.root = descriptor
            info = os.fstat(self.root)
            if writable and info.st_uid != os.getuid():
                raise ProjectStoreError('Editable project folders must belong to this user.')
            self.device = info.st_dev
            self.mount = _mount_id(self.root)
            self._scan()
            if writable:
                try:
                    os.mkdir(RECOVERY, 0o700, dir_fd=self.root)
                except FileExistsError:
                    pass
                self.recovery = os.open(RECOVERY,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.root)
                private = os.fstat(self.recovery)
                if (private.st_dev != self.device or _mount_id(self.recovery) != self.mount
                        or private.st_uid != os.getuid()
                        or stat.S_IMODE(private.st_mode) != 0o700):
                    raise ProjectStoreError('The project recovery folder is not private.')
                try:
                    ignore = os.open('.gitignore', os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                     | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.recovery)
                except FileExistsError:
                    pass
                else:
                    try:
                        _write_all(ignore, b'*\n')
                        os.fsync(ignore)
                    finally:
                        os.close(ignore)
                pinned, info = self._pin_file(self.recovery, '.gitignore', 2)
                ignore = -1
                try:
                    if info.st_uid != os.getuid():
                        raise ProjectStoreError('The project recovery ignore rule is invalid.')
                    ignore = os.open('/proc/self/fd/'+str(pinned), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                    if os.read(ignore, 3) != b'*\n':
                        raise ProjectStoreError('The project recovery ignore rule is invalid.')
                finally:
                    if ignore >= 0:
                        os.close(ignore)
                    os.close(pinned)
                os.fsync(self.recovery)
                os.fsync(self.root)
        except BaseException:
            self.close()
            raise

    def _parts(self, name: str) -> list[str]:
        if (not isinstance(name, str) or not name or '\\' in name
                or any(ord(character) < 32 or ord(character) == 127 for character in name)):
            raise ProjectStoreError('Use a relative project file name.')
        try:
            encoded = name.encode('utf-8')
        except UnicodeError as error:
            raise ProjectStoreError('Use a valid UTF-8 project file name.') from error
        parts = name.split('/')
        if (len(encoded) > 4096 or len(parts) > self.limits.depth
                or any(part in ('', '.', '..') or len(part.encode('utf-8')) > 255 for part in parts)
                or parts[0].casefold() == RECOVERY):
            raise ProjectStoreError('The file name must stay inside the selected project.')
        return parts

    def _parent(self, name: str) -> tuple[int, str]:
        if self.root < 0:
            raise ProjectStoreError('The project session is closed.')
        parts = self._parts(name)
        descriptor = os.dup(self.root)
        try:
            for component in parts[:-1]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
                if os.fstat(descriptor).st_dev != self.device or _mount_id(descriptor) != self.mount:
                    raise ProjectStoreError('A project path crosses into another filesystem.')
            return descriptor, parts[-1]
        except BaseException:
            os.close(descriptor)
            raise

    def _pin_file(self, directory: int, name: str, maximum: int):
        pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        try:
            selected = os.fstat(pinned)
            if (not stat.S_ISREG(selected.st_mode) or selected.st_dev != self.device
                    or _mount_id(pinned) != self.mount or selected.st_size > maximum):
                raise ProjectStoreError('Choose a regular file within the project size limits.')
            return pinned, selected
        except BaseException:
            os.close(pinned)
            raise

    def _read(self, directory: int, name: str, *, contents: bool = True,
              maximum: int | None = None) -> tuple[bytes, _Snapshot]:
        # O_PATH pins the inode without opening a device driver or a FIFO.
        # Reopen only a verified regular inode through our own held descriptor;
        # a name swap cannot redirect that deliberate proc-fd dereference.
        limit = self.limits.file_bytes if maximum is None else min(maximum,self.limits.file_bytes)
        pinned, selected = self._pin_file(directory, name, limit)
        descriptor = -1
        try:
            descriptor = os.open('/proc/self/fd/'+str(pinned), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            before = os.fstat(descriptor)
            if (before.st_dev, before.st_ino) != (selected.st_dev, selected.st_ino):
                raise ProjectConflict('The selected project file changed while opening it.')
            data = bytearray()
            size = 0
            digest = hashlib.sha256()
            while piece := os.read(descriptor, min(65536, limit+1-size)):
                size += len(piece)
                if size > limit:
                    raise ProjectStoreError('The project file exceeds the size limit.')
                digest.update(piece)
                if contents:
                    data.extend(piece)
            after = os.fstat(descriptor)
            if (_identity(before) != _identity(after) or size != before.st_size
                    or (before.st_mode, before.st_uid, before.st_gid) != (after.st_mode, after.st_uid, after.st_gid)):
                raise ProjectConflict('The project file changed while opening it. Open it again.')
            return bytes(data), _Snapshot(_identity(after), digest.hexdigest(),
                                          stat.S_IMODE(after.st_mode), after.st_uid, after.st_gid)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            os.close(pinned)

    def _scan(self) -> tuple[int, int]:
        if self.root < 0:
            raise ProjectStoreError('The project session is closed.')
        entries = total = 0

        def visit(directory: int, components: tuple):
            nonlocal entries, total
            if len(components) > self.limits.depth:
                raise ProjectStoreError('The project has too many nested folders.')
            before = os.fstat(directory)
            with os.scandir(directory) as children:
                for entry in children:
                    if not components and entry.name.casefold() == RECOVERY:
                        continue
                    self._parts('/'.join((*components, entry.name)))
                    entries += 1
                    if entries > self.limits.entries:
                        raise ProjectStoreError('The project contains too many entries.')
                    info = entry.stat(follow_symlinks=False)
                    if info.st_dev != self.device:
                        raise ProjectStoreError('The project contains another mounted filesystem.')
                    if stat.S_ISDIR(info.st_mode):
                        child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                        | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
                        try:
                            if os.fstat(child).st_dev != self.device or _mount_id(child) != self.mount:
                                raise ProjectStoreError('The project contains another mounted filesystem.')
                            visit(child, (*components, entry.name))
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(info.st_mode):
                        child = os.open(entry.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
                        try:
                            current = os.fstat(child)
                            if (not stat.S_ISREG(current.st_mode) or current.st_dev != self.device
                                    or _mount_id(child) != self.mount):
                                raise ProjectStoreError('A project file crosses into another filesystem or is not regular.')
                            total += current.st_size
                            if current.st_size > self.limits.file_bytes or total > self.limits.project_bytes:
                                raise ProjectStoreError('The project exceeds its file or total size limit.')
                        finally:
                            os.close(child)
                    else:
                        raise ProjectStoreError('Project copies support regular files and folders only.')
            after = os.fstat(directory)
            if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
                raise ProjectConflict('The project folder changed while opening it. Open it again.')
        visit(self.root, ())
        return entries, total

    def read_file(self, name: str) -> ProjectFile:
        with self._lock:
            self._parts(name)
            if name not in self._versions and len(self._versions) >= self.limits.entries:
                raise ProjectStoreError('The project session has reached its file limit.')
            directory, filename = self._parent(name)
            try:
                data, snapshot = self._read(directory, filename)
            finally:
                os.close(directory)
            previous = self._versions.get(name)
            revision = previous[1] if previous and previous[0] == snapshot else secrets.token_hex(32)
            self._versions[name] = snapshot, revision
            return ProjectFile(data, revision)

    def revision_for(self, name: str) -> str | None:
        """Keep a copied file's revision; never refresh it from a later host edit."""
        with self._lock:
            self._parts(name)
            if self.root < 0:
                raise ProjectStoreError('The project session is closed.')
            known = self._versions.get(name) or self._directory_versions.get(name)
            return known[1] if known else None

    def copy_to(self, destination: int) -> WorkspaceCopy:
        """Fill one empty private filesystem before any app code is released.

        The trusted launcher must independently attest the owned namespace and
        destination mount. A caller-supplied fd alone is not a launch approval.
        On failure the caller discards this unreleased view; no host file changes.
        """
        with self._lock:
            if self.root < 0 or self._exported:
                raise ProjectStoreError('Open a fresh project session for this workspace.')
            info = os.fstat(destination)
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o700 or info.st_dev == self.device
                    or _mount_id(destination) == self.mount or os.listdir(destination)):
                raise ProjectStoreError('The workspace must be empty and on a separate private filesystem.')
            self._exported = True
            entries = files = total = 0

            def copy(source: int, target: int, components: tuple):
                nonlocal entries, files, total
                before = os.fstat(source)
                with os.scandir(source) as children:
                    for entry in children:
                        if not components and entry.name.casefold() == RECOVERY:
                            continue
                        relative = '/'.join((*components, entry.name))
                        self._parts(relative)
                        entries += 1
                        if entries > self.limits.entries:
                            raise ProjectStoreError('The project contains too many entries.')
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode):
                            child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                            | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=source)
                            out = -1
                            try:
                                if os.fstat(child).st_dev != self.device or _mount_id(child) != self.mount:
                                    raise ProjectStoreError('A project folder crosses into another filesystem.')
                                os.mkdir(entry.name, 0o700, dir_fd=target)
                                out = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                              | os.O_CLOEXEC, dir_fd=target)
                                copy(child, out, (*components, entry.name))
                                self._directory_versions[relative] = _directory_snapshot(os.fstat(child)), secrets.token_hex(32)
                            finally:
                                if out >= 0:
                                    os.close(out)
                                os.close(child)
                        else:
                            data, snapshot = self._read(source, entry.name)
                            total += len(data)
                            if total > self.limits.project_bytes:
                                raise ProjectStoreError('The project exceeds the workspace size limit.')
                            descriptor = os.open(entry.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                                 | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=target)
                            try:
                                _write_all(descriptor, data)
                                os.fchmod(descriptor, snapshot.mode & 0o777)
                            finally:
                                os.close(descriptor)
                            self._versions[relative] = snapshot, secrets.token_hex(32)
                            files += 1
                after = os.fstat(source)
                if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != (
                        after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
                    raise ProjectConflict('The project folder changed while copying. Open it again.')
            copy(self.root, destination, ())
            return WorkspaceCopy(files, total)

    def _recovery_usage(self) -> tuple[int, int]:
        entries = total = 0
        with os.scandir(self.recovery) as children:
            for entry in children:
                entries += 1
                info = entry.stat(follow_symlinks=False)
                if info.st_dev != self.device or entries > self.limits.recovery_entries:
                    raise ProjectStoreError('Review the project recovery folder before saving again.')
                if stat.S_ISDIR(info.st_mode) and re.fullmatch('version-[0-9a-f]{64}', entry.name):
                    try:
                        self._read_directory(self.recovery, entry.name)
                    except (OSError, ProjectStoreError) as error:
                        raise ProjectStoreError('Review the project recovery folder before saving again.') from error
                elif not stat.S_ISREG(info.st_mode):
                    raise ProjectStoreError('Review the project recovery folder before saving again.')
                else:
                    pinned, _ = self._pin_file(self.recovery, entry.name, self.limits.recovery_bytes)
                    os.close(pinned)
                total += info.st_size
                if total > self.limits.recovery_bytes:
                    raise ProjectStoreError('Project recovery storage is full. Keep the private draft.')
        return entries, total

    def save_file(self, name: str, data: bytes, revision: str | None, request_id: str,
                  *, mode: int | None = None) -> SaveReceipt:
        with self._lock:
            self._parts(name)
            if not self.writable or self.recovery < 0:
                raise ProjectStoreError('This project was opened for reading only.')
            if (type(data) is not bytes or len(data) > self.limits.file_bytes
                    or (revision is not None and (not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{64}', revision)))
                    or not isinstance(request_id, str) or not re.fullmatch('[0-9a-f]{64}', request_id)
                    or (mode is not None and (type(mode) is not int or not 0 <= mode <= 0o777
                                             or not mode & 0o400))):
                raise ProjectStoreError('The project save request is invalid or too large.')
            digest = hashlib.sha256(data).hexdigest()
            request = ('save', name, digest, revision, mode)
            if request_id in self._receipts:
                previous, receipt = self._receipts[request_id]
                if previous != request:
                    raise ProjectStoreError('A save request identifier cannot be reused for different contents.')
                return receipt
            if len(self._receipts) >= self.limits.entries+self.limits.recovery_entries:
                raise ProjectStoreError('Reopen the project before making more save requests.')
            known = self._versions.get(name)
            if revision is not None and (known is None or known[1] != revision):
                raise ProjectConflict('This file has a newer project revision. Keep both versions.')
            directory, filename = self._parent(name)
            version = 'version-'+request_id
            record = 'record-'+request_id+'.json'
            staged = recorded = published = False
            try:
                old = None
                if revision is None:
                    try:
                        os.stat(filename, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise ProjectConflict('A project file already exists there. Choose another name.')
                else:
                    try:
                        _old_data, old = self._read(directory, filename, contents=False)
                    except (OSError, ProjectStoreError) as error:
                        raise ProjectConflict('The project file was removed or replaced. Keep the private draft.') from error
                    if old != known[0]:
                        raise ProjectConflict('The project file changed outside this session. Keep both versions.')
                    if old.uid != os.getuid():
                        raise ProjectStoreError('Editable project files must belong to this user.')
                entries, total = self._scan()
                if (entries+int(old is None) > self.limits.entries
                        or total-(old.identity[2] if old else 0)+len(data) > self.limits.project_bytes):
                    raise ProjectStoreError('Saving this file would exceed the project size limit.')
                recovery_entries, recovery_bytes = self._recovery_usage()
                metadata = json.dumps({'format': 1, 'state': 'prepared', 'path': name,
                    'replacement_sha256': digest, 'expected_sha256': old.sha256 if old else None,
                    'expected_identity': old.identity[:-1] if old else None,
                    'request_id': request_id},
                    ensure_ascii=True, separators=(',', ':')).encode()+b'\n'
                if (recovery_entries+2 > self.limits.recovery_entries or recovery_bytes
                        +max(len(data), old.identity[2] if old else 0)+len(metadata) > self.limits.recovery_bytes):
                    raise ProjectStoreError('Project recovery storage is full. Keep the private draft.')
                descriptor = os.open(version, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                     | os.O_CLOEXEC, 0o600, dir_fd=self.recovery)
                staged = True
                try:
                    _write_all(descriptor, data)
                    os.fchmod(descriptor, mode if mode is not None else (old.mode & 0o777 if old else 0o600))
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                descriptor = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                     | os.O_CLOEXEC, 0o600, dir_fd=self.recovery)
                recorded = True
                try:
                    _write_all(descriptor, metadata)
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                os.fsync(self.recovery)
                if old is None:
                    os.link(version, filename, src_dir_fd=self.recovery, dst_dir_fd=directory,
                            follow_symlinks=False)
                    published = True
                    os.unlink(version, dir_fd=self.recovery)
                    staged = False
                    os.unlink(record, dir_fd=self.recovery)
                    recorded = False
                else:
                    _exchange(self.recovery, version, directory, filename)
                    published = True
                    try:
                        self._sync_retained_file(version)
                    except ProjectStoreError as error:
                        raise ProjectConflict('A conflicting displaced version was retained for review.', request_id) from error
                os.fsync(directory)
                os.fsync(self.recovery)
                if old is not None:
                    try:
                        _displaced_data, displaced = self._read(self.recovery, version, contents=False)
                    except (OSError, ProjectStoreError) as error:
                        raise ProjectConflict('A conflicting displaced version was retained for review.', request_id) from error
                    if not old.same_displaced_file(displaced):
                        raise ProjectConflict('A writer raced the save. The displaced version was retained.', request_id)
                _current_data, current = self._read(directory, filename, contents=False)
                if (current.identity[2] != len(data) or current.sha256 != digest
                        or current.mode != (mode if mode is not None else (old.mode & 0o777 if old else 0o600))):
                    raise ProjectConflict('The file changed again after saving. Keep the private draft.',
                                          request_id if old else None)
                token = secrets.token_hex(32)
                self._versions[name] = current, token
                receipt = SaveReceipt(token, request_id if old else None)
                self._receipts[request_id] = request, receipt
                return receipt
            finally:
                # After publication, retain the actual displaced inode and its
                # prepared record even on a durability/read/conflict failure.
                # Never roll back over another writer or delete their version.
                errors = []
                try:
                    if not published:
                        for present, temporary in ((staged, version), (recorded, record)):
                            if present:
                                try:
                                    os.unlink(temporary, dir_fd=self.recovery)
                                except FileNotFoundError:
                                    pass
                                except OSError as error:
                                    errors.append(error)
                finally:
                    os.close(directory)
                if errors:
                    raise ProjectStoreError('An unfinished private save needs recovery review.') from errors[0]

    def _sync_retained_file(self, name, *, folder=False):
        if folder:
            pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.recovery)
            try:
                info = os.fstat(pinned)
                if not stat.S_ISDIR(info.st_mode) or info.st_dev != self.device or _mount_id(pinned) != self.mount:
                    raise ProjectStoreError('The retained folder was replaced or crosses another filesystem.')
            except BaseException:
                os.close(pinned)
                raise
        else:
            pinned, _info = self._pin_file(self.recovery, name, self.limits.file_bytes)
        descriptor = -1
        try:
            descriptor = os.open('/proc/self/fd/'+str(pinned), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
                                 | (os.O_DIRECTORY if folder else 0))
            os.fsync(descriptor)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            os.close(pinned)

    def _read_directory(self, directory, name):
        pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        child = -1
        try:
            info = os.fstat(pinned)
            if (not stat.S_ISDIR(info.st_mode) or info.st_dev != self.device
                    or _mount_id(pinned) != self.mount or info.st_uid != os.getuid()):
                raise ProjectConflict('The selected folder was replaced or is not owned by this account.')
            child = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=pinned)
            with os.scandir(child) as entries:
                if next(entries, None) is not None:
                    raise ProjectConflict('The folder is not empty. Keep and review its contents first.')
            after = os.fstat(child)
            if _identity(info) != _identity(after) or info.st_mode != after.st_mode:
                raise ProjectConflict('The selected folder changed during review.')
            return _directory_snapshot(after)
        finally:
            if child >= 0:
                os.close(child)
            os.close(pinned)

    def _mutation(self, operation, name, revision, request_id):
        self._parts(name)
        if not self.writable or self.recovery < 0:
            raise ProjectStoreError('This project was opened for reading only.')
        if (not isinstance(request_id, str) or not re.fullmatch('[0-9a-f]{64}', request_id)
                or (operation != 'mkdir' and (not isinstance(revision, str)
                                             or not re.fullmatch('[0-9a-f]{64}', revision)))):
            raise ProjectStoreError('A retained project revision and request identifier are required.')
        request = (operation, name, revision)
        if request_id in self._receipts:
            previous, receipt = self._receipts[request_id]
            if previous != request:
                raise ProjectStoreError('A request identifier cannot be reused for another change.')
            return request, receipt
        if len(self._receipts) >= self.limits.entries+self.limits.recovery_entries:
            raise ProjectStoreError('Reopen the project before making more change requests.')
        return request, None

    def _write_record(self, name, metadata, created):
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=self.recovery)
        try:
            created()
            _write_all(descriptor, metadata)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def create_directory(self, name, request_id):
        with self._lock:
            request, prior = self._mutation('mkdir', name, None, request_id)
            if prior is not None:
                return prior
            entries, _total = self._scan()
            if entries+1 > self.limits.entries:
                raise ProjectStoreError('Creating this folder would exceed the project entry limit.')
            directory, filename = self._parent(name)
            version, record = 'version-'+request_id, 'record-'+request_id+'.json'
            staged = recorded = published = False
            try:
                os.mkdir(version, 0o700, dir_fd=self.recovery)
                staged = True
                expected = self._read_directory(self.recovery, version)
                metadata = json.dumps({'format':1,'state':'prepared','operation':'mkdir',
                    'path':name,'request_id':request_id}, separators=(',', ':')).encode()+b'\n'
                count, size = self._recovery_usage()
                if count+1 > self.limits.recovery_entries or size+len(metadata) > self.limits.recovery_bytes:
                    raise ProjectStoreError('Project recovery storage is full.')
                def own_record():
                    nonlocal recorded
                    recorded = True
                self._write_record(record, metadata, own_record)
                child = os.open(version, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=self.recovery)
                try:
                    os.fsync(child)
                finally:
                    os.close(child)
                os.fsync(self.recovery)
                _move_new(self.recovery, version, directory, filename)
                published, staged = True, False
                os.fsync(directory)
                os.fsync(self.recovery)
                current = self._read_directory(directory, filename)
                if current != expected:
                    raise ProjectConflict('The new folder changed before it could be confirmed.')
                token = secrets.token_hex(32)
                self._directory_versions[name] = current, token
                os.unlink(record, dir_fd=self.recovery)
                recorded = False
                os.fsync(self.recovery)
                receipt = SaveReceipt(token, None)
                self._receipts[request_id] = request, receipt
                return receipt
            finally:
                try:
                    if not published:
                        if staged:
                            os.rmdir(version, dir_fd=self.recovery)
                        if recorded:
                            try:
                                os.unlink(record, dir_fd=self.recovery)
                            except FileNotFoundError:
                                pass
                finally:
                    os.close(directory)

    def remove_entry(self, name, revision, request_id, *, folder=False):
        with self._lock:
            if type(folder) is not bool:
                raise ProjectStoreError('Choose a file or empty-folder operation.')
            request, prior = self._mutation('rmdir' if folder else 'remove', name, revision, request_id)
            if prior is not None:
                return prior
            known = (self._directory_versions if folder else self._versions).get(name)
            if known is None or known[1] != revision:
                raise ProjectConflict('This entry has another project revision. Keep both versions.')
            directory, filename = self._parent(name)
            record, version = 'record-'+request_id+'.json', 'version-'+request_id
            recorded = published = False
            try:
                try:
                    old = self._read_directory(directory, filename) if folder else self._read(directory, filename, contents=False)[1]
                except (OSError, ProjectStoreError) as error:
                    raise ProjectConflict('The entry was removed, changed or is not an empty folder.') from error
                if old != known[0] or old.uid != os.getuid():
                    raise ProjectConflict('The entry changed outside this session. Keep both versions.')
                self._scan()
                count, size = self._recovery_usage()
                metadata = json.dumps({'format':1,'state':'prepared','operation':request[0],
                    'path':name,'request_id':request_id,'expected_sha256':None if folder else old.sha256,
                    'expected_identity':old.identity}, separators=(',', ':')).encode()+b'\n'
                retained_size = old.size if folder else old.identity[2]
                if count+2 > self.limits.recovery_entries or size+retained_size+len(metadata) > self.limits.recovery_bytes:
                    raise ProjectStoreError('Project recovery storage is full. Keep the workspace copy.')
                def own_record():
                    nonlocal recorded
                    recorded = True
                self._write_record(record, metadata, own_record)
                os.fsync(self.recovery)
                _move_new(directory, filename, self.recovery, version)
                published = True
                try:
                    self._sync_retained_file(version, folder=folder)
                except ProjectStoreError as error:
                    raise ProjectConflict('A conflicting removed version was retained for review.', request_id) from error
                os.fsync(directory)
                os.fsync(self.recovery)
                try:
                    displaced = self._read_directory(self.recovery, version) if folder else self._read(self.recovery, version, contents=False)[1]
                    matches = old == displaced if folder else old.same_displaced_file(displaced)
                except (OSError, ProjectStoreError) as error:
                    raise ProjectConflict('A conflicting removed entry was retained for review.', request_id) from error
                if not matches:
                    raise ProjectConflict('A writer raced this change. Its actual entry was retained.', request_id)
                try:
                    os.stat(filename, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise ProjectConflict('Another entry appeared after this change. It was kept.', request_id)
                self._versions.pop(name, None)
                self._directory_versions.pop(name, None)
                if folder:
                    for versions in (self._versions, self._directory_versions):
                        for path in tuple(versions):
                            if path.startswith(name+'/'):
                                versions.pop(path)
                receipt = SaveReceipt(None, request_id)
                self._receipts[request_id] = request, receipt
                return receipt
            finally:
                try:
                    if recorded and not published:
                        try:
                            os.unlink(record, dir_fd=self.recovery)
                        except FileNotFoundError:
                            pass
                finally:
                    os.close(directory)

    def close(self) -> None:
        with self._lock:
            for name in ('recovery', 'root'):
                descriptor = getattr(self, name, -1)
                setattr(self, name, -1)
                if descriptor >= 0:
                    os.close(descriptor)

    def __enter__(self):
        if self.root < 0:
            raise ProjectStoreError('The project session is closed.')
        return self

    def __exit__(self, *_):
        self.close()


DRAFT_FILE_BYTES = 2*1024*1024
DRAFT_SESSION_BYTES = 32*1024*1024
DRAFT_SESSION_FILES = 64


@dataclass(frozen=True)
class DraftReceipt:
    sequence: int
    sha256: str
    key: str


@dataclass(frozen=True)
class _DraftSlot:
    request: tuple
    receipt: DraftReceipt
    snapshot: _Snapshot
    metadata: _Snapshot


class DraftStore:
    """Coalesced recovery candidates, never project saves or launch authority.

    The trusted worker supplies a fresh launch namespace, not the app. Only the
    last acknowledged sequence/receipt per path is held. Old launch slots are
    never imported, changed or pruned by a new instance.
    """
    def __init__(self, store: ProjectStore, namespace: str):
        if (type(store) is not ProjectStore or not isinstance(namespace,str)
                or not re.fullmatch('[0-9a-f]{64}',namespace)):
            raise ProjectStoreError('A host-owned project and draft namespace are required.')
        self.store, self.namespace = store, namespace
        self.slots, self.blocked = {}, set()
        self.bytes = 0

    def save(self, name: str, data: bytes, sequence: int, request_id: str,
             expected_sha256: str) -> DraftReceipt:
        store = self.store
        with store._lock:
            store._parts(name)
            if not store.writable or store.recovery < 0 or store.root < 0:
                raise ProjectStoreError('This project has no writable recovery grant.')
            if (type(data) is not bytes or len(data) > min(DRAFT_FILE_BYTES,store.limits.file_bytes)
                    or type(sequence) is not int or not 0 < sequence < 2**63
                    or not isinstance(request_id,str) or not re.fullmatch('[0-9a-f]{64}',request_id)
                    or not isinstance(expected_sha256,str) or not re.fullmatch('[0-9a-f]{64}',expected_sha256)
                    or hashlib.sha256(data).hexdigest() != expected_sha256):
                raise ProjectStoreError('The recovery draft is invalid or exceeds the text limit.')
            if name in self.blocked:
                raise ProjectStoreError('An unconfirmed draft needs recovery review before this slot can change.')
            previous = self.slots.get(name)
            request = sequence, request_id, expected_sha256
            if previous is not None:
                if request == previous.request:
                    return previous.receipt
                if sequence <= previous.receipt.sequence or request_id == previous.request[1]:
                    raise ProjectStoreError('An older or reused draft request cannot replace a newer draft.')
            elif len(self.slots) >= DRAFT_SESSION_FILES:
                raise ProjectStoreError('This session has reached its recovery document limit.')
            old_size = previous.snapshot.identity[2] if previous else 0
            if self.bytes-old_size+len(data) > DRAFT_SESSION_BYTES:
                raise ProjectStoreError('This session has reached its recovery size limit.')
            key = hashlib.sha256((self.namespace+'\0'+name).encode('utf-8')).hexdigest()
            slot, label = 'draft-'+key, 'draft-record-'+key+'.json'
            stage_key = secrets.token_hex(32)
            stage, record = 'version-'+stage_key, 'record-'+stage_key+'.json'
            metadata = json.dumps({'format':1,'state':'candidate','kind':'draft',
                'path':name,'request_id':key},ensure_ascii=True,separators=(',',':')).encode()+b'\n'
            prepared = json.dumps({'format':1,'state':'prepared','operation':'draft_update',
                'path':name,'request_id':stage_key},ensure_ascii=True,separators=(',',':')).encode()+b'\n'
            count, size = store._recovery_usage()
            if (count+(2 if previous else 4) > store.limits.recovery_entries
                    or size+len(data)+len(prepared)+(0 if previous else len(metadata)) > store.limits.recovery_bytes):
                raise ProjectStoreError('Project recovery storage is full. Keep the editor open.')
            if previous is not None:
                try:
                    _data, current = store._read(store.recovery,slot,contents=False,maximum=DRAFT_FILE_BYTES)
                    _data, current_label = store._read(store.recovery,label,contents=False,maximum=32768)
                    if current != previous.snapshot or current_label != previous.metadata:
                        raise ProjectConflict('A retained draft changed outside this session.')
                except (OSError,ProjectStoreError) as error:
                    self.blocked.add(name)
                    raise ProjectConflict('The retained draft was replaced. Both versions need review.') from error
            created, published = [], False
            try:
                descriptor = os.open(stage,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                     0o600,dir_fd=store.recovery)
                created.append(stage)
                try:
                    os.fchmod(descriptor,0o600)
                    _write_all(descriptor,data)
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                store._write_record(record,prepared,lambda: created.append(record))
                if previous is None:
                    store._write_record(label,metadata,lambda: created.append(label))
                os.fsync(store.recovery)
                if previous is None:
                    os.link(stage,slot,src_dir_fd=store.recovery,dst_dir_fd=store.recovery,follow_symlinks=False)
                else:
                    _exchange(store.recovery,stage,store.recovery,slot)
                published = True
                # A sync/read failure after publication leaves both candidates
                # intact. Do not retry this slot or retire an unknown version.
                os.fsync(store.recovery)
                if previous is not None:
                    store._sync_retained_file(stage)
                    _data, displaced = store._read(store.recovery,stage,contents=False,maximum=DRAFT_FILE_BYTES)
                    if not previous.snapshot.same_displaced_file(displaced):
                        raise ProjectConflict('A writer raced the draft update. Its actual version was retained.',stage_key)
                _data, current = store._read(store.recovery,slot,contents=False,maximum=DRAFT_FILE_BYTES)
                _data, current_label = store._read(store.recovery,label,contents=False,maximum=32768)
                if (current.sha256 != expected_sha256 or current.identity[2] != len(data)
                        or current.mode != 0o600 or current.uid != os.getuid()
                        or current_label.sha256 != hashlib.sha256(metadata).hexdigest()
                        or current_label.mode != 0o600 or current_label.uid != os.getuid()):
                    raise ProjectConflict('The draft changed again before confirmation.',stage_key)
                # Only the actual previously acknowledged version (or our own
                # first-publication hardlink) may be retired during coalescing.
                os.unlink(stage,dir_fd=store.recovery)
                created.remove(stage)
                os.unlink(record,dir_fd=store.recovery)
                created.remove(record)
                os.fsync(store.recovery)
                # Removing the first hardlink changes the inode's ctime. Cache
                # the final identity, not its pre-cleanup link-count identity.
                _data, current = store._read(store.recovery,slot,contents=False,maximum=DRAFT_FILE_BYTES)
                if (current.sha256 != expected_sha256 or current.identity[2] != len(data)
                        or current.mode != 0o600 or current.uid != os.getuid()):
                    raise ProjectConflict('The draft changed after publication.',stage_key)
                receipt = DraftReceipt(sequence,expected_sha256,key)
                self.slots[name] = _DraftSlot(request,receipt,current,current_label)
                self.bytes = self.bytes-old_size+len(data)
                return receipt
            except BaseException:
                if published:
                    self.blocked.add(name)
                raise
            finally:
                if not published:
                    for temporary in reversed(created):
                        try:
                            os.unlink(temporary,dir_fd=store.recovery)
                        except FileNotFoundError:
                            pass
