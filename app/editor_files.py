"""Bounded UTF-8 documents and atomic saves with external-change detection."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import secrets
import stat

MAX_BYTES = 2 * 1024 * 1024


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class Snapshot:
    identity: tuple[int, int, int, int, int]
    sha256: str
    mode: int


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def document_path(path: Path) -> Path:
    # Resolve the parent once, but never follow the document itself. Saving a
    # selected source file must not unexpectedly write through a new symlink.
    return path.absolute().parent.resolve(strict=True)/path.name


def _read(parent: int, name: str) -> tuple[str, Snapshot]:
    descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BYTES:
            raise DocumentError('Choose a regular UTF-8 text file smaller than 2 MiB.')
        data = bytearray()
        while len(data) <= MAX_BYTES:
            part = os.read(descriptor, min(65536, MAX_BYTES+1-len(data)))
            if not part:
                break
            data.extend(part)
        after = os.fstat(descriptor)
        if len(data) > MAX_BYTES:
            raise DocumentError('The file is larger than 2 MiB.')
        if _identity(before) != _identity(after) or len(data) != before.st_size:
            raise DocumentError('The file changed while opening it. Open it again.')
        text = bytes(data).decode('utf-8')
        if '\x00' in text:
            raise DocumentError('This file contains binary data. Choose a UTF-8 text file.')
        return text, Snapshot(_identity(after), hashlib.sha256(data).hexdigest(), stat.S_IMODE(after.st_mode))
    except UnicodeError as error:
        raise DocumentError('This editor opens UTF-8 text. The file uses another encoding.') from error
    finally:
        os.close(descriptor)


def read_document(path: Path) -> tuple[Path, str, Snapshot]:
    path = document_path(path)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        text, snapshot = _read(parent, path.name)
        return path, text, snapshot
    finally:
        os.close(parent)


def save_document(path: Path, text: str, expected: Snapshot | None) -> Snapshot:
    data = text.encode('utf-8')
    if len(data) > MAX_BYTES or '\x00' in text:
        raise DocumentError('Save UTF-8 text smaller than 2 MiB, without binary data.')
    path = document_path(path)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    temporary = '.invariant-save-'+secrets.token_hex(16)
    descriptor = None

    def check_current():
        if expected is None:
            try:
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise DocumentError('A file already exists there. Open it first or choose another name.')
        try:
            _text, current = _read(parent, path.name)
        except OSError as error:
            raise DocumentError('The file was removed or replaced. Use Save as to keep your changes.') from error
        if current != expected:
            raise DocumentError('The file changed outside the editor. Use Save as to keep both versions.')

    try:
        check_current()
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=parent)
        with os.fdopen(descriptor, 'wb') as stream:
            descriptor = None
            stream.write(data)
            # Preserve ordinary access/executable bits, never setuid/setgid.
            os.fchmod(stream.fileno(), (expected.mode & 0o777) if expected else 0o600)
            stream.flush()
            os.fsync(stream.fileno())
        check_current()
        if expected is None:
            # link() is an atomic no-replace publication on this filesystem.
            # A concurrent creator cannot be silently overwritten by Save as.
            os.link(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            os.unlink(temporary, dir_fd=parent)
        else:
            os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
        _text, snapshot = _read(parent, path.name)
        return snapshot
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            os.unlink(temporary, dir_fd=parent)
        except FileNotFoundError:
            pass
        os.close(parent)
