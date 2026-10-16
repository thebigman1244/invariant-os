import base64
import importlib.util
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_harness', ROOT/'scripts/test-install.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class InstallHarnessTests(unittest.TestCase):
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

    def test_vm_check_payload_fits_canonical_tty_and_compiles(self):
        compile(harness.CHECK_SCRIPT, 'guest', 'exec')
        command = 'python3 -u -c "import base64; exec(base64.b64decode(\''
        command += base64.b64encode(harness.CHECK_SCRIPT.encode()).decode()+"'))\"\n"
        self.assertLess(len(command.encode()), 4000)
