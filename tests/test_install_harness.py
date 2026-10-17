import base64
import ast
import importlib.util
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_harness', ROOT/'scripts/test-install.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
resume_spec = importlib.util.spec_from_file_location('continue_harness', ROOT/'scripts/continue-install.py')
resume = importlib.util.module_from_spec(resume_spec)
resume_spec.loader.exec_module(resume)


class InstallHarnessTests(unittest.TestCase):
    def test_resume_refuses_a_wrong_size_disk_without_modifying_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            disk = output/'installed.qcow2'
            data = b'QFI\xfb'+bytes(20)+struct.pack('>Q', 8*1024**3)
            disk.write_bytes(data)
            with self.assertRaisesRegex(ValueError, '32 GiB'):
                resume.validate_disk(output)
            self.assertEqual(disk.read_bytes(), data)

    def test_resume_refuses_metadata_for_a_different_disk(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output/'installed.qcow2').write_bytes(b'QFI\xfb'+bytes(20)+struct.pack('>Q', 32*1024**3))
            (output/'vars.fd').write_bytes(b'test variables')
            (output/'install-command.json').write_text('["qemu-system-x86_64", "unrelated disk"]')
            with self.assertRaisesRegex(ValueError, 'does not identify'):
                resume.validate_disk(output)

    def test_partial_nested_result_is_not_complete_until_line_ends(self):
        partial = b'\r\nINVARIANT_INSTALLED_RESULT {"checks":{"native_high":true}'
        self.assertIsNone(harness.installed_record(partial))
        body = partial+b',"root":"/dev/vda2 ext4","passed":true}'
        self.assertIsNone(harness.installed_record(body))
        self.assertEqual(harness.installed_record(body+b'\r\n')['root'], '/dev/vda2 ext4')

    def test_malformed_report_does_not_pass(self):
        self.assertIsNone(harness.installed_record(b'\nINVARIANT_INSTALLED_RESULT {invalid}\n'))
        self.assertFalse(harness.installed_record(b'\nINVARIANT_INSTALLED_RESULT {"checks":{"apt_update":false},"passed":false}\n')['passed'])

    def test_security_report_requires_its_own_complete_line(self):
        raw = b'\nINVARIANT_SECURITY_RESULT {"checks":{"runtime_tests":true},"passed":true}'
        self.assertIsNone(harness.installed_record(raw, harness.SECURITY_LINE))
        self.assertIsNone(harness.installed_record(raw+b'\n'))
        self.assertTrue(harness.installed_record(raw+b'\n', harness.SECURITY_LINE)['passed'])

    def test_security_bootstrap_fits_the_tty_and_compiles(self):
        compile(harness.SECURITY_BOOTSTRAP, 'guest-security', 'exec')
        self.assertLess(len(harness.guest_check_command(harness.SECURITY_BOOTSTRAP).encode()), 4000)

    def test_desktop_report_and_bootstrap_use_their_own_complete_record(self):
        raw = b'\nINVARIANT_DESKTOP_RESULT {"checks":{"login_wayland":true},"passed":true}'
        self.assertIsNone(harness.installed_record(raw, harness.DESKTOP_LINE))
        self.assertIsNone(harness.installed_record(raw+b'\n', harness.SECURITY_LINE))
        self.assertTrue(harness.installed_record(raw+b'\n', harness.DESKTOP_LINE)['passed'])
        compile(harness.DESKTOP_BOOTSTRAP, 'guest-desktop-bootstrap', 'exec')
        self.assertLess(len(harness.guest_check_command(harness.DESKTOP_BOOTSTRAP).encode()), 4000)

    def test_embedded_native_gui_and_restore_scripts_compile(self):
        source = ast.parse((ROOT/'scripts/guest-desktop-check.py').read_text())
        found = {}
        for node in source.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ('SDDM_SETUP', 'SDDM_RESTORE', 'GUI_PROBE'):
                        found[target.id] = ast.literal_eval(node.value)
        self.assertEqual(set(found), {'SDDM_SETUP', 'SDDM_RESTORE', 'GUI_PROBE'})
        for name, script in found.items():
            compile(script, name, 'exec')

    def test_native_wayland_uses_a_drm_capable_virtual_gpu(self):
        command = harness.qemu_base(Path('/tmp/new-test'), 'wayland')
        self.assertEqual(command[command.index('-vga')+1], 'virtio')
        self.assertNotIn('-cdrom', command)
        self.assertNotIn('-kernel', command)
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            harness.qemu_base(Path('/tmp/new-test'), 'unreviewed')

    def test_desktop_test_requires_prepared_read_only_payload_before_disk_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            iso = root/'candidate.iso'
            iso.write_bytes(b'test')
            output = root/'new-test'
            with patch.object(sys, 'argv', ['test-install.py', str(iso), '--output', str(output), '--desktop-session', 'wayland']):
                with patch.object(harness.subprocess, 'run') as command:
                    with self.assertRaises(SystemExit):
                        harness.main()
                    command.assert_not_called()
            self.assertFalse(output.exists())

    def test_arm_kvm_is_not_used_for_an_x86_guest(self):
        with patch.object(harness.platform, 'machine', return_value='aarch64'), patch.object(harness.os, 'access', return_value=True):
            command = harness.qemu_base(Path('/tmp/new-test'))
        self.assertEqual(command[command.index('-accel')+1], 'tcg')
        self.assertNotIn('-cdrom', command)
        self.assertNotIn('-kernel', command)

    def test_disk_boot_rechecks_revoked_kvm_access_and_preserves_disk_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            with patch.object(harness.platform, 'machine', return_value='x86_64'), patch.object(harness.os, 'access', side_effect=[True, False]):
                common = harness.qemu_base(output)
                process = MagicMock()
                process.poll.return_value = 1
                process.returncode = 1
                result = {}
                with patch.object(harness.subprocess, 'Popen', return_value=process) as start:
                    with self.assertRaisesRegex(RuntimeError, 'QEMU exited'):
                        harness.verify_disk(common, output, result)
            command = start.call_args.args[0]
            self.assertEqual(command[command.index('-accel')+1], 'tcg')
            self.assertEqual(command[command.index('-cpu')+1], 'Nehalem')
            self.assertEqual(common[common.index('-accel')+1], 'kvm')
            self.assertEqual(result['disk_acceleration'], 'tcg')
            self.assertIn(f'if=none,id=target,format=qcow2,file={output/"installed.qcow2"}', command)
            self.assertNotIn('-cdrom', command)

    def test_existing_output_is_refused_before_any_virtual_disk_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            iso = root/'candidate.iso'
            iso.write_bytes(b'test')
            output = root/'existing'
            output.mkdir()
            sentinel = output/'installed.qcow2'
            sentinel.write_bytes(b'keep this existing disk')
            with patch.object(sys, 'argv', ['test-install.py', str(iso), '--output', str(output)]):
                with patch.object(harness.subprocess, 'run') as command:
                    with self.assertRaises(FileExistsError):
                        harness.main()
                    command.assert_not_called()
            self.assertEqual(sentinel.read_bytes(), b'keep this existing disk')

    def test_serial_receive_handles_split_markers_and_preserves_transcript(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(b'boot\r\nexample login: ')
            transcript = bytearray()
            self.assertIn(b'login:', harness.receive(reader, rb'login: *$', 1, transcript))
            self.assertEqual(transcript, b'boot\r\nexample login: ')

    def test_shutdown_drains_serial_backpressure_before_waiting(self):
        reader, writer = socket.socketpair()
        writer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        payload = b'shutdown progress\r\n'*32768
        finished = threading.Event()
        def guest():
            try:
                writer.sendall(payload)
                writer.shutdown(socket.SHUT_WR)
                finished.set()
            finally:
                writer.close()
        process = MagicMock()
        process.poll.side_effect = lambda: 0 if finished.is_set() else None
        process.returncode = 0
        thread = threading.Thread(target=guest, daemon=True)
        thread.start()
        transcript = bytearray()
        with reader:
            harness.wait_for_shutdown(reader, process, transcript, timeout=5)
        thread.join(timeout=1)
        self.assertTrue(finished.is_set())
        self.assertEqual(transcript, payload)

    def test_shutdown_timeout_and_nonzero_exit_are_failures(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            process = MagicMock()
            process.poll.return_value = None
            with self.assertRaisesRegex(TimeoutError, 'shut down cleanly'):
                harness.wait_for_shutdown(reader, process, bytearray(), timeout=0)
            process.poll.return_value = 1
            process.returncode = 1
            with self.assertRaisesRegex(RuntimeError, 'exited: 1'):
                harness.wait_for_shutdown(reader, process, bytearray())

    def test_vm_check_payload_fits_canonical_tty_and_compiles(self):
        compile(harness.CHECK_SCRIPT, 'guest', 'exec')
        command = harness.guest_check_command()
        self.assertLess(len(command.encode()), 4000)
        payload = command.split("'")[1]
        self.assertEqual(zlib.decompress(base64.b64decode(payload)).decode(), harness.CHECK_SCRIPT)
        compile(harness.EMBEDDED_CHECK_SCRIPT,'offline-guest','exec')
        offline=harness.guest_check_command(harness.EMBEDDED_CHECK_SCRIPT)
        self.assertLess(len(offline.encode()),4000)
        self.assertEqual(zlib.decompress(base64.b64decode(offline.split("'")[1])).decode(),harness.EMBEDDED_CHECK_SCRIPT)

    def test_package_delta_keeps_multiline_fields_and_does_not_adopt_changed_status(self):
        original=b'Package: demo\nArchitecture: all\nVersion: 1\nConffiles:\n /etc/demo 1111\nDescription: Example\n more text\n\n'
        changed=original.replace(b' /etc/demo 1111',b' /etc/demo 2222')
        report=harness.package_status_delta(original,changed)
        self.assertEqual(report['changed_package_count'],1)
        self.assertEqual(report['changed_packages'][0]['changed_fields'],['Conffiles'])
        self.assertFalse(report['partial'])
        reordered=original.replace(b'Architecture: all\nVersion: 1',b'Version: 1\nArchitecture: all')
        self.assertTrue(harness.package_status_delta(original,reordered)['bytes_changed_without_field_change'])
        data=b'\n'.join(b'Package: demo'+str(index).encode()+b'\nVersion: 1\n' for index in range(70))
        report=harness.package_status_delta(data,b'')
        self.assertTrue(report['partial'])
        self.assertEqual(report['changed_package_count'],70)
        self.assertEqual(len(report['changed_packages']),64)
        for invalid in (b' broken continuation',b'Package: demo\nPackage: duplicate\n',original+original):
            with self.assertRaises(ValueError):
                harness.package_status_delta(invalid,b'')
        self.assertIn(b'1111',original)
        self.assertIn(b'2222',changed)

    def test_empty_or_cdrom_only_apt_sources_cannot_pass(self):
        self.assertFalse(harness.valid_apt_repositories([], 'Packages\n'))
        self.assertFalse(harness.valid_apt_repositories([('cdrom:live', 'trixie')], 'Packages\n'))

    def test_main_repository_alone_does_not_cover_security_and_updates(self):
        self.assertFalse(harness.valid_apt_repositories([('https://deb.debian.org/debian/', 'trixie')], 'Packages\n'))

    def test_network_suites_require_binary_package_indexes(self):
        sources = [('https://deb.debian.org/', suite) for suite in ('trixie','trixie-updates','trixie-security')]
        self.assertFalse(harness.valid_apt_repositories(sources, 'Sources\n'))
        self.assertTrue(harness.valid_apt_repositories(sources, 'Packages\nTranslations\n'))
