"""Real local-bundle probes; this does not yet confine shipped desktop apps."""
import configparser
import io
import json
import os
from pathlib import Path
import platform
import secrets
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from security_baseline import flatpak_fix_report


class FlatpakRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        supported = (platform.system() == 'Linux' and platform.machine().lower() in ('x86_64', 'amd64')
                     and os.geteuid() != 0 and Path('/usr/bin/flatpak').is_file())
        if not supported:
            if os.environ.get('INVARIANT_REQUIRE_FLATPAK_TESTS') == '1':
                raise RuntimeError('Required Flatpak runtime test backend is unavailable')
            raise unittest.SkipTest('ordinary Linux x86-64 user and Flatpak required')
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
        cls.runtime = 'org.invariant.TestRuntime'
        cls.environment = dict(os.environ, FLATPAK_USER_DIR=str(cls.root/'installation'),
                               LC_ALL='C.UTF-8', FLATPAK_TTY_PROGRESS='0')
        cls.environment.pop('LD_PRELOAD', None)
        cls.environment.pop('LD_LIBRARY_PATH', None)
        runtime = cls.root/'runtime'
        (runtime/'usr/bin').mkdir(parents=True)
        (runtime/'files').mkdir()
        (runtime/'metadata').write_text('[Runtime]\nname='+cls.runtime+'\n')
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
        cls.repo = cls.root/'repo'
        cls.invoke('build-export', '--runtime', str(cls.repo), str(runtime), 'test')
        cls.invoke('build-export', str(cls.repo), str(app), 'test')
        cls.invoke('--user', 'remote-add', '--no-gpg-verify', 'local-test', cls.repo.as_uri())
        cls.invoke('--user', 'install', '-y', '--noninteractive', '--no-related', 'local-test',
                   'runtime/'+cls.runtime+'/x86_64/test', 'app/'+cls.identity+'/x86_64/test')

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
        self.assertEqual(report['bus'], '')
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
