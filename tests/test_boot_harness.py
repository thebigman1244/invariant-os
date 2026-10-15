import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('test_boot_script', ROOT/'scripts/test-boot.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class ReadinessTests(unittest.TestCase):
    def test_serial_prompt_can_share_marker_line(self):
        result = harness.readiness_record('invariant login: INVARIANT_LIVE_CHECK_PASS {"passed": true}\r\n')
        self.assertEqual(result, (True, {'passed': True}))

    def test_partial_and_malformed_records_wait_for_more_output(self):
        self.assertIsNone(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {"passed": tr'))
        self.assertIsNone(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {bad json}'))

    def test_failure_is_never_reported_as_success(self):
        self.assertFalse(harness.readiness_record('INVARIANT_LIVE_CHECK_FAIL {"passed": true}')[0])
        self.assertFalse(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {"passed": false}')[0])

    def test_last_complete_record_wins(self):
        contents = 'INVARIANT_LIVE_CHECK_FAIL {"passed": false}\nINVARIANT_LIVE_CHECK_PASS {"passed": true}\n'
        self.assertTrue(harness.readiness_record(contents)[0])
