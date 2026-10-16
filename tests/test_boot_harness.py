import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('test_boot_script', ROOT/'scripts/test-boot.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class ReadinessTests(unittest.TestCase):
    def test_terminal_probe_requires_the_selected_native_backend(self):
        for session in ('wayland', 'x11'):
            probe = harness.terminal_probe(session)
            compile(probe, '<terminal probe>', 'exec')
            self.assertIn('expected_session = ' + repr(session), probe)
            self.assertIn("app.platformName() != os.environ['QT_QPA_PLATFORM']", probe)
        with self.assertRaises(ValueError):
            harness.terminal_probe('auto')

    def test_terminal_marker_after_shell_bracketed_paste_control(self):
        raw = b'command\r\n\x1b[?2004l\rINVARIANT_TERMINAL_NATIVE_PASS\r\n\x1b[?2004hlive@invariant:~$ '
        self.assertTrue(harness.terminal_record(raw))

    def test_terminal_marker_requires_an_output_line(self):
        self.assertIsNone(harness.terminal_record(b'echo INVARIANT_TERMINAL_NATIVE_PASS\r\n'))
        self.assertIsNone(harness.terminal_record(b'INVARIANT_TERMINAL_NATIVE_PA'))

    def test_background_terminal_marker_can_follow_a_shell_prompt(self):
        self.assertTrue(harness.terminal_record(b'[1] 1521\r\nlive@invariant:~$ INVARIANT_TERMINAL_NATIVE_PASS\r\n'))

    def test_terminal_failure_and_last_record(self):
        self.assertFalse(harness.terminal_record(b'INVARIANT_TERMINAL_NATIVE_FAIL\r\n'))
        self.assertFalse(harness.terminal_record(b'INVARIANT_TERMINAL_NATIVE_PASS\nINVARIANT_TERMINAL_NATIVE_FAIL\n'))
    def test_black_and_cursor_only_frames_are_not_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'screen.ppm'
            for data in (b'\0'*30000, b'\xff\xff\xff'+b'\0'*29997):
                path.write_bytes(b'P6\n100 100\n255\n'+data)
                self.assertFalse(harness.framebuffer_ready(path))

    def test_a_small_startup_logo_on_black_is_not_a_usable_desktop(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'splash.ppm'
            path.write_bytes(b'P6\n100 100\n255\n'+b'\xff\xff\xff'*500+b'\0\0\0'*9500)
            self.assertFalse(harness.framebuffer_ready(path))

    def test_visible_frame_is_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'screen.ppm'
            path.write_bytes(b'P6\n100 100\n255\n'+b'\x20\x40\x60'*10000)
            self.assertTrue(harness.framebuffer_ready(path))

    def test_incomplete_frame_is_not_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'screen.ppm'
            self.assertFalse(harness.framebuffer_ready(path))
            path.write_bytes(b'P6\n100 100\n255\n'+b'\xff'*40)
            self.assertFalse(harness.framebuffer_ready(path))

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
