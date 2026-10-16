"""Real local-bundle probes; this does not yet confine shipped desktop apps."""
import configparser
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import secrets
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from security_baseline import flatpak_fix_report
from launch_peer import open_launch_listener, receive_peer
from guard_identity import GuardIdentityError, open_system_guard
from instance_profile import ExpectedDeployment, InstanceProfileError, OfflineInstance
from flatpak_scope import apply_budget
from isolation_scope import ScopeBudget, populated


class FlatpakRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        supported = (platform.system() == 'Linux' and platform.machine().lower() in ('x86_64', 'amd64')
                     and os.geteuid() != 0 and Path('/usr/bin/flatpak').is_file())
        if not supported:
            if os.environ.get('INVARIANT_REQUIRE_FLATPAK_TESTS') == '1':
                raise RuntimeError('Required Flatpak runtime test backend is unavailable')
            raise unittest.SkipTest('ordinary Linux x86-64 user and Flatpak required')
        try:
            with open_system_guard() as guard:
                guard.assert_current()
        except GuardIdentityError as error:
            if os.environ.get('INVARIANT_REQUIRE_FLATPAK_TESTS') == '1':
                raise
            raise unittest.SkipTest(str(error))
        if not flatpak_fix_report()['passed']:
            raise RuntimeError('The reviewed Flatpak security fix is required before app probes')
        cls.temporary = tempfile.TemporaryDirectory(prefix='invariant-flatpak-')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        with tempfile.NamedTemporaryFile(dir=Path.home(), prefix='.invariant-private-probe-', delete=False) as secret:
            cls.host_secret = Path(secret.name)
            secret.write(b'dummy host secret')
        cls.addClassCleanup(cls.host_secret.unlink)
        cls.identity = 'org.invariant.Test' + secrets.token_hex(6)
        policy = Path('/usr/lib/systemd/user/app-flatpak-.scope.d/50-invariant.conf')
        expected = ROOT/'packaging/root/usr/lib/systemd/user/app-flatpak-.scope.d/50-invariant.conf'
        info = policy.lstat()
        if (policy.is_symlink() or not policy.is_file() or info.st_uid != 0 or info.st_mode & 0o022
                or policy.read_bytes() != expected.read_bytes()):
            raise RuntimeError('The installed root-owned app-scope OOM policy is required')
        app_data = Path.home()/'.var/app'/cls.identity
        if app_data.exists() or app_data.is_symlink():
            raise RuntimeError('Disposable app identity already has data')
        def remove_app_data():
            import shutil
            if app_data.exists() and not app_data.is_symlink() and app_data.parent == Path.home()/'.var/app':
                shutil.rmtree(app_data)
        cls.addClassCleanup(remove_app_data)
        cls.runtime = 'org.invariant.TestRuntime'
        cls.environment = dict(os.environ, FLATPAK_USER_DIR=str(cls.root/'installation'),
                               LC_ALL='C.UTF-8', FLATPAK_TTY_PROGRESS='0')
        cls.environment.pop('LD_PRELOAD', None)
        cls.environment.pop('LD_LIBRARY_PATH', None)
        runtime = cls.root/'runtime'
        (runtime/'usr/bin').mkdir(parents=True)
        (runtime/'files').mkdir()
        (runtime/'metadata').write_text('[Runtime]\nname='+cls.runtime+'\n')
        # A test-only bus client and its signed Debian package libraries. This
        # fixture is not the maintained GUI runtime required by the product.
        shutil.copyfile('/usr/bin/gdbus', runtime/'usr/bin/gdbus')
        (runtime/'usr/bin/gdbus').chmod(0o755)
        libraries = subprocess.check_output(['/usr/bin/ldd', '/usr/bin/gdbus'], text=True)
        import re
        for name in re.findall(r'(?:=>\s+|^\s*)(/\S+)', libraries, re.MULTILINE):
            source = Path(name)
            relative = source.relative_to('/usr') if source.is_relative_to('/usr') else Path(str(source).lstrip('/'))
            destination = runtime/'usr'/relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            destination.chmod(0o755)
        app = cls.root/'app'
        (app/'files/bin').mkdir(parents=True)
        (app/'export').mkdir()
        (app/'metadata').write_text('[Application]\nname='+cls.identity
            +'\nruntime='+cls.runtime+'/x86_64/test\ncommand=probe\n'
            # Deliberately broad bundle defaults must be removed by --sandbox.
            +'[Context]\nshared=network;ipc;\nsockets=x11;wayland;session-bus;system-bus;'
            +'\nfilesystems=home;host;\n')
        result = subprocess.run(['/usr/bin/cc', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
            '-Wl,-z,noexecstack', str(ROOT/'native/flatpak-probe.c'), '-o', str(app/'files/bin/probe')],
            capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError('Probe build failed: '+result.stderr)
        cls.probe_binary = app/'files/bin/probe'
        cls.repo = cls.root/'repo'
        cls.invoke('build-export', '--runtime', str(cls.repo), str(runtime), 'test')
        cls.invoke('build-export', str(cls.repo), str(app), 'test')
        cls.invoke('--user', 'remote-add', '--no-gpg-verify', 'local-test', cls.repo.as_uri())
        cls.invoke('--user', 'install', '-y', '--noninteractive', '--no-related', 'local-test',
                   'runtime/'+cls.runtime+'/x86_64/test', 'app/'+cls.identity+'/x86_64/test')
        app_ref = 'app/'+cls.identity+'/x86_64/test'
        runtime_ref = 'runtime/'+cls.runtime+'/x86_64/test'
        def files(ref):
            location = Path(cls.invoke('--user', 'info', '--show-location', ref).stdout.strip()).resolve(strict=True)
            return location/'files' if (location/'files').is_dir() else location
        cls.expected = ExpectedDeployment(cls.identity, runtime_ref, 'test',
            cls.invoke('--user', 'info', '--show-commit', app_ref).stdout.strip(),
            cls.invoke('--user', 'info', '--show-commit', runtime_ref).stdout.strip(),
            files(app_ref), files(runtime_ref))

    @classmethod
    def invoke(cls, *arguments):
        result = subprocess.run(['/usr/bin/flatpak', *arguments], env=cls.environment,
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError('Flatpak '+arguments[0]+' failed: '+result.stdout+'\n'+result.stderr)
        return result

    def probe(self, tag=None, write=False):
        endpoint = Path('/run/user')/str(os.getuid())/('invariant-probe-'+secrets.token_hex(8))
        self.addCleanup(endpoint.unlink, missing_ok=True)
        with socket.socket() as listener, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as local:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            local.bind(str(endpoint))
            local.listen(1)
            listener.settimeout(3)
            local.settimeout(3)
            # Positive controls prove that the same native probe can read the
            # dummy home file and connect to both real host listeners.
            control = subprocess.run([str(self.probe_binary), str(self.host_secret),
                str(listener.getsockname()[1]), secrets.token_hex(16), 'read', str(endpoint)],
                capture_output=True, text=True, timeout=10, check=True)
            control_report = json.loads(control.stdout)
            if not all(control_report[key] for key in ('host_file_visible', 'loopback_reachable', 'host_socket_reachable')):
                raise RuntimeError('The host positive control did not reach every test resource')
            for server in (listener, local):
                connection, _ = server.accept()
                connection.close()
            result = self.invoke('run', '--user', '--sandbox', '--command=/app/bin/probe',
                self.identity, str(self.host_secret), str(listener.getsockname()[1]), tag or secrets.token_hex(16),
                'write' if write else 'read', str(endpoint))
        report = json.loads(result.stdout)
        if directory := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            output = Path(directory)
            output.mkdir(exist_ok=True, parents=True)
            (output/(self._testMethodName+'-'+secrets.token_hex(3)+'.json')).write_text(json.dumps(report, indent=2))
        return report

    def test_bundle_host_file_network_and_socket_permissions_are_removed(self):
        report = self.probe()
        self.assertFalse(report['host_file_visible'])
        self.assertFalse(report['loopback_reachable'])
        self.assertFalse(report['host_socket_reachable'])
        self.assertEqual(report['display'], '')
        self.assertEqual(report['wayland'], '')
        # A bus address can name Flatpak's filtered proxy. Its presence alone
        # says nothing about host-control access; exercise actual calls below.
        for name in ('user', 'pid', 'mnt', 'net', 'ipc'):
            self.assertTrue(report['namespaces'][name], name)
            self.assertNotEqual(report['namespaces'][name], os.readlink('/proc/self/ns/'+name), name)

    def test_repeated_launches_have_fresh_writable_home_and_tmp(self):
        tag = secrets.token_hex(16)
        first = self.probe(tag, write=True)
        self.assertEqual(first['home_marker_before'], 0)
        self.assertEqual(first['tmp_marker_before'], 0)
        self.assertEqual(first['home_created'], 1)
        self.assertEqual(first['tmp_created'], 1)
        second = self.probe(tag)
        self.assertEqual(second['home_marker_before'], 0)
        self.assertEqual(second['tmp_marker_before'], 0)
        self.assertFalse((Path.home()/('invariant-probe-'+tag)).exists())

    def test_filtered_bus_denies_host_service_control_and_host_spawn_interface(self):
        cases = (
            ('org.freedesktop.systemd1', '/org/freedesktop/systemd1',
             'org.freedesktop.systemd1.Manager.GetUnit', 'init.scope'),
            ('org.freedesktop.Flatpak', '/org/freedesktop/Flatpak/Development',
             'org.freedesktop.DBus.Introspectable.Introspect'),
        )
        records = []
        for destination, path, method, *arguments in cases:
            command = ['call', '--session', '--dest', destination, '--object-path', path,
                       '--method', method, *arguments]
            host = subprocess.run(['/usr/bin/gdbus', *command], env=self.environment,
                                  capture_output=True, text=True, timeout=10)
            self.assertEqual(host.returncode, 0, host.stdout+host.stderr)
            if destination == 'org.freedesktop.Flatpak':
                self.assertIn('HostCommand', host.stdout)
            app = subprocess.run(['/usr/bin/flatpak', 'run', '--user', '--sandbox',
                '--command=/usr/bin/gdbus', self.identity, *command], env=self.environment,
                capture_output=True, text=True, timeout=15)
            records.append({'destination': destination, 'host_control_succeeded': host.returncode == 0,
                            'app_returncode': app.returncode, 'app_output': app.stdout+app.stderr})
            self.assertNotEqual(app.returncode, 0, app.stdout)
            self.assertRegex(app.stdout+app.stderr,
                r'AccessDenied|ServiceUnknown|NameHasNoOwner|Error connecting: Could not connect: No such file or directory')
        if directory := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            output = Path(directory)
            output.mkdir(parents=True, exist_ok=True)
            (output/'filtered-bus.json').write_text(json.dumps({'bus_checks': records}, indent=2))

    def test_kernel_privilege_controls_and_actual_instance_metadata(self):
        report = self.probe()
        status = dict(line.split(':', 1) for line in report['status'].splitlines() if ':' in line)
        self.assertEqual(int(status['NoNewPrivs']), 1)
        self.assertEqual(int(status['Seccomp']), 2)
        for name in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'):
            self.assertEqual(int(status[name], 16), 0, name)
        metadata = configparser.ConfigParser(interpolation=None)
        metadata.read_file(io.StringIO(report['flatpak_info']))
        self.assertEqual(metadata['Application']['name'], self.identity)
        self.assertTrue(metadata['Instance']['instance-id'])

    def test_host_can_authenticate_and_inspect_the_blocked_native_guard(self):
        self.guarded_probe(release=False)

    def test_guard_releases_a_real_flatpak_only_after_its_actual_budget_is_verified(self):
        self.guarded_probe(release=True)

    def test_shared_host_network_is_refused_before_app_execution(self):
        self.guarded_probe(False, extra=('--share=network',),
                           refusal='shares the host net namespace', case='network')

    def test_extra_home_access_is_refused_before_app_execution(self):
        self.guarded_probe(False, extra=('--filesystem=home:ro',),
                           refusal='unexpected filesystem or socket', case='home')

    def test_direct_host_session_bus_is_refused_before_app_execution(self):
        self.guarded_probe(False, extra=('--socket=session-bus',),
                           refusal='approved deployment|unexpected filesystem or socket', case='bus')

    def test_unapproved_app_commit_is_refused_before_app_execution(self):
        self.guarded_probe(False, wrong_commit=True,
                           refusal='approved deployment', case='commit')

    def guarded_probe(self, release, extra=(), refusal=None, case='', wrong_commit=False):
        token = secrets.token_hex(32)
        process = None
        scope = None
        profile = None
        with open_system_guard() as guard, open_launch_listener() as (listener, endpoint):
            expected = replace(self.expected, app_commit='0'*64) if wrong_commit else self.expected
            profile = OfflineInstance(expected, endpoint)
            try:
                process = subprocess.Popen(['/usr/bin/flatpak', 'run', '--user', '--sandbox',
                    '--filesystem=xdg-run/'+endpoint.name+':ro',
                    '--filesystem='+str(guard.path.parent)+':ro', *extra, '--command='+str(guard.path),
                    self.identity, str(endpoint), token, '/app/bin/probe', str(self.host_secret),
                    '1', secrets.token_hex(16), 'read', str(endpoint)], env=self.environment,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    with receive_peer(connection, token) as peer:
                        proc = peer.proc
                        guard.assert_peer(peer)
                        info = (proc/'root/.flatpak-info').read_text()
                        metadata = configparser.ConfigParser(interpolation=None)
                        metadata.read_string(info)
                        self.assertEqual(metadata['Application']['name'], self.identity)
                        cgroup = (proc/'cgroup').read_text()
                        self.assertIn('app-flatpak-', cgroup)
                        evidence = {'peer_pid': peer.pid, 'peer_uid': os.getuid(), 'peer_pidfd_alive': True,
                                    'os_guard_pinned': True, 'os_guard_path': str(guard.path),
                                    'os_guard_sha256': guard.sha256,
                                    'oom_policy_source': 'installed OS package; no test-app drop-in',
                                    'cgroup': cgroup, 'flatpak_info': info,
                                    'status': (proc/'status').read_text(),
                                    'namespaces': {name: os.readlink(proc/'ns'/name)
                                        for name in ('user', 'pid', 'mnt', 'net', 'ipc')}}
                        evidence['expected_deployment'] = {key: str(value) for key, value in vars(expected).items()}
                        mounts = {}
                        for path in (Path('/app'), Path('/usr'), Path('/dev'), Path('/tmp/.X11-unix'), guard.path.parent, endpoint,
                                     Path.home(), Path('/tmp'), endpoint.parent):
                            try:
                                target = proc/'root'/path.relative_to('/')
                                details = target.stat()
                                mounts[str(path)] = {'device': details.st_dev, 'inode': details.st_ino,
                                    'read_only': bool(os.statvfs(target).f_flag & os.ST_RDONLY)}
                                if path == Path('/tmp/.X11-unix') and target.is_dir():
                                    with os.scandir(target) as entries:
                                        from itertools import islice
                                        mounts[str(path)]['entries'] = [entry.name for entry in islice(entries, 16)]
                            except OSError as error:
                                mounts[str(path)] = {'error': str(error)}
                        evidence['mounts_before_approval'] = mounts
                        relative = next(line[3:] for line in cgroup.splitlines() if line.startswith('0::'))
                        group = Path('/sys/fs/cgroup')/relative.lstrip('/')
                        evidence['kernel_limits_before_broker'] = {
                            name: (group/name).read_text().strip() if (group/name).is_file() else None for name in
                            ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max', 'memory.oom.group')}
                        evidence['released'] = release
                        def save_evidence():
                            if directory := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
                                output = Path(directory)
                                output.mkdir(parents=True, exist_ok=True)
                                suffix = ('-'+case) if case else ''
                                (output/('guard-peer-'+str(release).lower()+suffix+'.json')).write_text(json.dumps(evidence, indent=2))
                        evidence['phase'] = 'blocked before profile verification'
                        save_evidence()
                        if refusal:
                            with self.assertRaisesRegex(InstanceProfileError, refusal) as caught:
                                profile.verify(peer, guard)
                            evidence['profile_refused'] = str(caught.exception)
                            evidence['phase'] = 'profile refused; no approval'
                            save_evidence()
                            connection.send(b'D')
                            output, error = process.communicate(timeout=5)
                            self.assertEqual(process.returncode, 125, error)
                            self.assertEqual(output, b'')
                            return
                        evidence['verified_profile'] = profile.verify(peer, guard)
                        scope = apply_budget(peer, self.identity, metadata['Instance']['instance-id'],
                                             ScopeBudget(memory=128*1024*1024, tasks=32, cpu_percent=100))
                        scope.verify(peer)
                        evidence['kernel_limits_after_broker'] = {
                            name: (scope.group/name).read_text().strip() for name in
                            ('memory.max', 'memory.swap.max', 'pids.max', 'cpu.max', 'memory.oom.group')}
                        evidence['phase'] = 'profile and kernel budgets verified'
                        save_evidence()
                        self.assertFalse(select.select([process.stdout], [], [], .1)[0])
                        peer.assert_alive()
                        # Remove the acceptor before exec; the app cannot open
                        # a new connection through the remaining socket mount.
                        listener.close()
                        profile.verify(peer, guard)
                        scope.verify(peer)
                        connection.send(b'G' if release else b'D')
                output, error = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 0 if release else 125, error)
                if release:
                    report = json.loads(output)
                    self.assertFalse(report['host_file_visible'])
                    self.assertFalse(report['broker_socket_reachable'])
                    self.assertEqual(report['inherited_seqpacket_fds'], 0)
                else:
                    self.assertEqual(output, b'')
                scope.finish()
                self.assertFalse(populated(scope.group))
            except Exception as error:
                if process is not None:
                    # Closing the accepted socket makes the guard refuse exec;
                    # its native deadline also bounds an incomplete handshake.
                    try:
                        output, detail = process.communicate(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        output, detail = process.communicate(timeout=3)
                    raise RuntimeError('Blocked-guard inspection failed: '+str(error)
                        +'\nFlatpak output: '+repr(output)+'\nFlatpak errors: '+repr(detail)) from error
                raise
            finally:
                if profile is not None:
                    profile.close()
                if scope is not None:
                    scope.finish()
                if process is not None and process.poll() is None:
                    process.kill()
                    process.communicate(timeout=15)
