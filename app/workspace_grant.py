"""Owned capability for a launcher's separately attested private workspace.

Only trusted preparation code issues this object. A path or different device
number alone never establishes that a workspace is fresh or isolated.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat


class WorkspaceError(ValueError):
    pass


class ProjectWorkspace:
    def __init__(self, path: Path, descriptor: int, identity: tuple[int, int], namespaces: tuple[int, int]):
        self.path, self.descriptor, self.identity = path, descriptor, identity
        self.namespaces = namespaces
        self.namespace_ids = ()
        try:
            if (os.getuid() == 0 or not isinstance(path, Path)
                    or path.parent.parent != Path('/run/user')/str(os.getuid())
                    or not re.fullmatch('invariant-launch-[a-z0-9_]{8}', path.parent.name)
                    or path.name != 'workspace' or type(descriptor) is not int or descriptor < 0):
                raise WorkspaceError('An attested private launch workspace is required.')
            if type(namespaces) is not tuple or len(namespaces) != 2:
                raise WorkspaceError('Pinned preparation namespaces are required.')
            self.namespace_ids = tuple(os.readlink('/proc/self/fd/'+str(fd)) for fd in namespaces)
            if any(not identity.startswith(name+':[') or identity == os.readlink('/proc/self/ns/'+name)
                   for name, identity in zip(('user', 'mnt'), self.namespace_ids)):
                raise WorkspaceError('The project preparation namespaces are not private.')
            self.assert_current()
        except BaseException:
            self.close()
            raise

    def assert_current(self):
        if self.descriptor < 0:
            raise WorkspaceError('The private project workspace is closed.')
        info = os.fstat(self.descriptor)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700 or (info.st_dev, info.st_ino) != self.identity
                or os.fstatvfs(self.descriptor).f_flag & os.ST_RDONLY):
            raise WorkspaceError('The private project workspace changed identity or access.')
        if tuple(os.readlink('/proc/self/fd/'+str(fd)) for fd in self.namespaces) != self.namespace_ids:
            raise WorkspaceError('The pinned preparation namespaces changed identity.')
        return info

    def close(self):
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)
        descriptors, self.namespaces = self.namespaces, ()
        for descriptor in descriptors:
            os.close(descriptor)

    def __enter__(self):
        self.assert_current()
        return self

    def __exit__(self, *_):
        self.close()
