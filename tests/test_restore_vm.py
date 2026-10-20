import gzip
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('restore_vm', ROOT/'scripts/restore-vm.py')
restore_vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore_vm)


class RestoreVmTests(unittest.TestCase):
    def test_stream_crosses_split_boundary_and_restores_new_disk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = b'QEMU VDI'.ljust(64, b'\0')+b'\x7f\x10\xda\xbe'+b'content'*100
            archive = gzip.compress(data)
            names = ['Invariant-OS-installed-123.vdi.gz.part-00', 'Invariant-OS-installed-123.vdi.gz.part-01']
            chunks = [archive[:17], archive[17:]]
            lines = []
            for name, chunk in zip(names, chunks):
                (root/name).write_bytes(chunk)
                lines.append(hashlib.sha256(chunk).hexdigest()+'  '+name)
            manifest = root/'SHA256SUMS'
            manifest.write_text('\n'.join(lines)+'\n')
            output = root/'installed.vdi'
            result = restore_vm.restore(manifest, output)
            self.assertEqual(output.read_bytes(), data)
            self.assertEqual(result['sha256'], hashlib.sha256(data).hexdigest())
            with self.assertRaises(FileExistsError):
                restore_vm.restore(manifest, output)
            self.assertEqual(output.read_bytes(), data)

    def test_checksum_mismatch_never_publishes_a_disk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            name = 'Invariant-OS-installed-123.vdi.gz.part-00'
            (root/name).write_bytes(b'corrupted')
            manifest = root/'SHA256SUMS'
            manifest.write_text('0'*64+'  '+name+'\n')
            output = root/'installed.vdi'
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                restore_vm.restore(manifest, output)
            self.assertFalse(output.exists())

    def test_manifest_path_traversal_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root/'SHA256SUMS'
            manifest.write_text('0'*64+'  ../elsewhere\n')
            with self.assertRaisesRegex(ValueError, 'Invalid VM checksum'):
                restore_vm.restore(manifest, root/'installed.vdi')
