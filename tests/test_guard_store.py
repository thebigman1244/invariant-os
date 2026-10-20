"""Exercise real root-owned disposable trust files, including replacement races."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from guard_identity import GuardIdentityError, _open_guard


@unittest.skipUnless(platform.system() == 'Linux' and os.geteuid() == 0 and
                     os.environ.get('INVARIANT_GUARD_ROOT_TESTS') == '1',
                     'explicit root-owned disposable fixture test required')
class GuardStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('store_guard_builder', ROOT/'scripts/build-launch-guard.py')
        cls.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.builder)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='invariant-guard-store-', dir='/run')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.guard_path, self.manifest_path = self.root/'guard', self.root/'manifest.json'
        layout = self.builder.build(self.guard_path)
        self.metadata = {'format': 1, 'path': str(self.guard_path),
                         'sha256': hashlib.sha256(self.guard_path.read_bytes()).hexdigest(), 'elf': layout}
        self.guard_path.chmod(0o755)
        self.write_manifest()

    def write_manifest(self):
        self.manifest_path.write_text(json.dumps(self.metadata))
        self.manifest_path.chmod(0o644)

    def open(self):
        return _open_guard(self.guard_path, self.manifest_path)

    def test_valid_root_owned_files_open_and_recheck(self):
        with self.open() as guard:
            guard.assert_current()
            self.assertEqual(guard.sha256, hashlib.sha256(self.guard_path.read_bytes()).hexdigest())

    def test_writable_binary_manifest_or_parent_is_refused(self):
        for path, normal in ((self.guard_path, 0o755), (self.manifest_path, 0o644), (self.root, 0o700)):
            with self.subTest(path=path):
                path.chmod(normal | 0o020)
                try:
                    with self.assertRaises(GuardIdentityError):
                        self.open()
                finally:
                    path.chmod(normal)

    def test_file_capabilities_are_refused(self):
        os.setxattr(self.guard_path, 'security.capability',
                    struct.pack('<IIIII', 0x02000001, 1 << 10, 0, 0, 0))
        with self.assertRaisesRegex(GuardIdentityError, 'file capabilities'):
            self.open()

    def test_symlink_binary_manifest_and_parent_are_refused(self):
        link = self.root/'alias'
        for path in (self.guard_path, self.manifest_path, self.root):
            with self.subTest(path=path):
                link.symlink_to(path)
                try:
                    with self.assertRaises(GuardIdentityError):
                        _open_guard(link if path == self.guard_path else
                                    link/'guard' if path == self.root else self.guard_path,
                                    link if path == self.manifest_path else
                                    link/'manifest.json' if path == self.root else self.manifest_path)
                finally:
                    link.unlink()

    def test_manifest_hash_layout_and_duplicate_fields_are_refused(self):
        valid = dict(self.metadata)
        for key, value in (('sha256', '0'*64), ('elf', {}), ('format', True)):
            with self.subTest(key=key):
                self.metadata = dict(valid, **{key: value})
                self.write_manifest()
                with self.assertRaises(GuardIdentityError):
                    self.open()
        self.metadata = valid
        self.manifest_path.write_text(json.dumps(valid)[:-1]+',"format":1}')
        with self.assertRaisesRegex(GuardIdentityError, 'duplicate'):
            self.open()

    def test_atomic_guard_replacement_is_refused_even_with_identical_bytes(self):
        with self.open() as guard:
            replacement = self.root/'replacement'
            shutil.copyfile(self.guard_path, replacement)
            replacement.chmod(0o755)
            os.replace(replacement, self.guard_path)
            with self.assertRaisesRegex(GuardIdentityError, 'replaced or changed'):
                guard.assert_current()

    def test_in_place_binary_mutation_is_refused(self):
        with self.open() as guard:
            with self.guard_path.open('r+b') as file:
                file.write(b'!')
            with self.assertRaisesRegex(GuardIdentityError, 'replaced or changed'):
                guard.assert_current()

    def test_atomic_manifest_replacement_is_refused(self):
        with self.open() as guard:
            replacement = self.root/'new-manifest'
            shutil.copyfile(self.manifest_path, replacement)
            replacement.chmod(0o644)
            os.replace(replacement, self.manifest_path)
            with self.assertRaisesRegex(GuardIdentityError, 'replaced or changed'):
                guard.assert_current()

    def test_in_place_manifest_mutation_is_refused(self):
        with self.open() as guard:
            with self.manifest_path.open('r+b') as file:
                file.write(b'!')
            with self.assertRaisesRegex(GuardIdentityError, 'replaced or changed'):
                guard.assert_current()

    def test_context_entry_failure_closes_both_pins(self):
        guard = self.open()
        self.guard_path.chmod(0o775)
        with self.assertRaises(GuardIdentityError):
            with guard:
                self.fail('changed guard entered context')
        self.assertEqual((guard._guard_fd, guard._manifest_fd), (-1, -1))
