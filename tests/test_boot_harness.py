import importlib.util
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('test_boot_script', ROOT/'scripts/test-boot.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class ReadinessTests(unittest.TestCase):
    def test_stored_report_requires_exact_nonce_checksum_and_output_line(self):
        nonce = 'a'*32
        data = json.dumps({'passed': True}).encode()
        frame = b'INVARIANT_READINESS_CHUNK '+nonce.encode()+b' 0 1 '+hashlib.sha256(data).hexdigest().encode()+b' '+base64.b64encode(data)+b'\r\n'
        self.assertEqual(harness.file_readiness_record(frame, nonce), {'passed': True})
        self.assertIsNone(harness.file_readiness_record(frame, 'b'*32))
        self.assertIsNone(harness.file_readiness_record(frame.replace(hashlib.sha256(data).hexdigest().encode(), b'0'*64), nonce))
        self.assertIsNone(harness.file_readiness_record(b'echo '+frame, nonce))
        self.assertIsNone(harness.file_readiness_record(frame[:-2], nonce))

    def test_missing_or_damaged_chunks_never_form_a_verified_report(self):
        nonce = 'a'*32
        data = json.dumps({'passed': True, 'message': 'x'*150}).encode()
        pieces = [data[i:i+48] for i in range(0, len(data), 48)]
        frames = [b'\nINVARIANT_READINESS_CHUNK '+nonce.encode()+b' '+str(i).encode()+b' '
            +str(len(pieces)).encode()+b' '+hashlib.sha256(data).hexdigest().encode()+b' '
            +base64.b64encode(piece)+b'\n' for i, piece in enumerate(pieces)]
        self.assertTrue(all(len(frame)<256 for frame in frames))
        self.assertEqual(harness.file_readiness_record(b''.join(frames), nonce), json.loads(data))
        self.assertIsNone(harness.file_readiness_record(b''.join(frames[1:]), nonce))
        damaged = frames[0].replace(base64.b64encode(pieces[0]), base64.b64encode(b'z'*len(pieces[0])))
        self.assertIsNone(harness.file_readiness_record(damaged+b''.join(frames[1:]), nonce))

    def test_all_actual_desktop_checks_are_required_from_the_stored_report(self):
        report = {'passed': True, 'native_high': True, 'native_low': True,
            'session_requested': 'wayland', 'errors': [], 'desktop_checks': dict.fromkeys(
                ('plasma_login', 'compositor', 'splash_finished', 'session_environment', 'display_socket', 'login_session'), True)}
        self.assertTrue(harness.ready_report(report, 'wayland'))
        self.assertFalse(harness.ready_report(report, 'x11'))
        report['desktop_checks']['display_socket'] = False
        self.assertFalse(harness.ready_report(report, 'wayland'))
        # Never rename or infer the damaged plain-serial field.
        self.assertFalse(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {"ppassed": true}')[0])

    def test_new_image_requires_an_actual_bundled_runtime_check_and_selected_backend(self):
        report={'passed':True,'native_high':True,'native_low':True,'session_requested':'wayland',
            'errors':[],'desktop_checks':dict.fromkeys(('plasma_login','compositor','splash_finished',
                'session_environment','display_socket','login_session'),True)}
        self.assertFalse(harness.ready_report(report,'wayland',True))
        report['managed_runtime']={'passed':True,'image_verified':True,'scope_empty_after_exit':True,'native_wayland':True}
        self.assertTrue(harness.ready_report(report,'wayland',True))
        for field in ('passed','image_verified','scope_empty_after_exit','native_wayland'):
            report['managed_runtime'][field]=False
            self.assertFalse(harness.ready_report(report,'wayland',True))
            report['managed_runtime'][field]=True

    def test_failsafe_requires_actual_kernel_flags_and_matching_desktop_not_just_x11(self):
        report={'passed':True,'native_high':True,'native_low':True,'session_requested':'x11',
            'errors':[],'desktop_checks':dict.fromkeys(('plasma_login','compositor','splash_finished',
                'session_environment','display_socket','login_session'),True),
            'managed_runtime':{'passed':True,'image_verified':True,'scope_empty_after_exit':True,'native_wayland':False}}
        self.assertFalse(harness.ready_report(report,'x11-failsafe',True))
        flags='memtest noapic noapm nodma nomce nosmp nosplash vga=788 invariant.session=x11'
        report['boot_command_line']='boot=live '+flags
        self.assertTrue(harness.ready_report(report,'x11-failsafe',True))
        self.assertFalse(harness.ready_report(report,'x11',True))
        self.assertFalse(harness.ready_report(report,'wayland',True))
        for flag in flags.split():
            report['boot_command_line']='boot=live '+' '.join(value for value in flags.split() if value!=flag)
            self.assertFalse(harness.ready_report(report,'x11-failsafe',True),flag)
        report['boot_command_line']='boot=live '+flags
        report['managed_runtime']['native_wayland']=True
        self.assertFalse(harness.ready_report(report,'x11-failsafe',True))

    def test_plain_x11_and_wayland_cannot_accept_failsafe_kernel_options(self):
        for backend in ('x11','wayland'):
            report={'passed':True,'native_high':True,'native_low':True,'session_requested':backend,
                'errors':[],'desktop_checks':dict.fromkeys(('plasma_login','compositor','splash_finished',
                    'session_environment','display_socket','login_session'),True)}
            self.assertTrue(harness.ready_report(report,backend))
            for flag in ('noapic','nosmp'):
                report['boot_command_line']='boot=live '+flag
                self.assertFalse(harness.ready_report(report,backend))
            self.assertFalse(harness.ready_report(report,'unknown'))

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

    def test_damaged_bios_serial_json_triggers_checksummed_root_file_readback(self):
        raw='invariant login: INVARIANT_LIVE_CHECK_PASS {"managed_runtimee":{"cpu.max":"200000 100000""},"passed":true}\r\n'
        self.assertIsNone(harness.raw_readiness_record(raw))
        self.assertTrue(harness.readiness_signal(raw))
        self.assertFalse(harness.readiness_signal('INVARIANT_LIVE_CHECK_FAIL {damaged'))
        self.assertIsNone(harness.readiness_signal('INVARIANT_LIVE_CHECK_PA'))
        # A prefix cannot establish that the stored report contains any required checks.
        self.assertFalse(harness.ready_report({'passed':True},'wayland',True))

    def test_partial_and_malformed_records_wait_for_more_output(self):
        self.assertIsNone(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {"passed": tr'))
        self.assertIsNone(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {bad json}'))

    def test_failure_is_never_reported_as_success(self):
        self.assertFalse(harness.readiness_record('INVARIANT_LIVE_CHECK_FAIL {"passed": true}')[0])
        self.assertFalse(harness.readiness_record('INVARIANT_LIVE_CHECK_PASS {"passed": false}')[0])

    def test_last_complete_record_wins(self):
        contents = 'INVARIANT_LIVE_CHECK_FAIL {"passed": false}\nINVARIANT_LIVE_CHECK_PASS {"passed": true}\n'
        self.assertTrue(harness.readiness_record(contents)[0])
