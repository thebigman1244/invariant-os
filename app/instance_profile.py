"""Attest the first offline Flatpak profile while the known guard is blocked.

Expected deployments must come from trusted preflight, never from the peer's
metadata. This pins identity and permissions, not publisher/runtime trust. In
particular, runtime helpers can execute before the app entry guard. Production
registration and default GUI/file/network profiles remain separate work.
"""
from __future__ import annotations

import configparser
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import sys

from flatpak_scope import scope_name
from guard_identity import SystemGuard
from launch_peer import LaunchPeer
from workspace_grant import ProjectWorkspace


class InstanceProfileError(ValueError):
    pass


@dataclass(frozen=True)
class ExpectedDeployment:
    application: str
    runtime: str
    branch: str
    app_commit: str
    runtime_commit: str
    app_files: Path
    runtime_files: Path

    def __post_init__(self):
        scope_name(self.application, '0')
        if (not re.fullmatch(r'runtime/[A-Za-z_][A-Za-z0-9_.]*/x86_64/[A-Za-z0-9_.-]+', self.runtime)
                or not re.fullmatch(r'[A-Za-z0-9_.-]+', self.branch)
                or any(not re.fullmatch('[0-9a-f]{64}', value)
                       for value in (self.app_commit, self.runtime_commit))
                or any(not path.is_absolute() or '..' in path.parts
                       for path in (self.app_files, self.runtime_files))):
            raise InstanceProfileError('invalid approved deployment identity')


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino


def _private_tmpfs_mounts(proc: Path) -> set[tuple[str, int]]:
    """Recognize dedicated empty service mounts, not arbitrary foreign mounts.

    Flatpak uses a separate tmpfs for .X11-unix even when X11 is disabled.
    Its device must be absent from EVERY mount in the host namespace.
    """
    def rows(path):
        for line in _read(path, 512*1024).decode().splitlines():
            before, separator, after = line.partition(' - ')
            fields, filesystem = before.split(), after.split()
            if not separator or len(fields) < 6 or len(filesystem) < 3:
                raise InstanceProfileError('the instance mount inspection is invalid')
            try:
                major, minor = (int(value) for value in fields[2].split(':'))
                device = os.makedev(major, minor)
            except (ValueError, OverflowError) as error:
                raise InstanceProfileError('the instance mount device is invalid') from error
            yield fields[3], fields[4], device, filesystem[0]
    host_devices = {row[2] for row in rows(Path('/proc/self/mountinfo'))}
    return {(target, device) for root, target, device, filesystem in rows(proc/'mountinfo')
            if root == '/' and filesystem == 'tmpfs' and device not in host_devices}


def _private_empty_directory(path: Path, private_filesystem: Path, host_path: Path,
                             private_mounts: set[tuple[str, int]] | None = None) -> bool:
    try:
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or (info.st_dev != private_filesystem.stat().st_dev
                    and (str(host_path), info.st_dev) not in (private_mounts or set()))):
            return False
        if (host_path.exists() or host_path.is_symlink()) and _identity(path) == _identity(host_path):
            return False
        with os.scandir(path) as entries:
            return next(entries, None) is None
    except OSError:
        return False


def _read(path: Path, maximum: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise InstanceProfileError('the blocked instance has an invalid inspection file')
        data = bytearray()
        while True:
            piece = os.read(descriptor, min(65536, maximum+1-len(data)))
            if not piece:
                return bytes(data)
            data.extend(piece)
            if len(data) > maximum:
                raise InstanceProfileError('the blocked instance inspection record is too large')
    finally:
        os.close(descriptor)


class OfflineInstance:
    """Hold approved deployment directories and the one launch socket identity."""
    def __init__(self, expected: ExpectedDeployment, endpoint: Path, *, wayland: Path | None = None,
                 private_home: Path | None = None, require_filtered_host: bool = False,
                 workspace: ProjectWorkspace | None = None, project_endpoint: Path | None = None):
        if sys.platform != 'linux':
            raise InstanceProfileError('isolated app instances require Linux')
        if type(expected) is not ExpectedDeployment:
            raise InstanceProfileError('a validated deployment is required')
        runtime = Path('/run/user')/str(os.getuid())
        if (endpoint.parent != runtime
                or not re.fullmatch(r'invariant-gate-[0-9a-f]{16}', endpoint.name)):
            raise InstanceProfileError('the instance launch endpoint is invalid')
        info = endpoint.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise InstanceProfileError('the instance launch endpoint is not private')
        self.expected, self.endpoint = expected, endpoint
        self._socket_identity = info.st_dev, info.st_ino
        self.workspace, self.project_endpoint = workspace, project_endpoint
        self._project_socket_identity = None
        if (workspace is None) != (project_endpoint is None):
            raise InstanceProfileError('Project sessions require both the workspace and service grant.')
        if workspace is not None:
            if type(workspace) is not ProjectWorkspace:
                raise InstanceProfileError('An attested private project workspace is required.')
            if private_home is None or workspace.path.parent != private_home.parent or not require_filtered_host:
                raise InstanceProfileError('The project workspace belongs to another preparation session.')
            workspace.assert_current()
            if (project_endpoint.parent != runtime or project_endpoint == endpoint
                    or not re.fullmatch(r'invariant-gate-[0-9a-f]{16}', project_endpoint.name)):
                raise InstanceProfileError('The project service endpoint is invalid.')
            service = project_endpoint.lstat()
            if (not stat.S_ISSOCK(service.st_mode) or service.st_uid != os.getuid()
                    or stat.S_IMODE(service.st_mode) != 0o600):
                raise InstanceProfileError('The project service endpoint is not private.')
            self._project_socket_identity = service.st_dev, service.st_ino
        self.private_home = private_home
        if type(require_filtered_host) is not bool:
            raise InstanceProfileError('the implicit host integration policy is invalid')
        self.require_filtered_host = require_filtered_host
        if private_home is not None:
            if (private_home.parent.parent != runtime or private_home.name != 'home'
                    or not re.fullmatch(r'invariant-launch-[a-z0-9_]{8}', private_home.parent.name)):
                raise InstanceProfileError('the fresh instance home is invalid')
            home_info = private_home.lstat()
            if (not stat.S_ISDIR(home_info.st_mode) or home_info.st_uid != os.getuid()
                    or stat.S_IMODE(home_info.st_mode) != 0o700):
                raise InstanceProfileError('the fresh instance home is not private')
        self.wayland = wayland
        self._wayland_identity = None
        if wayland is not None:
            if wayland.parent != runtime or not re.fullmatch(r'wayland-[0-9]{1,5}', wayland.name):
                raise InstanceProfileError('the native Wayland endpoint is invalid')
            display = wayland.lstat()
            if not stat.S_ISSOCK(display.st_mode) or display.st_uid != os.getuid():
                raise InstanceProfileError('the native Wayland endpoint is unavailable')
            self._wayland_identity = display.st_dev, display.st_ino
        self._directories = []
        try:
            for path in (expected.app_files, expected.runtime_files):
                descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
                self._directories.append(descriptor)
        except BaseException:
            self.close()
            raise

    def close(self):
        descriptors, self._directories = self._directories, []
        for descriptor in descriptors:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def verify(self, peer: LaunchPeer, guard: SystemGuard, *, launcher_pid: int | None = None,
               preparation_filesystem: int | None = None) -> dict:
        if self.require_filtered_host and (type(preparation_filesystem) is not int or preparation_filesystem < 0):
            raise InstanceProfileError('the verified preparation filesystem identity is required')
        if len(self._directories) != 2:
            raise InstanceProfileError('the pinned instance profile is closed')
        guard.assert_peer(peer)
        proc = peer.proc
        status = dict(line.split(':', 1) for line in _read(proc/'status', 32768).decode().splitlines()
                      if ':' in line)
        if (status.get('NoNewPrivs', '').strip() != '1' or status.get('Seccomp', '').strip() != '2'
                or status.get('TracerPid', '').strip() != '0'
                or any(int(status.get(name, '-1'), 16) != 0
                       for name in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'))
                or status.get('Uid', '').split() != [str(os.getuid())]*4
                or status.get('Gid', '').split() != [str(os.getgid())]*4
                or not 0 <= int(_read(proc/'oom_score_adj', 32).strip()) <= 1000):
            raise InstanceProfileError('the blocked instance privilege or OOM policy is unsafe')
        process_fields = _read(proc/'stat', 4096).rpartition(b')')[2].split()
        if (len(process_fields) < 5 or process_fields[4] != b'0'
                or os.getsid(peer.pid) == os.getsid(0)):
            raise InstanceProfileError('the blocked instance retains the caller terminal or session')
        namespaces = {}
        for name in ('user', 'pid', 'mnt', 'net', 'ipc'):
            value = os.readlink(proc/'ns'/name)
            if value == os.readlink(Path('/proc/self/ns')/name):
                raise InstanceProfileError('the blocked instance shares the host '+name+' namespace')
            namespaces[name] = value
        metadata = configparser.ConfigParser(interpolation=None, strict=True)
        metadata.optionxform = str
        try:
            metadata.read_string(_read(proc/'root/.flatpak-info', 32768).decode())
        except (UnicodeError, configparser.Error) as error:
            raise InstanceProfileError('the blocked instance metadata is invalid') from error
        if metadata.defaults() or set(metadata.sections()) != {'Application', 'Instance', 'Context'}:
            raise InstanceProfileError('the offline instance has unexpected permission sections')
        app, instance, context = metadata['Application'], metadata['Instance'], metadata['Context']
        expected = self.expected
        if (dict(app) != {'name': expected.application, 'runtime': expected.runtime}
                or instance.get('app-commit') != expected.app_commit
                or instance.get('runtime-commit') != expected.runtime_commit
                or instance.get('app-path') != str(expected.app_files)
                or instance.get('runtime-path') != str(expected.runtime_files)
                or instance.get('branch') != expected.branch or instance.get('arch') != 'x86_64'
                or any(instance.get(name) != 'true' for name in
                       ('sandbox', 'session-bus-proxy', 'system-bus-proxy'))
                or any(instance.get(name, '') for name in
                       ('original-app-path', 'original-runtime-path', 'app-extensions', 'runtime-extensions'))):
            raise InstanceProfileError('the blocked instance does not match its approved deployment')
        instance_id = instance.get('instance-id', '')
        scope_name(expected.application, instance_id)
        grants = context.get('filesystems', '').split(';')
        grants = grants[:-1] if grants and grants[-1] == '' else grants
        allowed = {'xdg-run/'+self.endpoint.name+':ro', str(guard.path.parent)+':ro'}
        if self.workspace is not None:
            self.workspace.assert_current()
            allowed |= {str(self.workspace.path), 'xdg-run/'+self.project_endpoint.name+':ro'}
        permissions = {'filesystems'} if self.wayland is None else {'filesystems', 'sockets'}
        if (set(context) != permissions or len(grants) != len(allowed) or set(grants) != allowed
                or (self.wayland is not None and context.get('sockets') != 'wayland;')):
            raise InstanceProfileError('the offline instance has unexpected filesystem or socket permissions')
        root = proc/'root'
        for target, original, descriptor in (
                (root/'app', expected.app_files, self._directories[0]),
                (root/'usr', expected.runtime_files, self._directories[1])):
            info = os.fstat(descriptor)
            pinned = info.st_dev, info.st_ino
            if (_identity(target) != pinned or _identity(original) != pinned
                    or not os.statvfs(target).f_flag & os.ST_RDONLY):
                raise InstanceProfileError('the approved deployment is not mounted read-only')
        endpoint = root/self.endpoint.relative_to('/')
        if (_identity(self.endpoint) != self._socket_identity or _identity(endpoint) != self._socket_identity
                or not os.statvfs(endpoint).f_flag & os.ST_RDONLY
                or _identity(root/guard.path.relative_to('/')) != _identity(guard.path)
                or not os.statvfs(root/guard.path.parent.relative_to('/')).f_flag & os.ST_RDONLY):
            raise InstanceProfileError('the launch-only OS helper/socket bindings are not the expected read-only mounts')
        if self.workspace is not None:
            workspace = root/self.workspace.path.relative_to('/')
            info = workspace.lstat()
            service = root/self.project_endpoint.relative_to('/')
            if (not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != self.workspace.identity
                    or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
                    or os.statvfs(workspace).f_flag & os.ST_RDONLY
                    or _identity(service) != self._project_socket_identity
                    or _identity(self.project_endpoint) != self._project_socket_identity
                    or not os.statvfs(service).f_flag & os.ST_RDONLY):
                raise InstanceProfileError('The project workspace or service differs from its exact grant.')
        wayland_binding = None
        if self.wayland is not None:
            from wayland_binding import verify_binding
            wayland_binding = verify_binding(proc, self.wayland, self._wayland_identity,
                launcher_pid, _read(proc/'mountinfo', 512*1024))
        import pwd
        home = self.private_home or Path(pwd.getpwuid(os.getuid()).pw_dir)
        runtime = self.endpoint.parent
        directory_filesystems = {}
        for name, original in (('home', home), ('tmp', Path('/tmp')), ('runtime', runtime)):
            private = root/original.relative_to('/')
            if (private.stat().st_dev in (original.stat().st_dev, preparation_filesystem)
                    or os.statvfs(private).f_flag & os.ST_RDONLY):
                raise InstanceProfileError('the offline instance does not have fresh writable private directories')
            directory_filesystems[name] = private.stat().st_dev
        if self.workspace is not None and self.workspace.identity[0] in directory_filesystems.values():
            raise InstanceProfileError('The project workspace shares application home, cache or runtime storage.')
        if _identity(root/'dev') == _identity(Path('/dev')):
            raise InstanceProfileError('the offline instance shares the host device directory')
        forbidden = ['run/dbus/system_bus_socket', str(runtime.relative_to('/')/'bus')]
        if self.require_filtered_host:
            forbidden += ['run/systemd/journal/socket', 'run/systemd/journal/stdout',
                          'run/systemd/journal/dev-log', 'dev/log']
        for name in forbidden:
            if (root/name).exists() or (root/name).is_symlink():
                raise InstanceProfileError('the offline instance exposes a host service or device path: '+name)
        private_empty_paths = {}
        private_mounts = _private_tmpfs_mounts(proc)
        for name, base in (('tmp/.X11-unix', 'tmp'), ('dev/dri', 'dev'), ('dev/input', 'dev'),
                           ('dev/snd', 'dev'), ('dev/bus/usb', 'dev')):
            path = root/name
            if not path.exists() and not path.is_symlink():
                continue
            if not _private_empty_directory(path, root/base, Path('/')/name, private_mounts):
                raise InstanceProfileError('the offline instance exposes a shared or populated service/device path: '+name)
            info = path.stat()
            private_empty_paths[name] = {'filesystem': info.st_dev, 'inode': info.st_ino}
        filtered_integrations = {}
        if self.require_filtered_host:
            for name in ('fonts', 'local-fonts', 'fonts-cache', 'user-fonts', 'user-fonts-cache',
                         'share/icons', 'user-share/icons'):
                relative = 'run/host/'+name
                path = root/relative
                if not path.exists() and not path.is_symlink():
                    continue
                if (not _private_empty_directory(path, root/'tmp', Path('/')/relative, private_mounts)
                        or not os.statvfs(path).f_flag & os.ST_RDONLY):
                    raise InstanceProfileError('the instance exposes implicit host fonts/icons: '+relative)
                info = path.stat()
                filtered_integrations[relative] = {'filesystem': info.st_dev, 'inode': info.st_ino}
        peer.assert_alive()
        guard.assert_peer(peer)
        return {'application': expected.application, 'instance_id': instance_id,
                'namespaces': namespaces, 'private_directories': True,
                'read_only_deployments': True, 'launch_bindings': True,
                'host_bus_and_device_paths_absent': True, 'privileges_dropped': True,
                'native_wayland': self.wayland is not None,
                'wayland_binding': wayland_binding,
                'filtered_host_integrations_required': self.require_filtered_host,
                'preparation_state_not_shared': self.require_filtered_host,
                'filtered_integrations': filtered_integrations,
                'private_empty_paths': private_empty_paths,
                'private_directory_filesystems': directory_filesystems,
                'project_workspace_granted': self.workspace is not None}
