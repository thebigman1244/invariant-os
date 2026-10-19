"""Installer authentication refusal cases; actual signatures/mounts are separate."""
import datetime
import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installer_auth', ROOT/'scripts/verified-installer-build.py')
auth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth)
NOW = datetime.datetime(2026, 10, 19, tzinfo=datetime.timezone.utc)


class InstallerInputTests(unittest.TestCase):
    def signed_status(self):
        return '\n'.join('[GNUPG:] VALIDSIG '+key+' 2026-09-12 1789199779 0 4 0 1 8 01 '+key
                         for key in auth.PRIMARY_KEYS)

    def test_both_primary_keys_required_even_when_signing_subkey_differs(self):
        status = self.signed_status().replace('VALIDSIG 04B54C3C', 'VALIDSIG 14B54C3C')
        self.assertEqual(auth.valid_signatures(status, 0), set(auth.PRIMARY_KEYS))
        with self.assertRaises(ValueError):
            auth.valid_signatures(status.splitlines()[0], 0)

    def test_bad_expired_revoked_weak_digest_and_gpg_failure_refused(self):
        for marker in ('BADSIG', 'REVKEYSIG', 'EXPKEYSIG', 'EXPSIG'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                auth.valid_signatures(self.signed_status()+'\n[GNUPG:] '+marker+' key', 0)
        with self.assertRaises(ValueError):
            auth.valid_signatures(self.signed_status().replace(' 1 8 01 ', ' 1 2 01 '), 0)
        with self.assertRaises(ValueError):
            auth.valid_signatures(self.signed_status(), 1)

    def manifest(self):
        return ''.join(hashlib.sha256(name.encode()).hexdigest()+'  ./'+name+'\n'
                       for name in auth.BOOT_FILES).encode()

    def release(self, **changes):
        fields = {'Origin':'Debian', 'Codename':'trixie', 'Suite':'stable', 'Architectures':'amd64 arm64',
            'Components':' '.join(auth.AREAS), 'Date':'Sat, 12 Sep 2026 12:00:00 UTC'}
        fields.update(changes)
        manifest = self.manifest()
        return ('\n'.join(key+': '+value for key, value in fields.items())+'\nSHA256:\n '
                +auth.digest(manifest)+' '+str(len(manifest))+' '+auth.MANIFEST+'\n').encode()

    def test_release_binds_exact_manifest_digest_and_length(self):
        fields, records = auth.release_records(self.release(), NOW)
        self.assertEqual(fields['Codename'], 'trixie')
        self.assertEqual(records[auth.MANIFEST], (auth.digest(self.manifest()), len(self.manifest())))
        self.assertEqual(set(auth.installer_hashes(self.manifest())), set(auth.BOOT_FILES))

    def test_wrong_release_future_expired_and_older_floor_refused(self):
        for changes in ({'Codename':'bookworm'}, {'Suite':'testing'}, {'Architectures':'arm64'},
                        {'Components':'main'}, {'Date':'Sat, 12 Sep 2020 12:00:00 UTC'},
                        {'Date':'Sat, 12 Sep 2027 12:00:00 UTC'},
                        {'Valid-Until':'Sat, 12 Sep 2026 12:00:00 UTC'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                auth.release_records(self.release(**changes), NOW)

    def test_duplicate_release_field_or_hash_record_refused(self):
        release = self.release()
        for bad in (b'Codename: trixie\n'+release, release+release.split(b'SHA256:\n')[1]):
            with self.assertRaises(ValueError):
                auth.release_records(bad, NOW)

    def test_installer_manifest_duplicates_unsafe_paths_and_missing_files_refused(self):
        manifest = self.manifest()
        for bad in (manifest+manifest.splitlines(keepends=True)[0],
                    manifest.replace(b'./cdrom/vmlinuz', b'../cdrom/vmlinuz'),
                    manifest.replace(b'./cdrom/vmlinuz', b'/cdrom/vmlinuz'),
                    b'\n'.join(manifest.splitlines()[1:]), manifest.replace(b'  ./', b'\t./', 1)):
            with self.assertRaises(ValueError):
                auth.installer_hashes(bad)

    def config(self, root):
        values = {'LB_MODE':'debian', 'LB_IMAGE_TYPE':'iso-hybrid', 'LB_ARCHITECTURE':'amd64',
            'LB_DEBIAN_INSTALLER':'live', 'LB_DEBIAN_INSTALLER_DISTRIBUTION':'trixie',
            'LB_DEBIAN_INSTALLER_GUI':'true', 'LB_PARENT_DEBIAN_INSTALLER_DISTRIBUTION':'',
            'LB_PARENT_ARCHIVE_AREAS':' '.join(auth.AREAS),
            'LB_PARENT_MIRROR_CHROOT':'http://deb.debian.org/debian/',
            'LB_PARENT_MIRROR_DEBIAN_INSTALLER':'http://deb.debian.org/debian/'}
        (root/'config').mkdir()
        (root/'config/common').write_text('\n'.join(key+'="'+value+'"' for key,value in values.items()), encoding='utf-8')
        for name in ('bootstrap', 'binary'):
            (root/'config'/name).write_text('# generated\n', encoding='utf-8')
        return values

    def test_literal_config_keeps_vendor_double_slash_cache_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected = self.config(root)
            self.assertEqual(auth.configuration(root), expected)
            mirror = auth.configuration(root)['LB_PARENT_MIRROR_DEBIAN_INSTALLER']
            self.assertIn('_debian__dists_', (mirror+'/dists/trixie').replace('/', '_'))

    def test_shell_config_duplicate_field_unknown_mirror_and_mode_refused(self):
        for replacement in ('LB_MODE="$(touch SHOULD_NOT_EXIST)"', 'LB_MODE="ubuntu"',
                            'LB_PARENT_MIRROR_CHROOT="https://example.invalid/debian/"', 'LB_MODE="debian"\n  LB_MODE="debian"'):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary);self.config(root)
                path = root/'config/common'
                key = replacement.split('=')[0]
                lines = [line for line in path.read_text().splitlines() if not line.startswith(key+'=')]
                path.write_text('\n'.join(lines+[replacement]), encoding='utf-8')
                with self.assertRaises(ValueError):
                    auth.configuration(root)
                self.assertFalse((root/'SHOULD_NOT_EXIST').exists())

    def test_changed_vendor_script_refused_before_downloads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary);self.config(root)
            vendor = root/'changed-vendor'
            vendor.write_bytes(b'changed installer download behavior')
            with patch.object(auth, 'download') as download, self.assertRaisesRegex(ValueError, 'installer script changed'):
                auth.authenticated_inputs(root,root,vendor=vendor)
            download.assert_not_called()

    def test_download_hash_size_and_bounds_refuse_before_cache_use(self):
        data = b'controlled installer input'
        with tempfile.TemporaryDirectory() as temporary:
            for number, (limit, expected) in enumerate(((len(data)-1,None),
                    (100,('0'*64,len(data))), (100,(auth.digest(data),len(data)+1)))):
                with self.subTest(number=number), patch.object(auth.urllib.request, 'build_opener') as builder:
                    builder.return_value.open.return_value = io.BytesIO(data)
                    with self.assertRaises(ValueError):
                        auth.download('https://deb.debian.org/test', Path(temporary)/str(number), limit, expected)
            with patch.object(auth.urllib.request, 'build_opener') as builder:
                builder.return_value.open.return_value = io.BytesIO(data)
                result = auth.download('https://deb.debian.org/test', Path(temporary)/'good', 100,
                                       (auth.digest(data),len(data)))
                self.assertEqual(result['bytes'], len(data))

    def test_plain_http_and_redirect_downgrade_refused(self):
        with tempfile.TemporaryDirectory() as temporary, self.assertRaises(ValueError):
            auth.download('http://deb.debian.org/test', Path(temporary)/'never', 100)
        with self.assertRaises(ValueError):
            auth._HTTPSRedirect().redirect_request(None, None, 302, '', {}, 'http://example.invalid/file')


if __name__ == '__main__':
    unittest.main()
