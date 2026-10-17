"""Inspect the actual Debian archive containing the independent native guard."""
from io import BytesIO
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(platform.system() == 'Linux' and
                     platform.machine().lower() in ('x86_64', 'amd64') and
                     shutil.which('dpkg-deb') and Path('/usr/bin/cc').is_file(),
                     'Linux x86-64 package builder required')
class GuardPackageTests(unittest.TestCase):
    def test_actual_package_has_native_architecture_root_owned_guard_and_matching_manifest(self):
        spec = importlib.util.spec_from_file_location('native_package_builder', ROOT/'scripts/make-deb.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory(prefix='guard-package-test-') as temporary:
            package = builder.build(Path(temporary)/'output')
            architecture = subprocess.check_output(['dpkg-deb', '-f', str(package), 'Architecture'], text=True)
            self.assertEqual(architecture.strip(), 'amd64')
            archive_bytes = subprocess.check_output(['dpkg-deb', '--fsys-tarfile', str(package)])
            with tarfile.open(fileobj=BytesIO(archive_bytes)) as archive:
                guard = archive.getmember('./opt/invariant/libexec/launch-guard')
                manifest = archive.getmember('./usr/lib/invariant/launch-guard.json')
                self.assertTrue(guard.isfile())
                self.assertEqual((guard.uid, guard.gid, guard.mode), (0, 0, 0o755))
                self.assertEqual((manifest.uid, manifest.gid, manifest.mode), (0, 0, 0o644))
                binary = archive.extractfile(guard).read()
                metadata = json.load(archive.extractfile(manifest))
                self.assertEqual(metadata['path'], '/opt/invariant/libexec/launch-guard')
                self.assertEqual(metadata['sha256'], hashlib.sha256(binary).hexdigest())
                self.assertEqual(metadata['format'], 1)
                for member in archive.getmembers():
                    self.assertFalse(member.mode & 0o6022, member.name)
                for name in ('launch_peer.py', 'guard_identity.py', 'flatpak_scope.py', 'instance_profile.py',
                             'managed_runtime.py', 'managed_launch.py', 'wayland_binding.py', 'terminal_stream.py',
                             'recovery.py', 'recovery_io.py', 'workspace_changes.py', 'project_review.py', 'session_quiesce.py'):
                    member = archive.getmember('./usr/lib/invariant/'+name)
                    self.assertEqual((member.uid, member.gid, member.mode), (0, 0, 0o644))
                recovery_entry = archive.getmember('./usr/bin/invariant-recover')
                self.assertEqual((recovery_entry.uid, recovery_entry.gid, recovery_entry.mode), (0, 0, 0o755))
                self.assertIn(b'recovery', archive.extractfile(recovery_entry).read())
                self.assertIn(b'Exec=invariant-recover', archive.extractfile(
                    './usr/share/applications/invariant-recover.desktop').read())
            output = Path(temporary)/'guard-inspection'
            output.write_bytes(binary)
            spec = importlib.util.spec_from_file_location('packaged_guard_inspector', ROOT/'scripts/build-launch-guard.py')
            inspector = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(inspector)
            self.assertEqual(inspector.inspect_guard(output), metadata['elf'])
