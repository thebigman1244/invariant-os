"""Protect the trusted UI process before it creates any untrusted children.

This does not authenticate a file grant or isolate a child job. The launcher
must still approve the pinned frontend and per-message sender/scope identity.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys


class FrontendGuardError(ValueError):
    pass


def harden_frontend() -> None:
    if sys.platform != 'linux' or os.getuid() == 0:
        raise FrontendGuardError('The programming frontend requires an ordinary Linux user.')
    if len(os.listdir('/proc/self/task')) != 1:
        raise FrontendGuardError('Protect the frontend before starting application threads.')
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    if status.get('TracerPid', '').strip() != '0':
        raise FrontendGuardError('The frontend is already controlled by another process.')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    if libc.prctl(4, 0, 0, 0, 0) or libc.prctl(3, 0, 0, 0, 0) != 0:  # SET/GET_DUMPABLE
        raise FrontendGuardError('The frontend process protection could not be enforced.')
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
    if status.get('TracerPid', '').strip() != '0':
        raise FrontendGuardError('The frontend process protection was interrupted.')
