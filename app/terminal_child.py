"""Acquire the PTY in a fresh interpreter, then replace it with the command.

No Python callback runs between fork and exec in the threaded Qt parent.
Popen has already established a new session and connected descriptors 0/1/2.
"""
import fcntl
import os
import sys
import termios

if __name__ == '__main__':
    try:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        os.tcsetpgrp(0, os.getpgrp())
        if sys.argv[1]:
            os.chdir(sys.argv[1])
        command = sys.argv[2:]
        os.execvpe(command[0], command, os.environ)
    except (OSError, ValueError, IndexError) as error:
        os.write(2, f'invariant-terminal: {error}\r\n'.encode())
        raise SystemExit(127)
