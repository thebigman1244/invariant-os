"""Fresh, offline command instances using Linux namespaces and libseccomp.

This is a console-program boundary, not desktop-wide isolation or a VM.
No host home, project directory, session bus, display socket or network is shared.
Missing enforcement is an error; there is no unsandboxed fallback.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import math
import os
from pathlib import Path
import platform
import signal
import stat
import subprocess
import sys

BWRAP = Path('/usr/bin/bwrap')
PRLIMIT = Path('/usr/bin/prlimit')
MAX_PROGRAM_BYTES = 64 * 1024 * 1024
MEMORY_BYTES = 1024 * 1024 * 1024
PRIVATE_BYTES = 32 * 1024 * 1024

# Deny high-risk kernel interfaces even when a future namespace/kernel change
# would otherwise make them available. Ordinary file/process syscalls remain;
# filesystem and network access are bounded by their mandatory namespaces.
DENIED_SYSCALLS = (
    'ptrace', 'process_vm_readv', 'process_vm_writev', 'bpf', 'perf_event_open',
    'keyctl', 'add_key', 'request_key', 'mount', 'umount2', 'pivot_root',
    'fsopen', 'fsconfig', 'fsmount', 'fspick', 'open_tree', 'move_mount', 'mount_setattr',
    'setns', 'unshare', 'userfaultfd', 'io_uring_setup', 'io_uring_enter',
    'io_uring_register', 'fanotify_init', 'init_module', 'finit_module',
    'delete_module', 'kexec_load', 'kexec_file_load', 'reboot', 'swapon',
    'swapoff', 'open_by_handle_at', 'name_to_handle_at',
)


class SandboxError(ValueError):
    pass


def seal(descriptor: int) -> None:
    import fcntl
    os.lseek(descriptor, 0, os.SEEK_SET)
    fcntl.fcntl(descriptor, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SEAL | fcntl.F_SEAL_SHRINK |
                fcntl.F_SEAL_GROW | fcntl.F_SEAL_WRITE)


def memory_file(name: str) -> int:
    return os.memfd_create(name, os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)


def program_snapshot(path: Path) -> int:
    """Snapshot one regular executable; never bind an application-chosen directory."""
    source_fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(source_fd, 'rb', buffering=0) as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_PROGRAM_BYTES:
            raise SandboxError('choose a regular executable no larger than 64 MiB')
        if not os.access(path, os.X_OK):
            raise SandboxError('the selected program is not executable')
        descriptor = memory_file('invariant-program')
        try:
            total = 0
            while data := source.read(1024 * 1024):
                total += len(data)
                if total > MAX_PROGRAM_BYTES:
                    raise SandboxError('program grew beyond the 64 MiB limit')
                remaining = memoryview(data)
                while remaining:
                    remaining = remaining[os.write(descriptor, remaining):]
            seal(descriptor)
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise


def seccomp_filter() -> int:
    """Compile a native-architecture cBPF policy with the maintained system library."""
    try:
        library = ctypes.CDLL('libseccomp.so.2', use_errno=True)
    except OSError as error:
        raise SandboxError('libseccomp2 is required for isolated execution') from error
    library.seccomp_init.argtypes = [ctypes.c_uint32]
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_release.argtypes = [ctypes.c_void_p]
    library.seccomp_release.restype = None
    library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    library.seccomp_syscall_resolve_name.restype = ctypes.c_int
    library.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    library.seccomp_rule_add.restype = ctypes.c_int
    library.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    library.seccomp_export_bpf.restype = ctypes.c_int
    context = library.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW; other architectures are rejected.
    if not context:
        raise SandboxError('could not create the syscall policy')
    descriptor = None
    try:
        for name in DENIED_SYSCALLS:
            number = library.seccomp_syscall_resolve_name(name.encode('ascii'))
            if number < 0 or library.seccomp_rule_add(context, 0x00050000 | errno.EPERM, number, 0) != 0:
                raise SandboxError(f'the system library cannot enforce the {name} syscall restriction')
        descriptor = memory_file('invariant-seccomp')
        if library.seccomp_export_bpf(context, descriptor) != 0:
            raise SandboxError('could not compile the syscall policy')
        seal(descriptor)
        return descriptor
    except BaseException:
        if descriptor is not None:
            os.close(descriptor)
        raise
    finally:
        library.seccomp_release(context)


def sandbox_command(program_fd: int, seccomp_fd: int, timeout: float) -> list[str]:
    limits = [str(PRLIMIT), '--core=0:0', f'--as={MEMORY_BYTES}:{MEMORY_BYTES}',
              f'--cpu={math.ceil(timeout)}:{math.ceil(timeout)}', '--fsize=16777216:16777216',
              '--nofile=64:64', '--nproc=256:256', '--']
    command = [str(BWRAP), '--unshare-user', '--unshare-pid', '--unshare-ipc',
               '--unshare-net', '--unshare-uts', '--unshare-cgroup-try',
               '--disable-userns', '--assert-userns-disabled', '--cap-drop', 'ALL',
               '--die-with-parent', '--new-session', '--hostname', 'invariant-app',
               '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin',
               '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'LC_ALL', 'C.UTF-8',
               '--setenv', 'HOME', '/home/user', '--setenv', 'USER', 'user',
               '--setenv', 'LOGNAME', 'user', '--setenv', 'TMPDIR', '/tmp',
               '--ro-bind', '/usr', '/usr']
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        path = Path('/') / name
        if path.is_symlink():
            command.extend(['--symlink', os.readlink(path), str(path)])
        elif path.is_dir():
            command.extend(['--ro-bind', str(path), str(path)])
    if Path('/usr/local').is_dir():
        command.extend(['--tmpfs', '/usr/local', '--remount-ro', '/usr/local'])
    command.extend(['--dir', '/etc'])
    for name in ('ld.so.cache', 'localtime'):
        path = Path('/etc') / name
        if path.is_file():
            command.extend(['--ro-bind', str(path), str(path)])
    command.extend(['--proc', '/proc', '--dev', '/dev', '--dir', '/run',
                    '--perms', '1777', '--size', str(PRIVATE_BYTES), '--tmpfs', '/dev/shm',
                    '--remount-ro', '/dev',
                    '--perms', '0700', '--size', str(PRIVATE_BYTES), '--tmpfs', '/home/user',
                    '--perms', '1777', '--size', str(PRIVATE_BYTES), '--tmpfs', '/tmp',
                    '--dir', '/app', '--perms', '0555', '--ro-bind-data', str(program_fd), '/app/program',
                    '--remount-ro', '/', '--chdir', '/home/user', '--seccomp', str(seccomp_fd),
                    '--', '/app/program'])
    return limits + command


@contextmanager
def prepared_command(program: Path, arguments: list[str], timeout: float):
    if platform.system() != 'Linux' or not hasattr(os, 'memfd_create'):
        raise SandboxError('isolated execution requires Linux with memfd and user namespaces')
    if os.geteuid() == 0:
        raise SandboxError('run isolated programs as an ordinary user, not root')
    if not math.isfinite(timeout) or not 0 < timeout <= 3600:
        raise SandboxError('timeout must be greater than 0 and at most 3600 seconds')
    if not BWRAP.is_file() or not PRLIMIT.is_file():
        raise SandboxError('bubblewrap and util-linux are required; the program was not started')
    import pwd
    homes = (Path.home(), Path(pwd.getpwuid(os.getuid()).pw_dir))
    if any(home.resolve().is_relative_to(Path('/usr').resolve()) for home in homes):
        raise SandboxError('home overlaps the shared system runtime; isolated execution was refused')
    descriptors = []
    try:
        descriptors.append(program_snapshot(program.resolve(strict=True)))
        descriptors.append(seccomp_filter())
        yield sandbox_command(*descriptors, timeout) + list(arguments), tuple(descriptors)
    finally:
        for descriptor in descriptors:
            os.close(descriptor)


def run_isolated(program: Path, arguments: list[str] | None = None, timeout: float = 10,
                 capture_output: bool = False) -> subprocess.CompletedProcess:
    with prepared_command(program, arguments or [], timeout) as (command, descriptors):
        process = subprocess.Popen(command, pass_fds=descriptors, start_new_session=True,
                                   env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'},
                                   stdout=subprocess.PIPE if capture_output else None,
                                   stderr=subprocess.PIPE if capture_output else None)
        try:
            output, error = process.communicate(timeout=timeout)
            code = process.returncode if process.returncode >= 0 else 128 - process.returncode
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as interrupted:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, error = process.communicate()
            code = 124 if isinstance(interrupted, subprocess.TimeoutExpired) else 130
            message = b'invariant: isolated execution timed out or was interrupted\n'
            if capture_output:
                error = (error or b'') + message
            else:
                sys.stderr.write(message.decode())
        return subprocess.CompletedProcess([str(program), *(arguments or [])], code, output, error)
