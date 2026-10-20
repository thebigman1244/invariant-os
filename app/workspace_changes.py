"""Review a private workspace without following shell-created links or devices.

This module grants no host access. Durable changes must still use the selected
project's authenticated service, retained revisions and explicit review.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import stat
from types import MappingProxyType

RECOVERY = '.invariant-recovery'


class WorkspaceError(ValueError):
    pass


class ReviewCancelled(WorkspaceError):
    pass


@dataclass(frozen=True)
class ReviewLimits:
    file_bytes: int = 16*1024*1024
    total_bytes: int = 128*1024*1024
    entries: int = 10000
    depth: int = 32

    def __post_init__(self):
        if any(type(value) is not int or value <= 0 for value in vars(self).values()):
            raise WorkspaceError('Review limits must be positive whole numbers.')


@dataclass(frozen=True)
class FileState:
    identity: tuple
    sha256: str
    mode: int
    size: int

    def same_contents(self, other):
        return self.sha256 == other.sha256 and self.size == other.size


@dataclass(frozen=True)
class WorkspaceState:
    files: object
    directories: frozenset
    unsupported: object

    def entry_type(self, path):
        if path in self.files:
            return 'file'
        if path in self.directories:
            return 'folder'
        return 'unsupported' if path in self.unsupported else None


@dataclass(frozen=True)
class Change:
    path: str
    kind: str
    entry_type: str | None
    before: FileState | None
    after: FileState | None
    previous_path: str | None = None


@dataclass
class SealedUpload:
    descriptor: int
    state: FileState

    def close(self):
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def changes(before: WorkspaceState, after: WorkspaceState):
    """Content/mode differences; inode replacements alone are not edits."""
    paths = set(before.files) | set(after.files) | before.directories | after.directories
    paths |= set(before.unsupported) | set(after.unsupported)
    result = []
    for path in sorted(paths):
        old, new = before.files.get(path), after.files.get(path)
        first, second = before.entry_type(path), after.entry_type(path)
        if second == 'unsupported':
            kind = 'unsupported'
        elif first is None:
            kind = 'added'
        elif second is None:
            kind = 'removed'
        elif first != second:
            kind = 'type_changed'
        elif old is not None and not old.same_contents(new):
            kind = 'modified'
        elif old is not None and old.mode != new.mode:
            kind = 'permissions'
        else:
            continue
        result.append(Change(path, kind, second, old, new))
    # A unique matching pair is a rename/copy-and-remove. Ambiguous copies stay
    # separate so review never guesses which old file the user meant to move.
    removed, added = {}, {}
    for row in result:
        if row.kind == 'removed' and row.before is not None:
            removed.setdefault((row.before.size, row.before.sha256), []).append(row)
        if row.kind == 'added' and row.after is not None:
            added.setdefault((row.after.size, row.after.sha256), []).append(row)
    for signature in removed.keys() & added.keys():
        if len(removed[signature]) == len(added[signature]) == 1:
            old, new = removed[signature][0], added[signature][0]
            result.remove(old)
            result.remove(new)
            result.append(Change(new.path, 'renamed', 'file', old.before, new.after, old.path))
    return tuple(sorted(result, key=lambda row: row.path))


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, info.st_uid, info.st_gid)


def _mount_id(descriptor):
    with open('/proc/self/fdinfo/'+str(descriptor), 'rb') as stream:
        data = stream.read(4097)
    entries = [line.split(b':', 1)[1].strip() for line in data.splitlines() if line.startswith(b'mnt_id:')]
    if len(data) > 4096 or len(entries) != 1 or not entries[0].isdigit():
        raise WorkspaceError('The workspace filesystem could not be identified.')
    return int(entries[0])


class WorkspaceReview:
    def __init__(self, root: Path, *, limits=ReviewLimits(), cancelled=None):
        self.root = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.limits, self.cancelled = limits, cancelled
        try:
            info = os.fstat(self.root)
            if info.st_uid != os.getuid():
                raise WorkspaceError('The workspace must belong to your account.')
            self.device, self.mount = info.st_dev, _mount_id(self.root)
        except BaseException:
            self.close()
            raise

    def close(self):
        descriptor, self.root = self.root, -1
        if descriptor >= 0:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _active(self):
        if self.root < 0:
            raise WorkspaceError('The workspace review is closed.')
        if self.cancelled is not None and self.cancelled.is_set():
            raise ReviewCancelled('Workspace review was cancelled. No project files were changed.')

    def _parts(self, path):
        if not isinstance(path, str):
            raise WorkspaceError('Choose a relative workspace file name.')
        parts = path.split('/')
        try:
            invalid = (not path or len(path.encode('utf-8')) > 4096 or '\\' in path
                or any(ord(character) < 32 or ord(character) == 127 for character in path)
                or parts[0].casefold() == RECOVERY
                or any(part in ('', '.', '..') or len(part.encode('utf-8')) > 255 for part in parts))
        except UnicodeError as error:
            raise WorkspaceError('The workspace file name is not valid UTF-8.') from error
        if invalid or len(parts) > self.limits.depth:
            raise WorkspaceError('Choose a bounded relative workspace file name.')
        return parts

    @contextmanager
    def _pin(self, directory, name):
        descriptor = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            if info.st_dev != self.device or _mount_id(descriptor) != self.mount:
                raise WorkspaceError('The workspace contains another mounted filesystem.')
            yield descriptor, info
        finally:
            os.close(descriptor)

    def _read(self, pinned, selected, destination=-1):
        descriptor = os.open('/proc/self/fd/'+str(pinned), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            before = os.fstat(descriptor)
            if _identity(before) != _identity(selected):
                raise WorkspaceError('A file changed while preparing review. Refresh the changes.')
            digest, size = hashlib.sha256(), 0
            while piece := os.read(descriptor, min(65536, self.limits.file_bytes+1-size)):
                self._active()
                size += len(piece)
                if size > self.limits.file_bytes:
                    raise WorkspaceError('A workspace file exceeds the review size limit.')
                digest.update(piece)
                if destination >= 0:
                    remaining = memoryview(piece)
                    while remaining:
                        written = os.write(destination, remaining)
                        if written <= 0:
                            raise WorkspaceError('The file snapshot could not be prepared.')
                        remaining = remaining[written:]
            after = os.fstat(descriptor)
            if _identity(before) != _identity(after) or size != before.st_size:
                raise WorkspaceError('A file changed during review. Refresh the changes.')
            # Two writes can share the filesystem's timestamp tick. Re-read
            # the bounded contents rather than treating stat equality as proof
            # of stability. This is detection, not a lock against a writer;
            # publication must use the exact sealed bytes the user reviewed.
            check, checked = hashlib.sha256(), 0
            while piece := os.pread(descriptor, min(65536, self.limits.file_bytes+1-checked), checked):
                self._active()
                checked += len(piece)
                if checked > self.limits.file_bytes:
                    raise WorkspaceError('A file changed during review. Refresh the changes.')
                check.update(piece)
            final = os.fstat(descriptor)
            if (_identity(before) != _identity(final) or checked != size
                    or check.digest() != digest.digest()):
                raise WorkspaceError('A file changed during review. Refresh the changes.')
            return FileState(_identity(final), digest.hexdigest(), stat.S_IMODE(final.st_mode) & 0o777, size)
        finally:
            os.close(descriptor)

    def scan(self):
        self._active()
        files, directories, unsupported = {}, set(), {}
        count = total = 0

        def visit(directory, components):
            nonlocal count, total
            self._active()
            before = os.fstat(directory)
            with os.scandir(directory) as entries:
                for entry in entries:
                    self._active()
                    count += 1
                    if count > self.limits.entries:
                        raise WorkspaceError('The workspace has too many entries to review.')
                    relative = '/'.join((*components, entry.name))
                    try:
                        self._parts(relative)
                    except WorkspaceError:
                        unsupported[relative] = 'unsupported name or nesting'
                        continue
                    with self._pin(directory, entry.name) as (pinned, info):
                        if stat.S_ISDIR(info.st_mode):
                            directories.add(relative)
                            child = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=pinned)
                            try:
                                visit(child, (*components, entry.name))
                            finally:
                                os.close(child)
                        elif stat.S_ISREG(info.st_mode) and info.st_size <= self.limits.file_bytes:
                            total += info.st_size
                            if total > self.limits.total_bytes:
                                raise WorkspaceError('The workspace exceeds the total review size limit.')
                            files[relative] = self._read(pinned, info)
                        else:
                            unsupported[relative] = 'link, special file, or file above the size limit'
            after = os.fstat(directory)
            if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
                raise WorkspaceError('A folder changed during review. Refresh the changes.')

        visit(self.root, ())
        return WorkspaceState(MappingProxyType(files), frozenset(directories), MappingProxyType(unsupported))

    def upload(self, path, expected: FileState):
        """Seal exactly the reviewed regular-file version, or fail without a save."""
        self._active()
        if type(expected) is not FileState:
            raise WorkspaceError('Review this file before keeping it.')
        parts = self._parts(path)
        directory, result = os.dup(self.root), -1
        try:
            for part in parts[:-1]:
                with self._pin(directory, part) as (pinned, info):
                    if not stat.S_ISDIR(info.st_mode):
                        raise WorkspaceError('A workspace folder changed into another type of entry.')
                    child = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=pinned)
                os.close(directory)
                directory = child
            with self._pin(directory, parts[-1]) as (pinned, info):
                if not stat.S_ISREG(info.st_mode) or _identity(info) != expected.identity:
                    raise WorkspaceError('This file changed after review. Refresh the changes.')
                result = os.memfd_create('invariant-workspace-upload', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                actual = self._read(pinned, info, result)
                if actual != expected:
                    raise WorkspaceError('This file changed after review. Refresh the changes.')
            fcntl.fcntl(result, fcntl.F_ADD_SEALS,
                fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            upload = SealedUpload(result, actual)
            result = -1
            return upload
        finally:
            os.close(directory)
            if result >= 0:
                os.close(result)
