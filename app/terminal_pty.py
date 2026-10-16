"""Linux PTY lifecycle, kept independent of Qt for integration tests."""
from __future__ import annotations

import errno
import fcntl
import os
from pathlib import Path
import pty
import signal
import struct
import subprocess
import sys
import termios
import time


class PtySession:
    def __init__(self, command: list[str], cwd: Path | None = None, columns: int = 100, rows: int = 30):
        if not command:
            raise ValueError('a command is required')
        self.status: int | None = None
        self.closed = False
        self.fd, slave = pty.openpty()
        try:
            # Size exists before the command starts, including its first prompt.
            self.resize(columns, rows)
            environment = dict(os.environ, TERM='linux', COLORTERM='truecolor')
            self.process = subprocess.Popen(
                [sys.executable, '-I', str(Path(__file__).with_name('terminal_child.py').resolve()),
                 str(cwd) if cwd is not None else '', *command],
                stdin=slave, stdout=slave, stderr=slave,
                env=environment, close_fds=True, start_new_session=True)
            self.pid = self.process.pid
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)
        os.set_blocking(self.fd, False)

    def resize(self, columns: int, rows: int) -> None:
        if not self.closed:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', max(1, rows), max(1, columns), 0, 0))

    def read(self, maximum: int = 65536) -> bytes | None:
        if self.closed:
            return b''
        try:
            return os.read(self.fd, maximum)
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
            self.status = self.process.poll()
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
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.status = self.process.wait()
