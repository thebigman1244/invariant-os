"""Bounded recovery candidates and new-copy publication inside the IO worker.

Prepared records are untrusted hints, not authenticated or completed history.
Never resolve a record's path. Never replace or remove a retained candidate.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
import re
import stat
import unicodedata

from project_channel import MAX_CONTENTS, _check_contents, _constant, _unique
from project_store import RECOVERY, ProjectStoreError, _identity, _mount_id, _write_all
from sandbox import memory_file, seal

KEY = re.compile('[0-9a-f]{64}')
PAGE = 4


def valid_key(key):
    return isinstance(key, str) and KEY.fullmatch(key) is not None


def display_name(value):
    if not isinstance(value, str):
        return 'Retained copy'
    # Plain text only; remove controls, bidi overrides and surrogate escapes.
    text = ''.join(char if char.isprintable() and not unicodedata.category(char).startswith('C') else '\ufffd'
                   for char in value)
    return text[:96] or 'Retained copy'


@dataclass
class RecoveryCopy:
    descriptor: int
    size: int
    sha256: str

    def close(self):
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class RecoveryCatalog:
    def __init__(self, project):
        self.root = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                            dir_fd=project)
        try:
            self.device, self.mount = os.fstat(self.root).st_dev, _mount_id(self.root)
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

    @contextmanager
    def _directory(self):
        directory = -1
        try:
            try:
                directory = os.open(RECOVERY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                    | os.O_CLOEXEC, dir_fd=self.root)
            except FileNotFoundError:
                yield None
                return
            info = os.fstat(directory)
            if (info.st_dev != self.device or _mount_id(directory) != self.mount
                    or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
                raise ProjectStoreError('The recovery folder is not private to your account.')
            yield directory
        finally:
            if directory >= 0:
                os.close(directory)

    @contextmanager
    def _regular(self, directory, name, maximum):
        pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        descriptor = -1
        try:
            info = os.fstat(pinned)
            if (not stat.S_ISREG(info.st_mode) or info.st_dev != self.device
                    or _mount_id(pinned) != self.mount or info.st_uid != os.getuid()
                    or info.st_size > maximum):
                raise ProjectStoreError('This candidate cannot be previewed as a regular file.')
            descriptor = os.open('/proc/self/fd/'+str(pinned), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            if _identity(os.fstat(descriptor)) != _identity(info):
                raise ProjectStoreError('This candidate changed while opening it. Preview it again.')
            yield descriptor
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            os.close(pinned)

    def _label(self, directory, key, *, draft=False):
        try:
            with self._regular(directory, ('draft-record-' if draft else 'record-')+key+'.json', 32768) as descriptor:
                data = os.read(descriptor, 32769)
                if len(data) > 32768:
                    return 'Retained copy'
                value = json.loads(data, object_pairs_hook=_unique, parse_constant=_constant)
                if (isinstance(value, dict) and type(value.get('format')) is int
                        and value['format'] == 1 and value.get('request_id') == key):
                    return display_name(value.get('path'))
        except (OSError, ValueError, UnicodeError, RecursionError):
            pass
        return 'Retained copy'

    def page(self, offset=0):
        if type(offset) is not int or not 0 <= offset <= 512:
            raise ProjectStoreError('Choose a recovery page within the catalog limit.')
        with self._directory() as directory:
            if directory is None:
                return {'items': [], 'next': None}
            rows, count, total = [], 0, 0
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    if count > 512:
                        raise ProjectStoreError('The recovery folder exceeds the 512-entry review limit.')
                    info = entry.stat(follow_symlinks=False)
                    total += info.st_size
                    if total > 256*1024*1024:
                        raise ProjectStoreError('The recovery folder exceeds the 256 MiB review limit.')
                    draft = entry.name.startswith('draft-') and valid_key(entry.name[6:])
                    if draft or (entry.name.startswith('version-') and valid_key(entry.name[8:])):
                        key = entry.name[6:] if draft else entry.name[8:]
                        kind = (('draft' if draft else 'file') if stat.S_ISREG(info.st_mode)
                                and info.st_size <= (2*1024*1024 if draft else MAX_CONTENTS)
                                and info.st_uid == os.getuid() and info.st_dev == self.device else 'unsupported')
                        rows.append({'key': key, 'label': self._label(directory, key,draft=draft), 'kind': kind,
                                     'bytes': info.st_size, 'modified_ns': info.st_mtime_ns})
            rows.sort(key=lambda row: (row['modified_ns'], row['key']), reverse=True)
            return {'items': rows[offset:offset+PAGE],
                    'next': offset+PAGE if offset+PAGE < len(rows) else None}

    def snapshot(self, key, *, draft=False):
        if not valid_key(key) or type(draft) is not bool:
            raise ProjectStoreError('Choose a retained recovery candidate.')
        with self._directory() as directory:
            if directory is None:
                raise ProjectStoreError('There are no retained recovery copies in this project.')
            limit = 2*1024*1024 if draft else MAX_CONTENTS
            with self._regular(directory, ('draft-' if draft else 'version-')+key, limit) as source:
                before = os.fstat(source)
                descriptor = memory_file('invariant-recovery-preview')
                try:
                    digest, size = hashlib.sha256(), 0
                    while piece := os.read(source, min(65536, limit+1-size)):
                        size += len(piece)
                        if size > limit:
                            raise ProjectStoreError('The retained file exceeds the 16 MiB preview limit.')
                        digest.update(piece)
                        _write_all(descriptor, piece)
                    if (_identity(before) != _identity(os.fstat(source)) or size != before.st_size):
                        raise ProjectStoreError('This candidate changed during preview. Preview it again.')
                    seal(descriptor)
                    result = RecoveryCopy(descriptor, size, digest.hexdigest())
                    descriptor = -1
                    return result
                finally:
                    if descriptor >= 0:
                        os.close(descriptor)


def export_copy(directory, name, descriptor, size):
    """Publish sealed preview bytes under a new name, with no replacement."""
    if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name
            or '\\' in name or '\0' in name or len(os.fsencode(name)) > 255
            or name.casefold() == RECOVERY or any(unicodedata.category(c).startswith('C') for c in name)):
        raise ProjectStoreError('Choose a new file name within the selected folder.')
    if type(size) is not int or not 0 <= size <= MAX_CONTENTS:
        raise ProjectStoreError('A bounded recovery preview is required.')
    _check_contents(descriptor, size, MAX_CONTENTS)
    # Anonymous staging avoids a partially written named file and name-swap
    # attacks. Unsupported filesystems fail without a replacement fallback.
    staging = os.open('.', os.O_TMPFILE | os.O_WRONLY | os.O_CLOEXEC, 0o600, dir_fd=directory)
    try:
        digest, offset = hashlib.sha256(), 0
        while offset < size:
            piece = os.pread(descriptor, min(65536, size-offset), offset)
            if not piece:
                raise ProjectStoreError('The recovery preview was incomplete.')
            digest.update(piece)
            _write_all(staging, piece)
            offset += len(piece)
        os.fsync(staging)
        # Proc-fd linkat(AT_SYMLINK_FOLLOW) works without CAP_DAC_READ_SEARCH.
        os.link('/proc/self/fd/'+str(staging), name, dst_dir_fd=directory, follow_symlinks=True)
        os.fsync(directory)
        return digest.hexdigest()
    finally:
        os.close(staging)
