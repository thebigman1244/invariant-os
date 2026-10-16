"""Authenticate a blocked launch channel, without authorizing app execution.

The caller must still verify the peer executable, instance metadata, actual
namespaces, permissions and resource controls, then recheck the pinned process
is alive immediately before sending any approval. One worker owns each peer.
"""
from __future__ import annotations

import hmac
import os
from pathlib import Path
import re
import select
import socket
import struct

SO_PEERPIDFD = 77  # Linux 6.12 asm-generic/socket.h; introduced in Linux 6.5.


class LaunchPeerError(ValueError):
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
