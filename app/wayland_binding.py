"""Verify Flatpak's private compositor security-context listener before exec.

The listener is created by our trusted Flatpak child, then handed to KWin.
Its kernel server credentials identify the process that called listen(), not
the compositor that subsequently accepts the transferred descriptor.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import select
import socket
import stat
import struct

from launch_peer import SO_PEERPIDFD


class WaylandBindingError(ValueError):
    pass


def socket_creator(path: Path, expected_pid: int) -> tuple[int, int]:
    if type(expected_pid) is not int or expected_pid <= 1:
        raise WaylandBindingError('the owned Flatpak launcher process is required')
    info = path.lstat()
    # Flatpak resets its umask to 022, so its listener normally has mode 0755.
    # Linux requires write permission to connect to a pathname stream socket;
    # read/search bits on the socket do not grant that permission. Keep other
    # users/groups from writing, rather than requiring an inherited umask.
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
            or not info.st_mode & stat.S_IWUSR or info.st_mode & 0o022):
        raise WaylandBindingError('the private Wayland listener has unsafe ownership or permissions')
    identity = info.st_dev, info.st_ino
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(1)
        connection.connect(str(path))
        pid, uid, gid = struct.unpack('iII', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if (pid, uid, gid) != (expected_pid, os.getuid(), os.getgid()):
            raise WaylandBindingError('the private Wayland listener was not created by the owned Flatpak process')
        descriptor = struct.unpack('=i', connection.getsockopt(socket.SOL_SOCKET, SO_PEERPIDFD, 4))[0]
        try:
            os.set_inheritable(descriptor, False)
            fields = dict(line.split(':', 1) for line in Path(f'/proc/self/fdinfo/{descriptor}').read_text().splitlines()
                          if ':' in line)
            if (int(fields.get('Pid', '-1')) != expected_pid
                    or select.select([descriptor], [], [], 0)[0]):
                raise WaylandBindingError('the private Wayland listener creator is no longer the live owned process')
        finally:
            os.close(descriptor)
    after = path.lstat()
    if (after.st_dev, after.st_ino) != identity:
        raise WaylandBindingError('the private Wayland listener changed during inspection')
    return identity


def verify_binding(proc: Path, original: Path, original_identity: tuple[int, int],
                   launcher_pid: int, mountinfo: bytes) -> dict:
    runtime = original.parent
    for index, path in enumerate((runtime, runtime/'.flatpak', runtime/'.flatpak/wl')):
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022
                or (index == 0 and stat.S_IMODE(info.st_mode) != 0o700)):
            raise WaylandBindingError('the private Wayland listener directory is unsafe')
    host = original.lstat()
    if not stat.S_ISSOCK(host.st_mode) or (host.st_dev, host.st_ino) != original_identity:
        raise WaylandBindingError('the approved desktop display changed')
    # Flatpak binds to /run/flatpak and creates a relative runtime-directory
    # alias. Inspect the actual mount, avoiding absolute proc-root symlinks.
    target_name = '/run/flatpak/'+original.name
    target = proc/'root'/target_name.lstrip('/')
    mounted = target.lstat()
    if (not stat.S_ISSOCK(mounted.st_mode)
            or not os.statvfs(target).f_flag & os.ST_RDONLY):
        raise WaylandBindingError('the private Wayland display is not mounted read-only')
    identity = mounted.st_dev, mounted.st_ino
    candidates = set()
    for line in mountinfo.decode().splitlines():
        before, separator, _after = line.partition(' - ')
        fields = before.split()
        if not separator or len(fields) < 6:
            raise WaylandBindingError('the Wayland mount inspection is invalid')
        if fields[4] != target_name:
            continue
        name = Path(fields[3]).name
        if not re.fullmatch(r'wayland-[A-Za-z0-9]{6}', name):
            continue
        source = runtime/'.flatpak/wl'/name
        info = source.lstat()
        if stat.S_ISSOCK(info.st_mode) and (info.st_dev, info.st_ino) == identity:
            candidates.add(source)
    if len(candidates) != 1:
        raise WaylandBindingError('the display is not the expected per-instance Wayland security context')
    source = candidates.pop()
    if socket_creator(source, launcher_pid) != identity:
        raise WaylandBindingError('the private Wayland socket is not the mounted listener')
    # The application resolves this alias inside its own mount namespace.
    alias = proc/'root'/runtime.relative_to('/')/original.name
    if os.readlink(alias) not in (target_name, '../../flatpak/'+original.name):
        raise WaylandBindingError('the application display alias is not the verified listener')
    after = original.lstat()
    if (after.st_dev, after.st_ino) != original_identity:
        raise WaylandBindingError('the approved desktop display changed')
    return {'security_context': True, 'listener_pid': launcher_pid,
            'socket_device': identity[0], 'socket_inode': identity[1]}
