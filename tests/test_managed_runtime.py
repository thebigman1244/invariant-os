"""Real root-owned registration fixtures; actual APT/GUI use is a VM gate."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
import managed_runtime as managed


def package_status(version='1',name='dummy',architecture='all'):
    return ('Package: '+name+'\nArchitecture: '+architecture+'\nVersion: '+version+
        '\nStatus: install ok installed\nDescription: Registration fixture\n\n')


@unittest.skipUnless(platform.system() == 'Linux' and os.geteuid() == 0
                     and os.environ.get('INVARIANT_RUNTIME_ROOT_TESTS') == '1',
                     'explicit disposable root-owned runtime fixtures required')
class ManagedRuntimeStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='invariant-runtime-test-', dir='/run'))
        self.root.chmod(0o755)
        self.addCleanup(shutil.rmtree, self.root)
        self.store, self.library, self.status = self.root/'store', self.root/'library', self.root/'status'
        self.store.mkdir()
        self.library.mkdir()
        self.status.write_text(package_status('1'))
        self.status.chmod(0o644)
        for name in managed.MODULES:
            (self.library/name).write_bytes(('fixture '+name).encode())
            (self.library/name).chmod(0o644)
        for name, value in (('STORE', self.store), ('REGISTRY', self.store/'current.json'),
                            ('LIBRARY', self.library), ('STATUS', self.status),
                            ('IMAGE_MANIFEST',self.root/'managed-image.json')):
            item = patch.object(managed, name, value)
            item.start()
            self.addCleanup(item.stop)
        self.builder = patch.object(managed, '_make_runtime', side_effect=self.make_generation).start()
        self.addCleanup(patch.stopall)

    def make_generation(self, generation, inputs):
        for relative in ('installation', 'config', 'empty-user',
                         'installation/app/'+managed.APPLICATION+'/x86_64/'+managed.BRANCH+'/'+'a'*64+'/files',
                         'installation/runtime/'+managed.RUNTIME+'/x86_64/'+managed.BRANCH+'/'+'b'*64+'/files'):
            (generation/relative).mkdir(parents=True, exist_ok=True, mode=0o755)
        return 'a'*64, 'b'*64

    def read_record(self):
        return json.loads(managed.REGISTRY.read_text())

    def write_record(self, record):
        managed.REGISTRY.write_text(json.dumps(record))

    def test_root_registration_selects_exact_deployments_without_running_flatpak(self):
        runtime = managed.refresh()
        self.builder.assert_called_once()
        self.assertEqual(runtime.expected.app_commit, 'a'*64)
        self.assertTrue(runtime.expected.runtime_files.is_dir())
        self.assertEqual(managed.REGISTRY.stat().st_uid, 0)
        self.assertEqual(managed.REGISTRY.stat().st_mode & 0o777, 0o644)
        with patch.object(managed.subprocess, 'run', side_effect=AssertionError('preflight executed code')):
            runtime.assert_current()
        self.assertEqual(managed.open_registered_runtime(), runtime)

    def test_installed_style_check_entry_rejects_root_without_a_traceback_or_launch(self):
        code=('import runpy,sys; sys.path.insert(0,'+repr(str(Path(managed.__file__).parent))+'); '
              'sys.argv=["invariant-runtime","check"]; '
              'runpy.run_module("managed_runtime",run_name="__main__")')
        result=subprocess.run([sys.executable,'-I','-c',code],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,1)
        self.assertIn('Invariant managed runtime: use an ordinary',result.stderr)
        self.assertNotIn('Traceback',result.stderr)

    def test_image_record_requires_exact_generation_and_keeps_status_and_root_ownership_checks(self):
        runtime=managed.refresh()
        record={'format':1,'generation':runtime.generation.name,'app_commit':runtime.expected.app_commit,
            'runtime_commit':runtime.expected.runtime_commit,'registry_sha256':runtime.registration_sha256}
        managed.IMAGE_MANIFEST.write_text(json.dumps(record))
        managed.IMAGE_MANIFEST.chmod(0o644)
        self.assertEqual(managed.open_image_runtime(),runtime)
        for field,value in (('format',True),('generation','0'*32),('app_commit','0'*64),
                            ('runtime_commit','0'*64),('registry_sha256','0'*64),('extra','field')):
            managed.IMAGE_MANIFEST.write_text(json.dumps(record | {field:value}))
            with self.assertRaises(managed.ManagedRuntimeError):
                managed.open_image_runtime()
        managed.IMAGE_MANIFEST.write_text(json.dumps(record))
        managed.IMAGE_MANIFEST.chmod(0o666)
        with self.assertRaises(managed.ManagedRuntimeError):
            managed.open_image_runtime()
        managed.IMAGE_MANIFEST.chmod(0o644)
        self.status.write_text(package_status('2'))
        with self.assertRaisesRegex(managed.ManagedRuntimeError,'system packages changed'):
            managed.open_image_runtime()

    def test_actual_squashfs_is_verified_independently_of_later_builder_package_changes(self):
        import hashlib,importlib.util
        self.status.write_text('Package: dummy\nStatus: install ok installed\nPriority: optional\nSection: misc\n'
            'Maintainer: Invariant fixture <fixture@example.invalid>\nArchitecture: all\nVersion: 1\nDescription: Test fixture\n')
        runtime=managed.refresh()
        provenance=runtime.expected.runtime_files/'share/invariant/runtime-provenance.json'
        provenance.parent.mkdir(parents=True)
        provenance.write_text('{"format":1}\n')
        provenance.chmod(0o644)
        record={'format':1,'generation':runtime.generation.name,'app_commit':runtime.expected.app_commit,
            'runtime_commit':runtime.expected.runtime_commit,'registry_sha256':runtime.registration_sha256}
        managed.IMAGE_MANIFEST.write_text(json.dumps(record))
        managed.IMAGE_MANIFEST.chmod(0o644)
        image_root=self.root/'image'
        (image_root/'var/lib/invariant').mkdir(parents=True)
        (image_root/'var/lib/dpkg').mkdir(parents=True)
        (image_root/'usr/lib').mkdir(parents=True)
        (image_root/'usr/share/invariant').mkdir(parents=True)
        shutil.copytree(self.store,image_root/'var/lib/invariant/managed')
        shutil.copytree(self.library,image_root/'usr/lib/invariant')
        shutil.copyfile(self.status,image_root/'var/lib/dpkg/status')
        shutil.copyfile(managed.IMAGE_MANIFEST,image_root/'usr/share/invariant/managed-image.json')
        filesystem=self.root/'test.squashfs'
        subprocess.run(['/usr/bin/mksquashfs',str(image_root),str(filesystem),'-noappend','-no-progress','-processors','1'],
            check=True,capture_output=True,timeout=30)
        helper=Path(__file__).resolve().parents[1]/'scripts/check-image-runtime.py'
        spec=importlib.util.spec_from_file_location('image_runtime_check',helper)
        image=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(image)
        extracted=self.root/'extracted'
        image.extract(filesystem,extracted)
        # The builder can move on to a different package database after squashfs.
        self.status.write_text(package_status('9'))
        report,stamp,captured,packages=image.inspect_tree(extracted)
        self.assertTrue(report['passed'])
        self.assertEqual(json.loads(stamp),record)
        self.assertEqual(json.loads(captured),{'format':1})
        self.assertIn(b'dummy\t1\n',packages)
        self.assertEqual(report['packaged_status_sha256'],hashlib.sha256((image_root/'var/lib/dpkg/status').read_bytes()).hexdigest())
        actual=extracted/'var/lib/dpkg/status'
        actual.write_text(actual.read_text().replace('Version: 1','Version: 2'))
        with self.assertRaisesRegex(ValueError,'system packages changed'):
            image.inspect_tree(extracted)
        self.assertEqual(json.loads((extracted/'var/lib/invariant/managed/current.json').read_text())['host_status_sha256'],report['packaged_status_sha256'])

    def test_system_package_change_invalidates_the_previous_runtime(self):
        runtime = managed.refresh()
        self.status.write_text(package_status('2'))
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'system packages changed'):
            runtime.assert_current()

    def test_refresh_removes_only_new_build_copies_and_preserves_all_deployments(self):
        old = managed.refresh()
        old_marker = old.expected.runtime_files/'active-session-data'
        old_marker.write_text('keep old deployed files')

        def build_with_scratch(generation, inputs):
            commits = self.make_generation(generation, inputs)
            for name in ('sysroot', 'runtime-build', 'app-build', 'repo'):
                (generation/name).mkdir()
                (generation/name/'marker').write_text(name)
            return commits

        self.builder.side_effect = build_with_scratch
        current = managed.refresh()
        self.assertNotEqual(current.generation, old.generation)
        for name in ('sysroot', 'runtime-build', 'app-build'):
            self.assertFalse((current.generation/name).exists())
        self.assertEqual((current.generation/'repo/marker').read_text(), 'repo')
        self.assertTrue(current.expected.runtime_files.is_dir())
        self.assertTrue(current.expected.app_files.is_dir())
        self.assertEqual(old_marker.read_text(), 'keep old deployed files')
        current.assert_current()

    def test_scratch_symlink_refuses_refresh_without_deleting_target_or_old_registration(self):
        old = managed.refresh()
        target = self.root/'outside-build'
        target.mkdir()
        (target/'keep').write_text('keep this')

        def build_with_symlink(generation, inputs):
            commits = self.make_generation(generation, inputs)
            (generation/'sysroot').symlink_to(target, target_is_directory=True)
            return commits

        self.builder.side_effect = build_with_symlink
        with self.assertRaises(managed.ManagedRuntimeError):
            managed.refresh()
        self.assertEqual((target/'keep').read_text(), 'keep this')
        self.assertEqual(managed.open_registered_runtime(), old)

    def test_late_scratch_mount_record_blocks_cleanup_and_preserves_old_registration(self):
        old = managed.refresh()
        table = self.root/'mountinfo'

        def build_with_mount_record(generation, inputs):
            commits = self.make_generation(generation, inputs)
            scratch = generation/'sysroot'
            scratch.mkdir()
            (scratch/'keep').write_text('mounted data must remain')
            table.write_text(('1 0 0:1 / / rw - tmpfs tmpfs rw\n'*600)
                +f'900 1 0:2 / {scratch}/proc rw - proc proc rw\n')
            return commits

        self.builder.side_effect = build_with_mount_record
        with patch.object(managed, 'MOUNTINFO', table), self.assertRaisesRegex(managed.ManagedRuntimeError, 'mount is still present'):
            managed.refresh()
        self.assertEqual(managed.open_registered_runtime(), old)
        untouched = [path for path in (managed.STORE/'generations').glob('*/sysroot/keep')]
        self.assertEqual(len(untouched), 1)
        self.assertEqual(untouched[0].read_text(), 'mounted data must remain')

    def test_original_package_records_remain_pinned_after_unrelated_additions(self):
        original=package_status()+package_status('1.16.6','flatpak','amd64')
        self.status.write_text(original)
        runtime=managed.refresh()
        record=self.read_record()
        self.assertEqual(record['format'],2)
        self.assertEqual(set(record['host_package_digests']),{'dummy:all','flatpak:amd64'})
        unrelated=package_status('2','grub-common','amd64')
        self.status.write_text(original+unrelated)
        self.assertEqual(managed.open_registered_runtime(),runtime)
        for changed in (original.replace('Version: 1.16.6','Version: 1.18.1'),
                        package_status(),original.replace('Description: Registration fixture','Description: Changed')):
            self.status.write_text(changed+unrelated)
            with self.assertRaisesRegex(managed.ManagedRuntimeError,'system packages changed'):
                managed.open_registered_runtime()

    def test_installer_additions_and_live_only_removal_preserve_the_original_image_binding(self):
        self.status.write_text(package_status()+''.join(package_status('1',name) for name in managed.LIVE_ONLY_PACKAGES))
        runtime=managed.refresh()
        registry=managed.REGISTRY.read_bytes()
        stamp={'format':1,'generation':runtime.generation.name,'app_commit':runtime.expected.app_commit,
            'runtime_commit':runtime.expected.runtime_commit,'registry_sha256':runtime.registration_sha256}
        managed.IMAGE_MANIFEST.write_text(json.dumps(stamp))
        managed.IMAGE_MANIFEST.chmod(0o644)
        self.status.write_text(package_status()+package_status('2','grub-common','amd64')
            +package_status('1','qemu-guest-agent','amd64'))
        with patch.object(managed.subprocess,'run',side_effect=AssertionError('launch preflight executed code')):
            self.assertEqual(managed.open_image_runtime(),runtime)
        self.assertEqual(managed.REGISTRY.read_bytes(),registry)
        self.assertEqual(self.read_record()['host_package_digests'],managed._package_digests(package_status().encode()))
        self.assertEqual(json.loads(managed.IMAGE_MANIFEST.read_text()),stamp)
        self.builder.assert_called_once()

    def test_legacy_format_one_keeps_exact_full_status_validation(self):
        managed.refresh()
        record=self.read_record()
        record['format']=1
        record.pop('host_package_policy')
        record.pop('host_package_digests')
        self.write_record(record)
        managed.open_registered_runtime()
        self.status.write_text(package_status()+package_status('1','new-package'))
        with self.assertRaisesRegex(managed.ManagedRuntimeError,'system packages changed'):
            managed.open_registered_runtime()

    def test_unknown_host_policy_empty_or_invalid_package_maps_are_refused(self):
        managed.refresh()
        original=self.read_record()
        for field,value in (('host_package_policy','different-policy'),('host_package_digests',{}),
                ('host_package_digests',{'../escape:all':'0'*64}),
                ('host_package_digests',{'dummy:all':True}),
                ('host_package_digests',{'live-config:all':'0'*64})):
            self.write_record(original|{field:value})
            with self.assertRaisesRegex(managed.ManagedRuntimeError,'registration is invalid'):
                managed.open_registered_runtime()

    def test_even_unrelated_additions_during_refresh_cannot_publish_a_mixed_generation(self):
        managed.refresh()
        raw=managed.REGISTRY.read_bytes()
        def change(generation,inputs):
            self.status.write_text(package_status()+package_status('1','new-package'))
            return self.make_generation(generation,inputs)
        self.builder.side_effect=change
        with self.assertRaisesRegex(managed.ManagedRuntimeError,'changed during refresh'):
            managed.refresh()
        self.assertEqual(managed.REGISTRY.read_bytes(),raw)

    def test_large_complete_host_registration_is_bounded_and_readable(self):
        text=''.join(package_status('1','fixture-'+str(index)) for index in range(500))
        self.status.write_text(text)
        runtime=managed.refresh()
        self.assertGreater(managed.REGISTRY.stat().st_size,16384)
        self.assertEqual(len(self.read_record()['host_package_digests']),500)
        runtime.assert_current()

    def test_in_place_programming_tool_change_invalidates_registration(self):
        runtime = managed.refresh()
        (self.library/'terminal.py').write_bytes(b'new tool')
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'programming tools changed'):
            runtime.assert_current()

    def test_atomic_replacement_is_seen_by_existing_preflight(self):
        old = managed.refresh()
        new = managed.refresh()
        self.assertNotEqual(old.generation, new.generation)
        self.assertTrue(old.expected.runtime_files.is_dir())
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'changed; start a new'):
            old.assert_current()

    def test_builder_failure_preserves_the_previous_registration(self):
        runtime = managed.refresh()
        raw = managed.REGISTRY.read_bytes()
        self.builder.side_effect = managed.ManagedRuntimeError('fixture build failed')
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'fixture build failed'):
            managed.refresh()
        self.assertEqual(managed.REGISTRY.read_bytes(), raw)
        runtime.assert_current()

    def test_invalid_builder_commits_cannot_replace_a_valid_registration(self):
        runtime = managed.refresh()
        raw = managed.REGISTRY.read_bytes()
        self.builder.side_effect = lambda generation, inputs: ('invalid', 'b'*64)
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'valid deployment commits'):
            managed.refresh()
        self.assertEqual(managed.REGISTRY.read_bytes(), raw)
        runtime.assert_current()

    def test_package_change_during_refresh_is_never_registered(self):
        runtime = managed.refresh()
        raw = managed.REGISTRY.read_bytes()
        def change(generation, inputs):
            self.status.write_text(package_status('2'))
            return self.make_generation(generation, inputs)
        self.builder.side_effect = change
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'changed during refresh'):
            managed.refresh()
        self.assertEqual(managed.REGISTRY.read_bytes(), raw)
        self.assertTrue(runtime.expected.app_files.is_dir())

    def test_writable_or_non_root_registration_and_deployment_are_refused(self):
        runtime = managed.refresh()
        for target in (managed.REGISTRY, runtime.expected.runtime_files, runtime.expected.app_files.parent):
            mode = target.stat().st_mode & 0o777
            for permission in ('write', 'owner'):
                with self.subTest(target=target, permission=permission):
                    if permission == 'write':
                        target.chmod(mode | 0o020)
                    else:
                        os.chown(target, 1000, 1000)
                    try:
                        with self.assertRaises(managed.ManagedRuntimeError):
                            managed.open_registered_runtime()
                    finally:
                        os.chown(target, 0, 0)
                        target.chmod(mode)

    def test_symlink_registration_and_parent_directory_are_refused(self):
        runtime = managed.refresh()
        saved = self.store/'saved.json'
        managed.REGISTRY.rename(saved)
        managed.REGISTRY.symlink_to(saved)
        with self.assertRaises(managed.ManagedRuntimeError):
            managed.open_registered_runtime()
        managed.REGISTRY.unlink()
        saved.rename(managed.REGISTRY)
        original = runtime.expected.runtime_files
        destination = original.with_name('saved-files')
        original.rename(destination)
        original.symlink_to(destination, target_is_directory=True)
        with self.assertRaises(managed.ManagedRuntimeError):
            managed.open_registered_runtime()

    def test_duplicate_fields_and_path_traversal_are_refused(self):
        managed.refresh()
        record = self.read_record()
        managed.REGISTRY.write_text('{"format":1,'+json.dumps(record)[1:])
        with self.assertRaisesRegex(managed.ManagedRuntimeError, 'duplicate'):
            managed.open_registered_runtime()
        for name, value in (('generation', '../escape'), ('application', 'org.attacker.App'),
                            ('runtime_commit', 'not-a-commit'), ('format', True)):
            with self.subTest(name=name):
                changed = dict(record, **{name: value})
                self.write_record(changed)
                with self.assertRaisesRegex(managed.ManagedRuntimeError, 'registration is invalid'):
                    managed.open_registered_runtime()

    def test_user_runtime_and_extra_installation_configuration_are_refused(self):
        runtime = managed.refresh()
        for relative in ('empty-user', 'config'):
            path = runtime.generation/relative/'injected'
            path.mkdir()
            try:
                with self.assertRaisesRegex(managed.ManagedRuntimeError, 'search configuration changed'):
                    managed.open_registered_runtime()
            finally:
                path.rmdir()


@unittest.skipUnless(platform.system() == 'Linux' and os.geteuid() != 0,
                     'ordinary Linux user required')
class ManagedRuntimeEnvironmentTests(unittest.TestCase):
    def test_launch_whitelist_does_not_inherit_secrets_or_executable_overrides(self):
        from instance_profile import ExpectedDeployment
        expected = ExpectedDeployment(managed.APPLICATION, 'runtime/'+managed.RUNTIME+'/x86_64/'+managed.BRANCH,
            managed.BRANCH, 'a'*64, 'b'*64, Path('/root-owned/app'), Path('/root-owned/runtime'))
        registered = managed.RegisteredRuntime(expected, Path('/root-owned/generation'), 'c'*64)
        directory = Path('/run/user')/str(os.getuid())
        if not directory.is_dir():
            self.skipTest('ordinary user runtime directory unavailable')
        with tempfile.TemporaryDirectory(prefix='invariant-env-', dir=directory) as temporary:
            scratch = Path(temporary)
            session = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8',
                       'XDG_RUNTIME_DIR': str(directory), 'DBUS_SESSION_BUS_ADDRESS': 'unix:path='+str(directory/'bus')}
            hostile = {'PRIVATE_TOKEN': 'dummy-secret', 'LD_AUDIT': '/evil.so', 'LD_PRELOAD': '/evil.so',
                       'PYTHONPATH': '/evil', 'FLATPAK_BWRAP': '/evil', 'FLATPAK_SYSTEM_DIR': '/evil',
                       'QT_PLUGIN_PATH': '/evil', 'DBUS_SESSION_BUS_ADDRESS': 'tcp:evil', 'HOME': '/evil',
                       'BASH_ENV': '/evil', 'GIO_EXTRA_MODULES': '/evil', 'DISPLAY': ':99'}
            with patch.dict(os.environ, hostile), patch('isolation_scope.manager_environment', return_value=session):
                environment = managed.launch_environment(registered, scratch)
            for key in hostile:
                if key not in ('HOME', 'DBUS_SESSION_BUS_ADDRESS', 'FLATPAK_SYSTEM_DIR'):
                    self.assertNotIn(key, environment, key)
                else:
                    self.assertNotEqual(environment[key], hostile[key])
            self.assertEqual(environment['FLATPAK_USER_DIR'], '/root-owned/generation/empty-user')
            self.assertEqual(environment['FLATPAK_CONFIG_DIR'], '/root-owned/generation/config')
            for key in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
                self.assertTrue(Path(environment[key]).is_dir())
                self.assertEqual(Path(environment[key]).stat().st_mode & 0o777, 0o700)


class HostPackageRecordTests(unittest.TestCase):
    def test_record_order_and_field_case_do_not_hide_multiline_changes(self):
        before=package_status()+package_status('2','other','amd64')
        reordered=package_status('2','other','amd64')+package_status().replace('Package:','package:')
        self.assertEqual(managed._package_digests(before.encode()),managed._package_digests(reordered.encode()))
        original=package_status().replace('Description: Registration fixture','Conffiles:\n /etc/test 1111\nDescription: Registration fixture')
        changed=original.replace(' /etc/test 1111',' /etc/test 2222')
        self.assertNotEqual(managed._package_digests(original.encode()),managed._package_digests(changed.encode()))

    def test_invalid_duplicate_partial_and_excessive_package_records_are_refused(self):
        for raw in (b'',b'Package: partial\nVersion: 1\n',b' orphan continuation\n',
                    package_status().encode()*2,package_status().replace('Version: 1','Version: 1\nversion: 2').encode()):
            with self.assertRaises(managed.ManagedRuntimeError):
                managed._package_digests(raw)
        with patch.object(managed,'MAX_HOST_PACKAGES',1),self.assertRaises(managed.ManagedRuntimeError):
            managed._package_digests((package_status()+package_status('1','other')).encode())

    def test_only_reviewed_all_arch_live_records_are_excluded(self):
        self.assertEqual(managed.LIVE_ONLY_PACKAGE_IDS,frozenset(('live-boot:all',
            'live-boot-initramfs-tools:all','live-config:all','live-config-systemd:all')))
        raw=package_status()+''.join(package_status('1',name) for name in managed.LIVE_ONLY_PACKAGES)
        self.assertEqual(set(managed._package_digests(raw.encode())),{'dummy:all'})
        raw+=package_status('1','live-config','amd64')+package_status('1','live-config-extra')
        self.assertEqual(set(managed._package_digests(raw.encode())),{'dummy:all','live-config:amd64','live-config-extra:all'})
