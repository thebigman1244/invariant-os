"""Attest a filtered preparation view before trusted Flatpak/runtime startup.

This is not the application sandbox. It removes implicit host integrations
from Flatpak's input view; the separate app guard/profile/budget still applies.
"""
from __future__ import annotations

import os
import fcntl
from pathlib import Path
import re
import stat

from guard_identity import SystemGuard
from aggregate_scope import AggregateScope
from instance_profile import _private_tmpfs_mounts, _read
from launch_peer import LaunchPeer
from isolation_scope import ScopeBudget, verify_kernel_budget
from scope_lease import ScopeLease
from workspace_grant import ProjectWorkspace

HIDDEN_DIRECTORIES = tuple(Path(name) for name in (
    '/run/systemd/journal', '/usr/local', '/usr/share/fonts', '/usr/share/icons',
    '/usr/share/pixmaps', '/var/cache/fontconfig', '/usr/lib/fontconfig/cache'))
BWRAP = Path('/usr/bin/bwrap')
PRIVATE_BYTES = 128 * 1024 * 1024
WORKSPACE_BYTES = 128 * 1024 * 1024
PREPARATION_BUDGET = ScopeBudget(memory=512*1024*1024, tasks=32, cpu_percent=100)


class PreparationError(ValueError):
    pass


class PreparationView:
    def __init__(self, guard: SystemGuard, endpoint: Path, token: str,
                 arguments: list[str], environment: dict[str, str], *, workspace: bool = False):
        if (os.getuid() == 0 or not isinstance(guard, SystemGuard)
                or not re.fullmatch('[0-9a-f]{64}', token)
                or not arguments or arguments[0] != '/usr/bin/flatpak'):
            raise PreparationError('an owned OS guard and fixed Flatpak preparation command are required')
        guard.assert_current()
        self.environment = dict(environment)
        # Bubblewrap updates PWD for --chdir. Its only permitted value is the
        # same fresh private home, rather than the caller's working directory.
        self.environment['PWD'] = environment['HOME']
        self.scratch = Path(environment['HOME']).parent
        if type(workspace) is not bool:
            raise PreparationError('Choose an explicit private workspace policy.')
        self.workspace = self.scratch/'workspace' if workspace else None
        if (self.scratch.parent != Path('/run/user')/str(os.getuid())
                or not re.fullmatch('invariant-launch-[a-z0-9_]{8}', self.scratch.name)):
            raise PreparationError('a fresh local launch directory is required')
        info = self.scratch.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise PreparationError('the preparation directory is not private')
        for key, name in (('HOME', 'home'), ('XDG_CONFIG_HOME', 'config'),
                          ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache')):
            if environment.get(key) != str(self.scratch/name):
                raise PreparationError('the preparation home/configuration must be fresh')
        self.guard_arguments = [str(guard.path), str(endpoint), token, *arguments]
        self.namespaces = {name: os.readlink('/proc/self/ns/'+name) for name in ('user', 'mnt', 'pid')}
        self.hidden = {}
        for path in HIDDEN_DIRECTORIES:
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0:
                raise PreparationError('an implicit host integration directory has unsafe identity: '+str(path))
            self.hidden[path] = info.st_dev, info.st_ino

    def command(self) -> list[str]:
        arguments = [str(BWRAP), '--bind', '/', '/', '--dev', '/dev', '--unshare-user',
            '--uid', str(os.getuid()), '--gid', str(os.getgid()), '--cap-drop', 'ALL',
            '--die-with-parent', '--perms', '0700', '--size', str(PRIVATE_BYTES),
            '--tmpfs', str(self.scratch)]
        for name in ('home', 'config', 'data', 'cache'):
            arguments += ['--perms', '0700', '--dir', str(self.scratch/name)]
        if self.workspace is not None:
            arguments += ['--perms', '0700', '--size', str(WORKSPACE_BYTES), '--tmpfs', str(self.workspace)]
        for path in self.hidden:
            arguments += ['--perms', '0700', '--size', '4096', '--tmpfs', str(path),
                          '--remount-ro', str(path)]
        # Keep the host PID namespace: systemd's user manager expects host PIDs
        # when Flatpak creates the real app scope. The app unshares PID later.
        return arguments+['--chdir', self.environment['HOME'], '--', *self.guard_arguments]

    def resource_lease(self, aggregate) -> ScopeLease:
        if type(aggregate) is not AggregateScope:
            raise PreparationError('The preparation needs a verified shared programming budget.')
        # The generic resource bootstrap deliberately clears its environment.
        # Recreate only this view's explicit whitelist inside bubblewrap.
        command = self.command()
        environment = ['--clearenv']
        for name, value in self.environment.items():
            environment += ['--setenv', name, value]
        command[1:1] = environment
        return ScopeLease(command, (), PREPARATION_BUDGET, aggregate=aggregate)

    def verify_resources(self, peer: LaunchPeer, lease: ScopeLease) -> dict:
        if (type(lease) is not ScopeLease or lease.aggregate is None or lease.closed
                or lease.group is None or lease.budget != PREPARATION_BUDGET):
            raise PreparationError('The preparation needs its owned shared resource lease.')
        peer.assert_alive()
        if _read(peer.proc/'cgroup', 4096).splitlines() != [('0::'+lease.relative).encode()]:
            raise PreparationError('The preparation guard is outside its owned resource scope.')
        verify_kernel_budget(lease.group, PREPARATION_BUDGET)
        lease.aggregate.verify_member(lease.group)
        return {'verified': True, 'scope': lease.relative, 'aggregate_group': lease.aggregate.relative,
                'memory_max': PREPARATION_BUDGET.memory, 'memory_swap_max': 0,
                'tasks_max': PREPARATION_BUDGET.tasks, 'cpu_percent': PREPARATION_BUDGET.cpu_percent,
                'memory_oom_group': 1}

    def verify(self, peer: LaunchPeer, guard: SystemGuard, process) -> dict:
        guard.assert_peer(peer)
        if process.poll() is not None:
            raise PreparationError('the owned preparation wrapper exited')
        proc = peer.proc
        status = dict(line.split(':', 1) for line in _read(proc/'status', 16384).decode().splitlines() if ':' in line)
        if peer.pid != process.pid and int(status.get('PPid', '-1')) != process.pid:
            raise PreparationError('the preparation guard is not the owned wrapper child')
        if (status.get('NoNewPrivs', '').strip() != '1' or status.get('TracerPid', '').strip() != '0'
                or any(int(status.get(name, '-1').strip(), 16) != 0
                       for name in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'))
                or status.get('Uid', '').split() != [str(os.getuid())]*4
                or status.get('Gid', '').split() != [str(os.getgid())]*4):
            raise PreparationError('the preparation guard retains unexpected privileges')
        command = _read(proc/'cmdline', 32768).split(b'\0')
        if command != [*(os.fsencode(value) for value in self.guard_arguments), b'']:
            raise PreparationError('the blocked preparation command is not the approved Flatpak request')
        environment = _read(proc/'environ', 32768).split(b'\0')
        expected = [os.fsencode(key+'='+value) for key, value in self.environment.items()]
        if sorted(environment) != sorted([*expected, b'']):
            actual_values = {piece.split(b'=', 1)[0]: piece for piece in environment if piece}
            expected_values = {piece.split(b'=', 1)[0]: piece for piece in expected}
            changed = sorted(os.fsdecode(key) for key in set(actual_values) | set(expected_values)
                             if actual_values.get(key) != expected_values.get(key))
            raise PreparationError('the blocked preparation environment is not the approved whitelist: '+', '.join(changed))
        namespaces = {name: os.readlink(proc/'ns'/name) for name in self.namespaces}
        if (any(namespaces[name] == self.namespaces[name] for name in ('user', 'mnt'))
                or namespaces['pid'] != self.namespaces['pid']):
            raise PreparationError('the preparation view has incorrect namespaces')
        private_mounts = _private_tmpfs_mounts(proc)
        root = proc/'root'
        devices = root/'dev'
        device_info = devices.lstat()
        if (not stat.S_ISDIR(device_info.st_mode) or ('/dev', device_info.st_dev) not in private_mounts
                or device_info.st_dev == Path('/dev').stat().st_dev):
            raise PreparationError('the preparation device directory is not private')
        # A plain root bind is nodev in a user namespace. Passing those device
        # mounts through to the later Flatpak breaks /dev/null even though its
        # inode and 0666 mode look correct. Supply only bwrap's minimal devices,
        # and check the actual mount permits opening the expected character nodes.
        for name, minor in (('null', 3), ('zero', 5), ('random', 8), ('urandom', 9)):
            path = devices/name
            info = path.lstat()
            if (not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(1, minor)
                    or stat.S_IMODE(info.st_mode) != 0o666):
                raise PreparationError('an expected preparation pseudo-device is invalid: '+name)
            descriptor = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
            os.close(descriptor)
        scratch = root/self.scratch.relative_to('/')
        info = scratch.lstat()
        if (not stat.S_ISDIR(info.st_mode) or (str(self.scratch), info.st_dev) not in private_mounts
                or os.statvfs(scratch).f_flag & os.ST_RDONLY or stat.S_IMODE(info.st_mode) != 0o700):
            raise PreparationError('preparation state is not a new private writable filesystem')
        expected = {'home', 'config', 'data', 'cache'} | ({'workspace'} if self.workspace is not None else set())
        if {path.name for path in scratch.iterdir()} != expected:
            raise PreparationError('the preparation state was populated before approval')
        for name in ('home', 'config', 'data', 'cache'):
            path = scratch/name
            child = path.lstat()
            if (not stat.S_ISDIR(child.st_mode) or child.st_dev != info.st_dev
                    or stat.S_IMODE(child.st_mode) != 0o700 or any(path.iterdir())):
                raise PreparationError('the preparation home/configuration is not empty and private')
        workspace = None
        if self.workspace is not None:
            path = root/self.workspace.relative_to('/')
            child = path.lstat()
            capacity = os.statvfs(path)
            if (not stat.S_ISDIR(child.st_mode) or child.st_dev == info.st_dev
                    or (str(self.workspace), child.st_dev) not in private_mounts
                    or child.st_uid != os.getuid() or stat.S_IMODE(child.st_mode) != 0o700
                    or capacity.f_flag & os.ST_RDONLY or capacity.f_frsize*capacity.f_blocks != WORKSPACE_BYTES
                    or any(path.iterdir())):
                raise PreparationError('the project workspace is not empty private bounded storage')
            workspace = {'filesystem': child.st_dev, 'inode': child.st_ino, 'capacity_bytes': WORKSPACE_BYTES}
        if (os.stat(proc/'cwd').st_dev, os.stat(proc/'cwd').st_ino) != (
                (scratch/'home').stat().st_dev, (scratch/'home').stat().st_ino):
            raise PreparationError('the preparation working directory is outside its private home')
        hidden = {}
        for original, original_identity in self.hidden.items():
            host = original.lstat()
            if (host.st_dev, host.st_ino) != original_identity:
                raise PreparationError('an implicit host integration directory changed during launch')
            path = root/original.relative_to('/')
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or (str(original), info.st_dev) not in private_mounts
                    or not os.statvfs(path).f_flag & os.ST_RDONLY or any(path.iterdir())):
                raise PreparationError('an implicit host integration directory was not filtered: '+str(original))
            hidden[str(original)] = {'filesystem': info.st_dev, 'inode': info.st_ino}
        peer.assert_alive()
        guard.assert_peer(peer)
        return {'preparer_pid': peer.pid, 'owned_wrapper_pid': process.pid,
                'private_state': True, 'private_state_filesystem': scratch.stat().st_dev,
                'private_pseudo_devices': True,
                'filtered_directories': hidden, 'workspace': workspace}

    def pin_workspace(self, peer: LaunchPeer, guard: SystemGuard, process) -> ProjectWorkspace:
        evidence = self.verify(peer, guard, process)
        if self.workspace is None or evidence['workspace'] is None:
            raise PreparationError('this session has no project workspace')
        descriptors = []
        try:
            descriptors.append(os.open(peer.proc/'root'/self.workspace.relative_to('/'),
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC))
            mount = os.open(peer.proc/'ns/mnt', os.O_RDONLY | os.O_CLOEXEC)
            descriptors.append(mount)
            # Bubblewrap may place its final guard in a child user namespace.
            # Joining that child cannot administer the mount namespace owned
            # by its ancestor. Ask nsfs for the mount's actual owning userns.
            owner = fcntl.ioctl(mount, 0xb701)  # NS_GET_USERNS, linux/nsfs.h
            descriptors.append(owner)
            os.set_inheritable(owner, False)
        except BaseException:
            for descriptor in descriptors:
                os.close(descriptor)
            raise
        identity = evidence['workspace']['filesystem'], evidence['workspace']['inode']
        # ProjectWorkspace adopts the descriptor and closes it on rejection.
        result = ProjectWorkspace(self.workspace, descriptors[0], identity, (descriptors[2], descriptors[1]))
        try:
            peer.assert_alive()
            guard.assert_peer(peer)
            return result
        except BaseException:
            result.close()
            raise
