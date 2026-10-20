#!/usr/bin/env python3
"""Run only in the disposable installed Debian VM, as its ordinary test user."""
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from guest_fixture import test_vm_context
from vm_refresh import refresh_runtime


def main() -> dict:
    root = Path(__file__).resolve().parent
    report = {'checks': {'ordinary_user': os.getuid() != 0}, 'kernel': platform.release(),
              'architecture': platform.machine(), 'passed': False}
    if not report['checks']['ordinary_user']:
        return report
    try:
        report['vm_fixture'] = test_vm_context()
        report['checks']['disposable_vm'] = True
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report['checks']['disposable_vm'] = False
        report['fixture_error'] = str(error)
        return report
    manifest = json.loads((root/'source-hashes.json').read_text())
    report['source_commit'] = manifest['commit']
    report['source_manifest_sha256'] = hashlib.sha256((root/'source-hashes.json').read_bytes()).hexdigest()
    report['checks']['source_hashes'] = bool(manifest['files']) and all(
        (root/name).resolve().is_relative_to(root) and hashlib.sha256((root/name).read_bytes()).hexdigest() == digest
        for name, digest in manifest['files'].items())
    if not report['checks']['source_hashes']:
        return report
    setup = subprocess.run(['sudo', '-S', '-p', '', 'apt-get', '-o', 'DPkg::Lock::Timeout=120', 'install', '-y', '--no-install-recommends',
                            'bubblewrap', 'libseccomp2', 'systemd', 'dbus-user-session', 'python3-dbus', 'gcc', 'binutils', 'libc6-dev',
                            'apparmor', 'apparmor-utils', 'apparmor-profiles', 'flatpak', 'libflatpak0',
                            'mmdebstrap', 'debian-archive-keyring'],
                           input='invariant-vm\n', text=True, capture_output=True, timeout=600,
                           env=dict(os.environ, DEBIAN_FRONTEND='noninteractive'))
    report['checks']['package_setup'] = setup.returncode == 0
    report['setup_log'] = (setup.stdout + setup.stderr)[-16000:]
    if setup.returncode != 0:
        return report
    package = root/'packages/invariant-desktop.deb'
    install = subprocess.run(['sudo', '-S', '-p', '', 'dpkg', '-i', str(package)],
        input='invariant-vm\n', text=True, capture_output=True, timeout=120)
    report['source_package_sha256'] = hashlib.sha256(package.read_bytes()).hexdigest()
    report['source_package_log'] = (install.stdout+install.stderr)[-8000:]
    report['checks']['source_package_installed'] = install.returncode == 0
    if install.returncode:
        return report
    refresh = refresh_runtime(report)
    report['managed_runtime_refresh_log'] = (refresh.stdout+refresh.stderr)[-18000:]
    report['checks']['managed_runtime_built'] = refresh.returncode == 0
    if refresh.returncode:
        return report
    sys.path.insert(0, str(root/'app'))
    from managed_runtime import open_registered_runtime
    registered = open_registered_runtime()
    provenance = registered.expected.runtime_files/'share/invariant/runtime-provenance.json'
    report['managed_runtime_provenance'] = json.loads(provenance.read_text())
    report['apparmor_kernel'] = Path('/sys/module/apparmor/parameters/enabled').read_text().strip()
    report['checks']['apparmor_kernel_enabled'] = report['apparmor_kernel'] == 'Y'
    status = subprocess.run(['sudo', '-S', '-p', '', 'aa-status', '--json'], input='invariant-vm\n',
                            capture_output=True, text=True, timeout=30)
    report['apparmor_status'] = status.stdout
    report['checks']['apparmor_profiles_loaded'] = status.returncode == 0 and bool(
        json.loads(status.stdout).get('profiles', {}))
    report['bubblewrap_version'] = subprocess.check_output(['/usr/bin/bwrap', '--version'], text=True).strip()
    report['systemd_version'] = subprocess.check_output(['/usr/bin/systemd-run', '--version'], text=True).splitlines()[0]
    report['cgroup_controllers'] = Path('/sys/fs/cgroup/cgroup.controllers').read_text().split()
    os.environ['INVARIANT_REQUIRE_SANDBOX_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_FLATPAK_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_SYSTEM_GUARD_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_MANAGED_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PREPARATION_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PROJECT_STORE_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PROJECT_CHANNEL_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PROJECT_WORKER_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_FRONTEND_GUARD_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PROJECT_EDITOR_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_RECOVERY_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_PROJECT_TREE_TESTS'] = '1'
    os.environ['INVARIANT_REQUIRE_WORKSPACE_CHANGE_TESTS'] = '1'
    fixture = subprocess.run(['sudo','-S','-p','','/usr/bin/python3',
        str(root/'tests/test_aggregate_scope.py'),'--prepare-fixture'],
        input='invariant-vm\n',capture_output=True,text=True,timeout=30)
    fixture_path=Path(fixture.stdout.strip())
    report['checks']['aggregate_test_policy_prepared'] = (fixture.returncode==0
        and fixture_path.parent==Path('/run') and fixture_path.name.startswith('invariant-aggregate-'))
    if not report['checks']['aggregate_test_policy_prepared']:
        report['aggregate_fixture_error']=fixture.stderr[-4000:]
        return report
    os.environ['INVARIANT_AGGREGATE_TEST_ROOT']=str(fixture_path)
    os.environ['INVARIANT_REQUIRE_AGGREGATE_TESTS']='1'
    from aggregate_scope import prepare_programming_group
    report['aggregate_policy']=prepare_programming_group().evidence()
    os.environ['INVARIANT_FLATPAK_EVIDENCE'] = '/tmp/invariant-flatpak-evidence'
    stream = io.StringIO()
    suite = unittest.TestSuite()
    report['test_module_case_counts'] = {}
    for pattern in ('test_sandbox.py', 'test_launch_guard.py', 'test_guard_identity.py',
                    'test_flatpak_runtime.py', 'test_flatpak_scope.py', 'test_aggregate_scope.py', 'test_session_quiesce.py',
                    'test_managed_launch.py', 'test_preparation_view.py', 'test_compiler.py', 'test_compiler_functions.py', 'test_ivproject.py', 'test_project_io.py', 'test_runtime_bytecode.py', 'test_runtime_jobs.py', 'test_project_store.py', 'test_project_channel.py', 'test_project_worker.py', 'test_frontend_guard.py', 'test_project_editor.py', 'test_recovery.py', 'test_project_tree.py', 'test_workspace_changes.py', 'test_draft_store.py'):
        cases = unittest.defaultTestLoader.discover(str(root/'tests'), pattern=pattern)
        count = cases.countTestCases()
        report['test_module_case_counts'][pattern] = count
        if count == 0:
            raise RuntimeError('a mandatory runtime test module is empty: '+pattern)
        suite.addTests(cases)
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    report['tests_run'] = result.testsRun
    report['tests_skipped'] = result.skipped
    report['test_log'] = stream.getvalue()
    report['flatpak_probes'] = [json.loads(path.read_text()) for path in
                              sorted(Path('/tmp/invariant-flatpak-evidence').glob('*.json'))]
    report['checks']['runtime_tests'] = result.wasSuccessful() and result.testsRun > 0 and not result.skipped
    if report['checks']['runtime_tests']:
        from sandbox import run_isolated
        measurements = {}
        for label, run in (
                ('plain', lambda: subprocess.run(['/usr/bin/true'], capture_output=True)),
                ('isolated', lambda: run_isolated(Path('/usr/bin/true'), capture_output=True))):
            samples = []
            for _ in range(26):
                started = time.perf_counter()
                sample = run()
                if sample.returncode != 0:
                    raise RuntimeError(f'{label} startup measurement failed: {sample.stderr!r}')
                samples.append((time.perf_counter() - started) * 1000)
            warm = sorted(samples[1:])
            measurements[label] = {'first_ms': round(samples[0], 3), 'warm_samples': len(warm),
                'median_ms': round(statistics.median(warm), 3), 'p95_ms': round(warm[23], 3)}
        report['console_startup_only'] = measurements
    report['passed'] = all(value is True for value in report['checks'].values())
    return report


if __name__ == '__main__':
    try:
        result = main()
    except Exception as error:
        result = {'checks': {'runner_completed': False}, 'passed': False,
                  'error': f'{type(error).__name__}: {error}'}
    print('\nINVARIANT_SECURITY_RESULT ' + json.dumps(result), flush=True)
    raise SystemExit(0 if result['passed'] else 1)
