"""Linux PTY lifecycle, kept independent of Qt for integration tests."""
from __future__ import annotations

import errno
import fcntl
import os
from pathlib import Path
import pty
import signal
import struct
import termios
import time


class PtySession:
    def __init__(self, command: list[str], cwd: Path | None = None, columns: int = 100, rows: int = 30):
        if not command:
            raise ValueError('a command is required')
        self.status: int | None = None
        self.closed = False
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                if cwd is not None:
                    os.chdir(cwd)
                os.environ['TERM'] = 'linux'
                os.environ['COLORTERM'] = 'truecolor'
                os.execvp(command[0], command)
            except OSError as error:
                os.write(2, f'invariant-terminal: {error}\r\n'.encode())
                os._exit(127)
        os.set_blocking(self.fd, False)
        self.resize(columns, rows)

    def resize(self, columns: int, rows: int) -> None:
        if not self.closed:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', max(1, rows), max(1, columns), 0, 0))

    def read(self) -> bytes | None:
        if self.closed:
            return b''
        try:
            return os.read(self.fd, 65536)
        except BlockingIOError:
            return None
        except OSError as error:
            if error.errno == errno.EIO:
                return b''  # Linux reports EOF this way when the last slave closes.
            raise

    def write(self, data: bytes) -> int:
        if self.closed:
            return 0
        try:
            return os.write(self.fd, data)
        except BlockingIOError:
            return 0

    def poll(self) -> int | None:
        if self.status is None:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)
        return self.status

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        os.close(self.fd)
        if self.poll() is not None:
            return
        try:
            os.killpg(self.pid, signal.SIGHUP)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + 0.2
        while self.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        if self.status is None:
            try:
                os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, status = os.waitpid(self.pid, 0)
            self.status = os.waitstatus_to_exitcode(status)
