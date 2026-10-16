"""Pin the root-owned native entry guard; this does not authorize an app.

The broker must separately verify the complete instance profile and budgets,
then recheck this identity and the pidfd immediately before any approval.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from launch_peer import LaunchPeer

GUARD_PATH = Path('/opt/invariant/libexec/launch-guard')
MANIFEST_PATH = Path('/usr/lib/invariant/launch-guard.json')
GUARD_BYTES = 65536
MANIFEST_BYTES = 4096


class GuardIdentityError(ValueError):
    pass


def inspect_elf(data: bytes) -> dict:
    """Check the same native layout at build time and in the trusted parent."""
    if len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01':
        raise GuardIdentityError('Guard is not a little-endian ELF64 binary')
    kind, machine = struct.unpack_from('<HH', data, 16)
    offset = struct.unpack_from('<Q', data, 32)[0]
    entry_size, count = struct.unpack_from('<HH', data, 54)
    if kind != 3 or machine != 62 or entry_size != 56 or not 1 <= count <= 32:
        raise GuardIdentityError('Guard must be an x86-64 position-independent executable')
    if offset + entry_size * count > len(data):
        raise GuardIdentityError('Truncated guard program headers')
    stack = False
    for index in range(count):
        header, flags = struct.unpack_from('<II', data, offset + index * entry_size)
        if header == 3:
            raise GuardIdentityError('Guard must not have a dynamic interpreter')
        if header == 1 and flags & 3 == 3:
            raise GuardIdentityError('Guard must not have a writable executable segment')
        if header == 0x6474e551:
            if flags & 1:
                raise GuardIdentityError('Guard must not have an executable stack')
            stack = True
    if not stack:
        raise GuardIdentityError('Guard needs an explicit non-executable stack header')
    return {'architecture': 'x86-64', 'pie': True, 'interpreter': False, 'executable_stack': False,
            'writable_executable_segments': False, 'size_bytes': len(data)}


def _snapshot(info: os.stat_result) -> tuple:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _owned(info: os.stat_result) -> None:
    if info.st_uid != 0 or info.st_mode & 0o022:
        raise GuardIdentityError('the OS launch guard has a writable or untrusted path')


def _open_root_file(path: Path, maximum: int, mode: int) -> int:
    """Walk by directory descriptors; never follow a replaceable symlink."""
    parts = PurePosixPath(str(path))
    if not parts.is_absolute() or '..' in parts.parts or len(parts.parts) < 2:
        raise GuardIdentityError('the OS launch guard path is invalid')
    directory = descriptor = -1
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
        directory = os.open('/', flags)
        _owned(os.fstat(directory))
        for name in parts.parts[1:-1]:
            child = os.open(name, flags, dir_fd=directory)
            try:
                _owned(os.fstat(child))
            except BaseException:
                os.close(child)
                raise
            os.close(directory)
            directory = child
        descriptor = os.open(parts.name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
        info = os.fstat(descriptor)
        _owned(info)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != mode
                or not 0 < info.st_size <= maximum):
            raise GuardIdentityError('the OS launch guard has an unsafe file type, mode or size')
        if 'security.capability' in os.listxattr(descriptor):
            raise GuardIdentityError('the OS launch guard must not carry file capabilities')
        result, descriptor = descriptor, -1
        return result
    except OSError as error:
        raise GuardIdentityError('the OS launch guard could not be opened safely') from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if directory >= 0:
            os.close(directory)


def _read(descriptor: int, maximum: int) -> tuple[bytes, tuple]:
    before = _snapshot(os.fstat(descriptor))
    data = os.pread(descriptor, maximum + 1, 0)
    if (len(data) > maximum or len(data) != before[6]
            or _snapshot(os.fstat(descriptor)) != before):
        raise GuardIdentityError('the OS launch guard changed while it was read')
    return data, before


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise GuardIdentityError('the OS launch guard manifest has duplicate fields')
        result[key] = value
    return result


class SystemGuard:
    def __init__(self, guard_path: Path, manifest_path: Path, guard_fd: int, manifest_fd: int,
                 guard_stat: tuple, manifest_stat: tuple, digest: str, manifest_digest: str, layout: dict):
        self.path = guard_path
        self._manifest_path = manifest_path
        self._guard_fd, self._manifest_fd = guard_fd, manifest_fd
        self._guard_stat, self._manifest_stat = guard_stat, manifest_stat
        self.sha256, self._layout = digest, layout
        self._manifest_digest = manifest_digest

    @property
    def layout(self) -> dict:
        return dict(self._layout)

    def _assert_open(self):
        if self._guard_fd < 0 or self._manifest_fd < 0:
            raise GuardIdentityError('the OS launch guard identity is closed')

    def assert_current(self) -> None:
        self._assert_open()
        for path, maximum, mode, pinned, expected, digest in (
                (self.path, GUARD_BYTES, 0o755, self._guard_fd, self._guard_stat, self.sha256),
                (self._manifest_path, MANIFEST_BYTES, 0o644, self._manifest_fd,
                 self._manifest_stat, self._manifest_digest)):
            current = _open_root_file(path, maximum, mode)
            try:
                if (_snapshot(os.fstat(current)) != expected
                        or _snapshot(os.fstat(pinned)) != expected):
                    raise GuardIdentityError('the pinned OS launch guard or manifest was replaced or changed')
                data, _ = _read(current, maximum)
                # A same-size rewrite can share a filesystem clock tick. Do
                # not substitute timestamp equality for content integrity.
                if hashlib.sha256(data).hexdigest() != digest:
                    raise GuardIdentityError('the pinned OS launch guard or manifest was replaced or changed')
            finally:
                os.close(current)

    def assert_peer(self, peer: LaunchPeer) -> None:
        from launch_peer import LaunchPeer
        if not isinstance(peer, LaunchPeer):
            raise GuardIdentityError('a pinned kernel launch peer is required')
        self.assert_current()
        peer.assert_alive()
        # This proc magic link must be followed to the actual executing inode.
        # The pidfd is checked before and after; the known static guard cannot
        # exec the app while waiting for approval on the authenticated channel.
        try:
            descriptor = os.open(peer.proc/'exe', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
            try:
                if _snapshot(os.fstat(descriptor)) != self._guard_stat:
                    raise GuardIdentityError('the launch peer is not executing the pinned OS-owned guard')
            finally:
                os.close(descriptor)
        except OSError as error:
            raise GuardIdentityError('the blocked launch executable could not be inspected') from error
        peer.assert_alive()
        self.assert_current()

    def close(self) -> None:
        descriptors = self._guard_fd, self._manifest_fd
        self._guard_fd = self._manifest_fd = -1
        try:
            if descriptors[0] >= 0:
                os.close(descriptors[0])
        finally:
            if descriptors[1] >= 0:
                os.close(descriptors[1])

    def __enter__(self):
        try:
            self.assert_current()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_):
        self.close()


def _open_guard(guard_path: Path, manifest_path: Path) -> SystemGuard:
    """Internal loader also exercised with real root-owned disposable fixtures."""
    guard_fd = manifest_fd = -1
    try:
        manifest_fd = _open_root_file(manifest_path, MANIFEST_BYTES, 0o644)
        raw, manifest_stat = _read(manifest_fd, MANIFEST_BYTES)
        metadata = json.loads(raw, object_pairs_hook=_unique_object)
        if (type(metadata) is not dict or set(metadata) != {'format', 'path', 'sha256', 'elf'}
                or type(metadata['format']) is not int or metadata['format'] != 1
                or metadata['path'] != str(guard_path) or not isinstance(metadata['sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', metadata['sha256'])):
            raise GuardIdentityError('the OS launch guard manifest format is invalid')
        guard_fd = _open_root_file(guard_path, GUARD_BYTES, 0o755)
        data, guard_stat = _read(guard_fd, GUARD_BYTES)
        digest = hashlib.sha256(data).hexdigest()
        layout = inspect_elf(data)
        if (metadata['sha256'] != digest
                or json.dumps(metadata['elf'], sort_keys=True) != json.dumps(layout, sort_keys=True)):
            raise GuardIdentityError('the OS launch guard does not match its manifest')
        result = SystemGuard(guard_path, manifest_path, guard_fd, manifest_fd,
                             guard_stat, manifest_stat, digest, hashlib.sha256(raw).hexdigest(), layout)
        result.assert_current()
        guard_fd = manifest_fd = -1
        return result
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise GuardIdentityError('the OS launch guard identity could not be read') from error
    finally:
        if guard_fd >= 0:
            os.close(guard_fd)
        if manifest_fd >= 0:
            os.close(manifest_fd)


def open_system_guard() -> SystemGuard:
    """Use fixed OS paths, never an app-supplied helper or manifest override."""
    if sys.platform != 'linux':
        raise GuardIdentityError('the OS launch guard requires Linux')
    return _open_guard(GUARD_PATH, MANIFEST_PATH)
