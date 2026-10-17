"""Authenticate a blocked launch channel, without authorizing app execution.

The caller must still verify the peer executable, instance metadata, actual
namespaces, permissions and resource controls, then recheck the pinned process
is alive immediately before sending any approval. One worker owns each peer.
"""
from __future__ import annotations

import hmac
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import select
import socket
import struct
import stat
import sys

SO_PEERPIDFD = 77  # Linux 6.12 asm-generic/socket.h; introduced in Linux 6.5.


class LaunchPeerError(ValueError):
    pass


@contextmanager
def open_launch_listener(*, sender_credentials: bool = False):
    """Bind a private one-launch endpoint independently of the login umask."""
    if sys.platform != 'linux' or os.getuid() == 0 or type(sender_credentials) is not bool:
        raise LaunchPeerError('an ordinary user is required for app launches')
    runtime = Path('/run/user')/str(os.getuid())
    info = runtime.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise LaunchPeerError('the app launch runtime directory is not private')
    endpoint = runtime/('invariant-gate-'+secrets.token_hex(8))
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.set_inheritable(False)
    if sender_credentials:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    identity = None
    try:
        listener.bind(str(endpoint))
        info = endpoint.lstat()
        identity = info.st_dev, info.st_ino
        # The protected parent prevents other users from reaching the socket.
        # Set the file mode before listening rather than relying on umask 022.
        endpoint.chmod(0o600)
        info = endpoint.lstat()
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
                or (info.st_dev, info.st_ino) != identity or stat.S_IMODE(info.st_mode) != 0o600):
            raise LaunchPeerError('the app launch socket is not private')
        listener.listen(1)
        listener.settimeout(8)
        yield listener, endpoint
    finally:
        listener.close()
        if identity is not None:
            try:
                info = endpoint.lstat()
                if stat.S_ISSOCK(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                    endpoint.unlink()
            except FileNotFoundError:
                pass


class LaunchPeer:
    def __init__(self, pid: int, descriptor: int):
        self.pid = pid
        self.descriptor = descriptor

    def assert_alive(self) -> None:
        if self.descriptor < 0 or select.select([self.descriptor], [], [], 0)[0]:
            raise LaunchPeerError('the blocked launch peer has exited')

    @property
    def proc(self) -> Path:
        self.assert_alive()
        return Path('/proc')/str(self.pid)

    def close(self) -> None:
        descriptor, self.descriptor = self.descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)

    def __enter__(self):
        self.assert_alive()
        return self

    def __exit__(self, *_):
        self.close()


def receive_peer(connection: socket.socket, token: str) -> LaunchPeer:
    if os.getuid() == 0 or not isinstance(token, str) or not re.fullmatch('[0-9a-f]{64}', token):
        raise LaunchPeerError('an ordinary user and a fresh launch token are required')
    if (connection.family != socket.AF_UNIX
            or connection.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_SEQPACKET):
        raise LaunchPeerError('the launch channel must preserve Unix message boundaries')
    timeout = connection.gettimeout()
    descriptor = -1
    try:
        try:
            connection.settimeout(2)
            # No ancillary data is accepted. Truncated rights are discarded by
            # the kernel; MSG_CTRUNC rejects unexpected handles.
            request, _, flags, _ = connection.recvmsg(71, 0, socket.MSG_CMSG_CLOEXEC)
            if (flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC)
                    or not hmac.compare_digest(request, ('IVG1 '+token+'\n').encode())):
                raise LaunchPeerError('the launch request did not match this instance')
            pid, uid, gid = struct.unpack('=iII', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if pid <= 0 or uid != os.getuid() or gid != os.getgid():
                raise LaunchPeerError('the launch peer is not this local user')
            descriptor = struct.unpack('=i', connection.getsockopt(socket.SOL_SOCKET, SO_PEERPIDFD, 4))[0]
            os.set_inheritable(descriptor, False)
            peer = LaunchPeer(pid, descriptor)
            peer.assert_alive()
            info = dict(line.split(':', 1) for line in Path(f'/proc/self/fdinfo/{descriptor}').read_text().splitlines()
                        if ':' in line)
            if int(info.get('Pid', '-1')) != pid:
                raise LaunchPeerError('the kernel process reference did not match the launch peer')
            peer.assert_alive()
        finally:
            connection.settimeout(timeout)
    except BaseException as error:
        if descriptor >= 0:
            os.close(descriptor)
        if isinstance(error, (OSError, ValueError, struct.error)) and not isinstance(error, LaunchPeerError):
            raise LaunchPeerError('could not authenticate the blocked launch process') from error
        raise
    return peer
