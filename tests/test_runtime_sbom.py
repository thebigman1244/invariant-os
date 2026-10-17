"""Inventory identity, malformed inputs and safe offline file export."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1]/'scripts/runtime-sbom.py'
spec = importlib.util.spec_from_file_location('runtime_sbom', SCRIPT)
sbom = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sbom)


class RuntimeInventoryTests(unittest.TestCase):
    def record(self):
        return {'format': 1, 'suite': 'trixie',
            'sources': ['deb https://example.invalid/'+str(i)+' trixie main' for i in range(3)],
            'signed_release_sha256': {str(i): str(i)*64 for i in range(3)},
            'packages_tsv': 'gcc\t4:14.2.0-1+deb13u1\tamd64\nlibqt6:amd64\t6.8.2~rc1-1\tamd64\nfonts\t1.0\tall\n'}

    def test_export_preserves_binary_identity_and_does_not_invent_file_or_license_evidence(self):
        result = sbom.make_sbom(self.record(), '2026-10-17T00:00:00Z')
        self.assertEqual(len(result['packages']), 3)
        self.assertEqual(len(set(result['documentDescribes'])), 3)
        packages = {item['name']: item for item in result['packages']}
        compiler = packages['gcc']
        self.assertEqual(compiler['versionInfo'], '4:14.2.0-1+deb13u1')
        self.assertEqual(compiler['externalRefs'][0]['referenceLocator'],
            'pkg:deb/debian/gcc@4%3A14.2.0-1%2Bdeb13u1?arch=amd64&distro=trixie')
        for item in packages.values():
            self.assertFalse(item['filesAnalyzed'])
            self.assertNotIn('checksums', item)
            self.assertEqual(item['licenseConcluded'], 'NOASSERTION')
        self.assertEqual({item['relatedSpdxElement'] for item in result['relationships']}, set(result['documentDescribes']))

    @unittest.skipUnless(os.environ.get('INVARIANT_SPDX_SCHEMA'), 'pinned official SPDX schema supplied by CI')
    def test_actual_export_matches_the_pinned_official_spdx_schema(self):
        import jsonschema
        data = Path(os.environ['INVARIANT_SPDX_SCHEMA']).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
            '239208b7ac287b3cf5d9a9af23f9d69863971102a5e1587a27a398b43490b89b')
        schema = json.loads(data)
        jsonschema.Draft7Validator.check_schema(schema)
        jsonschema.Draft7Validator(schema).validate(sbom.make_sbom(self.record(), '2026-10-17T00:00:00Z'))

    def test_fixed_inputs_are_repeatable_and_changed_versions_change_document_identity(self):
        first = sbom.make_sbom(self.record(), '2026-10-17T00:00:00Z')
        self.assertEqual(first, sbom.make_sbom(self.record(), '2026-10-17T00:00:00Z'))
        record = self.record()
        record['packages_tsv'] = record['packages_tsv'].replace('1.0', '1.1')
        self.assertNotEqual(first['documentNamespace'], sbom.make_sbom(record, '2026-10-17T00:00:00Z')['documentNamespace'])

    def test_duplicate_packages_architecture_confusion_and_malformed_rows_are_refused(self):
        for text in ('gcc\t1\tamd64\ngcc:amd64\t2\tamd64\n', 'gcc:arm64\t1\tamd64\n',
                     'gcc\t1\tarm64\n', 'gcc\t1\n', 'gcc\t1\tamd64\textra\n',
                     'gcc\t$()\tamd64\n', '../bad\t1\tamd64\n', ''):
            record = self.record()
            record['packages_tsv'] = text
            with self.subTest(text=text), self.assertRaises(sbom.InventoryError):
                sbom.make_sbom(record)

    def test_wrong_provenance_release_hashes_and_creation_dates_are_refused(self):
        for key, value in (('format', True), ('suite', 'bookworm'), ('sources', []),
                           ('signed_release_sha256', {'bad': 'x'}), ('packages_tsv', None)):
            record = copy.deepcopy(self.record())
            record[key] = value
            with self.subTest(key=key), self.assertRaises(sbom.InventoryError):
                sbom.make_sbom(record)
        for timestamp in ('2026-02-30T00:00:00Z', '2026-10-17T00:00:00+01:00'):
            with self.assertRaises(sbom.InventoryError):
                sbom.make_sbom(self.record(), timestamp)

    def test_cli_writes_new_output_offline_and_refuses_to_replace_existing_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root/'provenance.json', root/'runtime.spdx.json'
            source.write_text(json.dumps(self.record()))
            command = [sys.executable, str(SCRIPT), str(source), str(output), '--created', '2026-10-17T00:00:00Z']
            result = subprocess.run(command, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            original = output.read_bytes()
            result = subprocess.run(command, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), original)
            source.write_text('{"format":1,"format":1}')
            with self.assertRaisesRegex(sbom.InventoryError, 'duplicate JSON'):
                sbom.read_provenance(source)

    @unittest.skipUnless(platform.system() == 'Linux', 'Linux nonblocking files required')
    def test_fifo_symlink_and_oversized_provenance_are_refused_without_reading(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, alias, fifo = root/'source', root/'alias', root/'fifo'
            source.write_bytes(b'x'*(sbom.MAX_INPUT+1))
            alias.symlink_to(source)
            os.mkfifo(fifo)
            for path in (source, alias, fifo):
                with self.subTest(path=path), self.assertRaises((OSError, sbom.InventoryError)):
                    sbom.read_provenance(path)
