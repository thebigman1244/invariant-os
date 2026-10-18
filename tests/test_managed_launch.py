"""Actual registered Debian runtime/guard tests, never a fake app runtime."""
import json
import os
from pathlib import Path
import platform
import sys
import socket
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from managed_runtime import ManagedRuntimeError, open_registered_runtime


class ManagedLaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if platform.system() != 'Linux' or os.getuid() == 0:
            raise unittest.SkipTest('ordinary Linux user required')
        try:
            cls.registered = open_registered_runtime()
        except ManagedRuntimeError:
            if os.environ.get('INVARIANT_REQUIRE_MANAGED_TESTS') == '1':
                raise
            raise unittest.SkipTest('the OS-managed Debian runtime is not installed')

    def test_registered_runtime_is_root_owned_and_remains_current(self):
        self.registered.assert_current()
        for directory in (self.registered.expected.app_files, self.registered.expected.runtime_files):
            self.assertEqual(directory.stat().st_uid, 0)
            self.assertFalse(directory.stat().st_mode & 0o022)
        provenance = self.registered.expected.runtime_files/'share/invariant/runtime-provenance.json'
        record = json.loads(provenance.read_text())
        self.assertEqual(record['suite'], 'trixie')
        self.assertEqual(len(record['signed_release_sha256']), 3)
        packages = {line.split('\t', 1)[0].split(':', 1)[0] for line in record['packages_tsv'].splitlines()}
        for package in ('python3-pyside6.qtwidgets', 'qt6-wayland', 'kate', 'gcc', 'git'):
            self.assertIn(package, packages)
        self.assertFalse((self.registered.expected.runtime_files/'local').exists())

    def test_actual_default_terminal_and_editor_desktop_entries_open_fresh_private_projects(self):
        from default_entry_flow import exercise_default_entries
        proof = exercise_default_entries()
        self.assertTrue(proof['passed'])
        self.assertEqual(len(proof['sessions']), 2)
        if output := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            (Path(output)/'default-programming-entries.json').write_text(json.dumps(proof, indent=2))

    def test_real_terminal_runs_with_no_host_environment_and_verified_kernel_budget(self):
        from managed_launch import run_terminal
        # Positive controls on the real disposable host: these are active,
        # reachable services before the app's input view removes them.
        for path, kind in (('/run/systemd/journal/socket', socket.SOCK_DGRAM),
                           ('/run/systemd/journal/stdout', socket.SOCK_STREAM)):
            self.assertTrue(Path(path).is_socket(), path)
            with socket.socket(socket.AF_UNIX, kind) as connection:
                connection.settimeout(1)
                connection.connect(path)
        with patch.dict(os.environ, {'PRIVATE_TOKEN': 'dummy-host-secret', 'PYTHONPATH': '/missing',
                                     'LD_AUDIT': '/missing.so', 'FLATPAK_SYSTEM_DIR': '/missing'}):
            result = run_terminal(smoke=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertIn(b'Invariant Terminal Qt/PTY smoke test passed.', result.stdout)
        self.assertIn(b'Qt platform: offscreen', result.stdout)
        self.assertIn(b'Invariant Editor edit/save/run workflow passed for both languages.', result.stdout)
        self.assertIn(b'Managed host integration isolation checks passed.', result.stdout)
        self.assertIn(b'Managed native compiler layout checks passed.', result.stdout)
        self.assertTrue(result.evidence['preparation']['private_state'])
        self.assertTrue(result.evidence['preparation']['private_pseudo_devices'])
        self.assertIn('/run/systemd/journal', result.evidence['preparation']['filtered_directories'])
        self.assertTrue(result.evidence['profile']['filtered_host_integrations_required'])
        self.assertTrue(result.evidence['released'])
        self.assertTrue(result.evidence['aggregate']['verified'])
        self.assertEqual(result.evidence['aggregate']['tasks_max'],256)
        self.assertEqual(result.evidence['aggregate']['cpu_weight'],80)
        self.assertTrue(result.evidence['scope_empty_after_exit'])
        preparation = result.evidence['preparation_resources']
        self.assertTrue(preparation['verified'])
        self.assertEqual(preparation['aggregate_group'], result.evidence['aggregate']['group'])
        self.assertEqual(Path(preparation['scope']).parent.as_posix(), preparation['aggregate_group'])
        self.assertEqual(preparation['memory_max'], 512*1024*1024)
        self.assertEqual(preparation['tasks_max'], 32)
        self.assertTrue(result.evidence['preparation_scope_empty_after_exit'])
        self.assertTrue(result.evidence['profile']['private_directories'])
        self.assertFalse(result.evidence['profile']['native_wayland'])
        self.assertEqual(result.evidence['kernel_limits']['memory.oom.group'], '1')
        self.assertNotIn(b'missing.so', result.stderr)
        if output := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            (Path(output)/'managed-terminal.json').write_text(json.dumps({
                'runtime': str(self.registered.expected.runtime_files), 'stdout': result.stdout.decode(),
                'stderr': result.stderr.decode(errors='replace'), **result.evidence}, indent=2))

    def test_stale_preflight_cannot_start_a_flatpak_process(self):
        from managed_launch import run_terminal
        with patch('managed_launch.open_registered_runtime', side_effect=ManagedRuntimeError('stale runtime')), \
                patch('managed_launch.subprocess.Popen', side_effect=AssertionError('started stale app')):
            with self.assertRaisesRegex(ManagedRuntimeError, 'stale runtime'):
                run_terminal(smoke=True)

    def test_persistent_editor_high_low_and_c_git_reopen_in_fresh_instances(self):
        from project_flow import exercise_persistent_projects
        proof = exercise_persistent_projects()
        self.assertTrue(proof['passed'])
        self.assertEqual(len(proof['sessions']), 6)
        if output := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            (Path(output)/'persistent-projects.json').write_text(json.dumps(proof, indent=2))

    def test_acknowledged_drafts_survive_real_sigkill_and_group_oom_then_reopen_separately(self):
        from draft_flow import exercise_draft_termination
        proof=exercise_draft_termination()
        self.assertTrue(proof['passed'])
        self.assertEqual([row['mode'] for row in proof['terminations']],['kill','oom'])
        self.assertTrue(proof['fresh_instance'])
        if output := os.environ.get('INVARIANT_FLATPAK_EVIDENCE'):
            (Path(output)/'draft-termination.json').write_text(json.dumps(proof,indent=2))
