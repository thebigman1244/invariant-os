"""Failure diagnostics must survive a missing output from a managed app.

These reporting fixtures do not accept a real managed session or its saves.
"""
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from project_flow import exercise_persistent_projects


class ProjectFlowReportTests(unittest.TestCase):
    def run_failure(self, returncode):
        def create_project(selected, language):
            selected.mkdir()
            source = selected/'main.iv'
            source.write_bytes(b'original')
            return SimpleNamespace(source=source)

        def run_terminal(**options):
            selected = options['project']
            (selected/'main.iv').write_bytes(b'edited// New edit while saving\n')
            return SimpleNamespace(returncode=returncode, stdout=b'original app progress',
                stderr=b'original app error', evidence={
                    'project': {'durable_saves': 0, 'final_checkpoints': 0, 'durable_mutations': 0},
                    'profile': {'project_workspace_granted': True}, 'scope_empty_after_exit': True})

        with patch.dict(sys.modules, {
            'ivproject': SimpleNamespace(create_project=create_project),
            'managed_launch': SimpleNamespace(run_terminal=run_terminal),
            'programming_check': SimpleNamespace(persistent_source=lambda language: 'edited',
                                                 session_binary=lambda: b'expected tree')}):
            with self.assertRaises(RuntimeError) as failure:
                exercise_persistent_projects()
        message = str(failure.exception)
        self.assertTrue(message.startswith('Persistent high project failed: '), message)
        return json.loads(message.split(': ', 1)[1])

    def test_failed_app_preserves_original_error_without_saved_tree(self):
        report = self.run_failure(23)
        self.assertEqual(report['instance'], 1)
        self.assertEqual(report['returncode'], 23)
        self.assertEqual(report['stdout'], 'original app progress')
        self.assertEqual(report['stderr'], 'original app error')
        self.assertEqual(report['project']['durable_saves'], 0)

    def test_success_exit_with_missing_tree_still_fails_with_output(self):
        report = self.run_failure(0)
        self.assertEqual(report['returncode'], 0)
        self.assertFalse(report['checks']['kept_tree'])
        self.assertFalse(report['checks']['final_checkpoint'])
        self.assertIn('FileNotFoundError:', report['tree_error'])
        self.assertEqual(report['stderr'], 'original app error')


if __name__ == '__main__':
    unittest.main()
