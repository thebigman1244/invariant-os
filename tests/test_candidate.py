import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


packaging = module('package-candidate')
assembly = module('assemble-iso')


class CandidateTests(unittest.TestCase):
    def test_debian_asset_names_match_delivery_checksums(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary)/'out', Path(temporary)/'candidate'
            source.mkdir()
            (source/'test.iso').write_bytes(b'ISO test')
            original = source/'invariant-desktop_0.5.0~alpha1_all.deb'
            original.write_bytes(b'package test')
            with contextlib.redirect_stdout(io.StringIO()):
                packaging.bundle(source, output, 300)
            delivered = output/'invariant-desktop_0.5.0.alpha1_all.deb'
            self.assertEqual(delivered.read_bytes(), original.read_bytes())
            sums = (output/'SHA256SUMS').read_text()
            self.assertIn('invariant-desktop_0.5.0.alpha1_all.deb', sums)
            self.assertNotIn('~', sums)

    def setup_bundle(self, directory):
        source, output = Path(directory)/'out', Path(directory)/'candidate'
        source.mkdir()
        content = bytes(range(256))*8
        (source/'test.iso').write_bytes(content)
        with contextlib.redirect_stdout(io.StringIO()):
            metadata = packaging.bundle(source, output, 300)
        return output, metadata, content

    def test_roundtrip_and_repeated_assembly(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, metadata, content = self.setup_bundle(temporary)
            self.assertTrue(all(part['size'] <= 300 for part in metadata['parts']))
            with contextlib.redirect_stdout(io.StringIO()):
                destination = assembly.assemble(output/'iso-parts.json')
                self.assertEqual(assembly.assemble(output/'iso-parts.json'), destination)
            self.assertEqual(destination.read_bytes(), content)

    def test_corruption_never_publishes_partial_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, metadata, _ = self.setup_bundle(temporary)
            (output/metadata['parts'][0]['name']).write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                assembly.assemble(output/'iso-parts.json')
            self.assertFalse((output/'test.iso').exists())
            self.assertFalse(list(output.glob('.invariant-assemble-*')))

    def test_missing_part_and_conflicting_output_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, metadata, _ = self.setup_bundle(temporary)
            (output/'test.iso').write_bytes(b'keep me')
            with self.assertRaises(FileExistsError):
                assembly.assemble(output/'iso-parts.json')
            self.assertEqual((output/'test.iso').read_bytes(), b'keep me')
            (output/'test.iso').unlink()
            (output/metadata['parts'][0]['name']).unlink()
            with self.assertRaises(FileNotFoundError):
                assembly.assemble(output/'iso-parts.json')
            self.assertFalse((output/'test.iso').exists())

    def test_manifest_cannot_escape_download_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            output, metadata, _ = self.setup_bundle(temporary)
            metadata['name'] = '../outside.iso'
            (output/'iso-parts.json').write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError, 'basenames'):
                assembly.assemble(output/'iso-parts.json')

    def test_empty_images_and_multiple_inputs_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary)/'out', Path(temporary)/'candidate'
            source.mkdir()
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                packaging.bundle(source, output)
            (source/'empty.iso').touch()
            with self.assertRaisesRegex(ValueError, 'empty'):
                packaging.bundle(source, output)
