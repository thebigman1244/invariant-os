"""Default routes refuse unavailable protection; explicit maintenance stays usable."""
import io
import os
from pathlib import Path
import platform
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
import managed_launch
from managed_runtime import ManagedRuntimeError


class ProgrammingEntryTests(unittest.TestCase):
    def test_invariant_terminal_alias_uses_the_same_packaged_private_entry(self):
        import cli
        with patch.object(sys, 'argv', ['invariant', 'terminal']), patch('cli.os.execv') as execute:
            self.assertEqual(cli.main(), 0)
        execute.assert_called_once_with('/usr/bin/invariant-terminal', ['invariant-terminal'])

    def invoke(self, arguments, *, result=None, error=None):
        output = io.TextIOWrapper(io.BytesIO())
        errors = io.TextIOWrapper(io.BytesIO())
        with patch.object(sys, 'argv', ['invariant-run', 'terminal', *arguments]), \
                patch.dict(os.environ, {}, clear=True), \
                patch('frontend_guard.harden_frontend'), \
                patch('managed_launch.run_terminal', return_value=result, side_effect=error) as launch, \
                patch.object(sys, 'stdout', output), patch.object(sys, 'stderr', errors), \
                patch('managed_launch.subprocess.Popen') as native:
            status = managed_launch.main()
            output.flush()
            errors.flush()
            data = output.buffer.getvalue()
            diagnostic = errors.buffer.getvalue().decode()
        native.assert_not_called()
        return status, data, diagnostic, launch

    def test_unavailable_private_runtime_refuses_without_starting_a_host_terminal(self):
        status, output, errors, launch = self.invoke(['--smoke-test'],
            error=ManagedRuntimeError('registered runtime unavailable'))
        self.assertEqual(status, 125)
        self.assertEqual(output, b'')
        self.assertIn('registered runtime unavailable', errors)
        launch.assert_called_once()

    def test_interactive_without_desktop_cannot_start_an_ungranted_project(self):
        status, output, errors, launch = self.invoke([])
        self.assertEqual(status, 125)
        self.assertIn('Wayland desktop', errors)
        launch.assert_not_called()

    @unittest.skipUnless(platform.system() == 'Linux', 'ordinary Linux runtime entry')
    def test_editor_requires_a_project_before_opening_the_registered_runtime(self):
        with patch('managed_launch.os.getuid', return_value=1000), \
                patch('managed_launch.open_registered_runtime') as registration:
            with self.assertRaisesRegex(ManagedRuntimeError, 'Choose a project folder'):
                managed_launch.run_terminal(smoke=True, start_editor=True)
        registration.assert_not_called()

    def test_directory_alias_and_explicit_editor_grant_only_use_private_backend(self):
        from types import SimpleNamespace
        folder = Path('/chosen project').absolute()
        result = SimpleNamespace(returncode=0, stdout=b'private\n', stderr=b'', evidence={
            'generation':'test-generation', 'scope_empty_after_exit':True,
            'preparation_scope_empty_after_exit':True,
            'preparation_resources':{'verified':True,'tasks_max':32,'memory_max':512*1024*1024},
            'preparation':{'private_state':True, 'private_state_filesystem':123},
            'profile':{'native_wayland':False, 'instance_id':'test-instance'},
            'startup_editor_opened':True, 'kernel_limits':{}, 'project':{'editable':True}})
        status, output, errors, launch = self.invoke(
            ['--directory', str(folder), '--edit', '--editor', '--smoke-test'], result=result)
        self.assertEqual(status, 0)
        self.assertIn(b'INVARIANT_SESSION_RESULT ', output)
        self.assertEqual(errors, '')
        launch.assert_called_once_with(wayland=None, project=folder, editable=True,
                                       smoke=True, start_editor=True)


@unittest.skipUnless(platform.system() == 'Linux'
    and os.environ.get('INVARIANT_REQUIRE_INSTALLED_ENTRY_TESTS') == '1',
    'disposable packaged environment without a registered private runtime required')
class InstalledEntryRefusalTests(unittest.TestCase):
    def test_default_entry_refuses_unavailable_runtime_and_maintenance_remains_explicit(self):
        maintenance = subprocess.run(['/usr/bin/invariant-system-terminal', '--smoke-test'],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertEqual(maintenance.returncode, 0, maintenance.stderr)
        self.assertIn(b'Invariant Terminal Qt/PTY smoke test passed.', maintenance.stdout)
        private = subprocess.run(['/usr/bin/invariant-terminal', '--smoke-test'],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertEqual(private.returncode, 125, (private.stdout, private.stderr))
        self.assertNotIn(b'Invariant Terminal Qt/PTY smoke test passed.', private.stdout)
        self.assertNotIn(b'INVARIANT_TERMINAL_RESOURCES ', private.stdout)
