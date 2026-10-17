"""Pure logic regression tests. Temporary files only; no real startup writes."""
import configparser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import activity
import desktop_entries as de
import package_probe as pp
import startup

APP = b"# comment\n[Desktop Entry]\nType=Application\nName=Example\nExec=/usr/bin/example %U\nComment=Test application\nOnlyShowIn=KDE;\n[Desktop Action Help]\nName=Help\nExec=/usr/bin/example --help\nHidden=false\n"


class EntriesTests(unittest.TestCase):
    def test_parsing_keeps_case_and_percent(self):
        e=de.parse_entry(APP)
        self.assertEqual(e['Exec'], '/usr/bin/example %U')
        self.assertNotIn('Hidden', e)

    def test_missing_main_group_rejected(self):
        with self.assertRaises(ValueError): de.parse_entry(b'[Other]\nName=bad\n')

    def test_defaults_rejected(self):
        with self.assertRaises(ValueError): de.parse_entry(b'[DEFAULT]\nExec=bad\n[Desktop Entry]\nName=x\n')

    def test_duplicate_key_rejected(self):
        with self.assertRaises(configparser.Error): de.parse_entry(APP.replace(b'Name=Example',b'Name=One\nName=Two'))

    def test_oversized_rejected(self):
        with self.assertRaises(ValueError): de.parse_entry(b'a' * (de.MAX_ENTRY_BYTES+1))

    def test_nul_rejected(self):
        with self.assertRaises(ValueError): de.parse_entry(APP+b'\x00')

    def test_hidden_preserves_other_group_and_exec(self):
        result=de.set_hidden(APP, True)
        self.assertEqual(de.parse_entry(result)['Hidden'], 'true')
        self.assertIn(b'Exec=/usr/bin/example %U',result)
        self.assertTrue(result.endswith(b'Hidden=false\n'))
        self.assertTrue(result.startswith(b'# comment\n'))

    def test_hidden_replaced_not_duplicated(self):
        twice=de.set_hidden(de.set_hidden(APP,True),False)
        self.assertEqual(twice.count(b'Hidden='),2)  # one main and one action
        self.assertEqual(de.parse_entry(twice)['Hidden'],'false')

    def test_hidden_added_at_eof(self):
        text=APP.split(b'[Desktop Action Help]')[0]
        self.assertEqual(de.parse_entry(de.set_hidden(text,True))['Hidden'],'true')

    def test_desktop_filters(self):
        self.assertEqual(de.condition({'OnlyShowIn':'GNOME;'}, {'KDE'}), 'Not for this desktop')
        self.assertEqual(de.condition({'NotShowIn':'KDE;'}, {'KDE'}), 'Excluded on this desktop')
        self.assertEqual(de.condition({'OnlyShowIn':'KDE;'}, {'KDE'}), '')

    @patch('desktop_entries.shutil.which',return_value=None)
    def test_missing_tryexec(self,_):
        self.assertIn('missing',de.condition({'TryExec':'missing'}))

    def test_autostart_extra_condition(self):
        self.assertIn('Additional', de.condition({'X-KDE-autostart-condition':'test'}))

    @patch.dict(os.environ, {'XDG_CONFIG_HOME':'relative', 'XDG_CONFIG_DIRS':'relative:/etc/xdg:/etc/xdg'})
    def test_xdg_absolute_and_deduplicated(self):
        self.assertEqual(de.xdg_home('XDG_CONFIG_HOME','.config'),Path.home()/'.config')
        self.assertEqual(de.xdg_dirs('XDG_CONFIG_DIRS',''),[Path('/etc/xdg')])

    def test_read_regular_refuses_link(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'a').write_bytes(APP); (p/'b').symlink_to(p/'a')
            with self.assertRaises(OSError): de.read_regular(p/'b')
            self.assertEqual(de.read_regular(p/'b',allow_link=True),APP)

    def test_read_regular_rejects_fifo_without_blocking(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fifo'; os.mkfifo(p)
            with self.assertRaises(ValueError): de.read_regular(p)

    def test_inventory_precedence_and_no_execution(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a',Path(d)/'b'; a.mkdir();b.mkdir()
            (a/'test.desktop').write_bytes(de.set_hidden(APP,True))
            (b/'test.desktop').write_bytes(APP)
            (b/'second.desktop').write_bytes(APP.replace(b'Name=Example',b'Name=Second'))
            with patch('subprocess.run',side_effect=AssertionError('never execute')):
                result=de.scan_applications([a,b])
            self.assertEqual([r['name'] for r in result['rows']],['Second'])

    def test_inventory_invalid_override_masks_vendor(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a',Path(d)/'b';a.mkdir();b.mkdir()
            (a/'test.desktop').write_text('malformed')
            (b/'test.desktop').write_bytes(APP)
            result=de.scan_applications([a,b])
            self.assertEqual(result['rows'],[]);self.assertEqual(result['errors'],1)

    def test_inventory_flatpak_label_is_not_trust(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'a.desktop').write_bytes(APP.replace(b'Type=Application',b'Type=Application\nX-Flatpak=org.test.App'))
            self.assertEqual(de.scan_applications([p])['rows'][0]['kind'],'Flatpak launcher')

    def test_inventory_scan_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            for n in range(4):(p/f'{n}.desktop').write_bytes(APP)
            with patch('desktop_entries.MAX_ENTRIES',2): result=de.scan_applications([p])
            self.assertTrue(result['partial']);self.assertEqual(len(result['rows']),2)

    def test_display_text_is_plain_and_bounded(self):
        self.assertEqual(de.display_text('a\nb\t\x00c'),'a b  c')
        self.assertEqual(len(de.display_text('a'*1000)),300)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.home=self.root/'user';self.system=self.root/'system'
        (self.system/'autostart').mkdir(parents=True)
        self.vendor=self.system/'autostart/example.desktop';self.vendor.write_bytes(APP)
        self.manager=startup.StartupManager(self.home,[self.system])

    def entry(self): return self.manager.scan()['rows'][0]

    def toggle(self, hidden):
        r=self.entry();return self.manager.modify(r['filename'],hidden=hidden,expected_hash=r['fingerprint'])

    def test_scan_does_not_create_personal_files(self):
        r=self.entry();self.assertFalse(self.home.exists());self.assertFalse(r['hidden']);self.assertEqual(r['source'],'System default')

    def test_disable_creates_only_personal_override(self):
        backup=self.toggle(True)
        self.assertTrue(backup.is_file());self.assertEqual(self.vendor.read_bytes(),APP)
        self.assertTrue(self.entry()['hidden']);self.assertEqual(self.entry()['source'],'Personal override')

    def test_undo_removes_new_override(self):
        self.toggle(True);self.manager.undo()
        self.assertFalse(self.manager.own('example.desktop').exists());self.assertFalse(self.entry()['hidden'])

    def test_undo_restores_exact_personal_bytes(self):
        own=self.manager.own('example.desktop');own.parent.mkdir(parents=True)
        original=APP.replace(b'Name=Example',b'Name=User custom')
        own.write_bytes(original);self.toggle(True);self.manager.undo()
        self.assertEqual(own.read_bytes(),original)

    def test_backup_before_content(self):
        own=self.manager.own('example.desktop');own.parent.mkdir(parents=True);own.write_bytes(APP)
        backup=self.toggle(True); data=json.loads(backup.read_bytes())
        import base64
        self.assertEqual(base64.b64decode(data['personal_before_base64']),APP)
        self.assertEqual(backup.stat().st_mode & 0o777,0o600)

    def test_stale_selection_refused(self):
        r=self.entry();self.vendor.write_bytes(APP+b'# changed\n')
        with self.assertRaises(ValueError):self.manager.modify(r['filename'],hidden=True,expected_hash=r['fingerprint'])
        self.assertFalse(self.home.exists())

    def test_external_edit_blocks_undo(self):
        self.toggle(True);own=self.manager.own('example.desktop');own.write_bytes(APP+b'# external\n')
        with self.assertRaises(ValueError):self.manager.undo()
        self.assertTrue(own.read_bytes().endswith(b'# external\n'))

    def test_new_external_override_blocks_undo_of_restore(self):
        self.toggle(True);r=self.entry();self.manager.modify(r['filename'],hidden=None,expected_hash=r['fingerprint'])
        self.manager.own('example.desktop').write_bytes(APP+b'# external\n')
        with self.assertRaises(ValueError):self.manager.undo()

    def test_restore_default_then_undo(self):
        self.toggle(True);r=self.entry();self.manager.modify(r['filename'],hidden=None,expected_hash=r['fingerprint'])
        self.assertFalse(self.entry()['hidden']);self.manager.undo();self.assertTrue(self.entry()['hidden'])

    def test_disable_enable_then_undo_twice(self):
        self.toggle(True);self.toggle(False);self.assertFalse(self.entry()['hidden'])
        self.manager.undo();self.assertTrue(self.entry()['hidden'])
        self.manager.undo();self.assertFalse(self.manager.own('example.desktop').exists())

    def test_restore_requires_personal_override(self):
        r=self.entry()
        with self.assertRaises(ValueError):self.manager.modify(r['filename'],hidden=None,expected_hash=r['fingerprint'])

    def test_symlink_personal_file_not_written(self):
        own=self.manager.own('example.desktop');own.parent.mkdir(parents=True);own.symlink_to(self.vendor)
        with self.assertRaises(OSError):self.manager.modify('example.desktop',hidden=True,expected_hash=de.fingerprint(APP))
        self.assertEqual(self.vendor.read_bytes(),APP)

    def test_linked_parent_not_written(self):
        self.home.mkdir();(self.home/'autostart').symlink_to(self.system/'autostart',target_is_directory=True)
        with self.assertRaises(ValueError):self.manager.modify('example.desktop',hidden=True,expected_hash=de.fingerprint(APP))
        self.assertEqual(self.vendor.read_bytes(),APP)

    def test_protected_desktop_components(self):
        for name in startup.PROTECTED:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):self.manager.modify(name,hidden=True,expected_hash='no')

    def test_traversal_and_bad_names_rejected(self):
        for name in ('../x.desktop','x/y.desktop','x\\y.desktop','bad\n.desktop','.hidden.desktop','not-an-entry', 'x'*260+'.desktop'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):startup.valid_name(name)

    def test_no_undo_without_change(self):
        with self.assertRaises(ValueError):self.manager.undo()

    def test_backup_failure_prevents_edit(self):
        with patch('startup.replace_file',side_effect=OSError('full')):
            with self.assertRaises(OSError):self.toggle(True)
        self.assertFalse(self.manager.own('example.desktop').exists())

    def test_no_shell_or_subprocess(self):
        with patch('subprocess.run',side_effect=AssertionError('never execute')),patch('subprocess.Popen',side_effect=AssertionError('never execute')):
            self.toggle(True);self.manager.undo()

    def test_desktop_condition_reported_separately(self):
        self.vendor.write_bytes(APP.replace(b'OnlyShowIn=KDE;',b'OnlyShowIn=GNOME;'))
        r=self.entry();self.assertFalse(r['hidden']);self.assertIn('Not for',r['condition'])


class ActivityTests(unittest.TestCase):
    def test_guest_is_not_double_counted(self):
        self.assertEqual(activity.cpu_counters('cpu 10 20 30 40 5 6 7 8 100 200\n'),(126,45))

    def test_percent_needs_two_samples(self): self.assertIsNone(activity.cpu_percent(None,(5,3)))
    def test_percent_correct(self): self.assertEqual(activity.cpu_percent((100,20),(200,60)),60.0)
    def test_counter_reset_rejected(self): self.assertIsNone(activity.cpu_percent((200,50),(100,40)))
    def test_decreasing_iowait_rejected(self): self.assertIsNone(activity.cpu_percent((100,40),(200,30)))
    def test_zero_interval_rejected(self): self.assertIsNone(activity.cpu_percent((10,2),(10,2)))
    def test_malformed_counter_rejected(self): self.assertIsNone(activity.cpu_counters('cpu bad 1 2 3'))
    def test_negative_counter_rejected(self): self.assertIsNone(activity.cpu_counters('cpu -1 2 3 4'))

    def test_memory_available_includes_cache(self):
        m=activity.memory_summary('MemTotal: 1000 kB\nMemAvailable: 600 kB\nMemFree: 100 kB\nSwapTotal: 500 kB\nSwapFree: 400 kB\n')
        self.assertEqual(m['memory_used'],400*1024);self.assertEqual(m['swap_used'],100*1024)

    def test_missing_available_not_free(self):
        self.assertIsNone(activity.memory_summary('MemTotal: 1000 kB\nMemFree: 100 kB')['memory_used'])

    def test_swap_zero_is_not_unavailable(self): self.assertEqual(activity.memory_summary('SwapTotal: 0 kB\nSwapFree: 0 kB')['swap_used'],0)

    @patch('activity.shutil.disk_usage',side_effect=OSError('not available'))
    def test_missing_disk_not_zero(self,_):self.assertIsNone(activity.filesystem_space(Path('/'))['free'])

    def test_sampler_fake_proc(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'stat').write_text('cpu 100 0 0 100\n');(p/'meminfo').write_text('MemTotal: 1000 kB\nMemAvailable: 100 kB\n');(p/'cmdline').write_text('boot=live')
            sampler=activity.Sampler(p);first=sampler.sample(p)
            self.assertIsNone(first['cpu_percent']);self.assertTrue(first['live_session'])
            (p/'stat').write_text('cpu 150 0 0 150\n');second=sampler.sample(p)
            self.assertEqual(second['cpu_percent'],50.0);self.assertTrue(second['warnings'])


class PackageProbeTests(unittest.TestCase):
    def cache(self,n=1):
        class Cache(list):
            broken_count=0
            dpkg_journal_dirty=False
        return Cache([NS(name=f'pkg{i}',is_installed=True,is_upgradable=True,installed=NS(version='1.0'),candidate=NS(version='1.1',origins=[NS(origin='Debian',archive='trixie',component='main')])) for i in range(n)])

    def test_cached_candidates_not_online_status(self):
        result=pp.cached_candidates(self.cache())
        self.assertFalse(result['online_checked']);self.assertEqual(result['count'],1)
        self.assertEqual(result['rows'][0]['source'],'Debian / trixie / main')

    def test_empty_cache_not_up_to_date(self):
        result=pp.cached_candidates(self.cache(0));self.assertFalse(result['online_checked'])
        self.assertIn('excludes Flatpak',result['scope'])

    def test_uninstalled_package_not_counted(self):
        c=self.cache();c[0].is_installed=False
        self.assertEqual(pp.cached_candidates(c)['count'],0)

    def test_limit_is_explicit(self):
        with patch('package_probe.MAX_ROWS',2): result=pp.cached_candidates(self.cache(4))
        self.assertTrue(result['partial']);self.assertEqual(result['count'],4);self.assertEqual(len(result['rows']),2)

    def test_broken_state_reported(self):
        c=self.cache();c.broken_count=3;c.dpkg_journal_dirty=True
        r=pp.cached_candidates(c);self.assertEqual(r['broken_count'],3);self.assertTrue(r['dpkg_interrupted'])

    @patch('package_probe.shutil.which',return_value=None)
    def test_missing_flatpak_not_empty_success(self,_):
        self.assertEqual(pp.flatpak_inventory()['status'],'unavailable')

    @patch('package_probe.shutil.which',return_value='/usr/bin/flatpak')
    @patch('package_probe.subprocess.run',side_effect=subprocess.TimeoutExpired('flatpak',7))
    def test_failed_flatpak_read_partial_not_empty_certification(self,_run,_which):
        result=pp.flatpak_inventory();self.assertEqual(result['status'],'partial');self.assertEqual(len(result['errors']),4)

    @patch('package_probe.shutil.which',return_value='/usr/bin/flatpak')
    def test_flatpak_local_commands_and_scope(self,_):
        def fake(args,**kw):
            self.assertNotIn('shell',kw);self.assertEqual(kw['timeout'],7)
            self.assertIn(args[1],('list','remotes'))
            output='org.example.App\tExample\t1.0\ttest\n' if args[1]=='list' else 'test\t\n'
            return subprocess.CompletedProcess(args,0,output,'')
        with patch('package_probe.subprocess.run',side_effect=fake):result=pp.flatpak_inventory()
        self.assertEqual(result['status'],'ok');self.assertEqual(len(result['rows']),2)
        self.assertEqual({r['scope'] for r in result['rows']},{'user','system'})

    def test_probe_rejects_arbitrary_commands(self):
        with self.assertRaises(ValueError): pp.run_probe('install')

    def test_reader_has_no_package_mutation_methods(self):
        source=(ROOT/'app/package_probe.py').read_text()
        for token in ('mark_install(','.commit(','.update(','.upgrade(', 'remote-add', 'shell=True'):
            self.assertNotIn(token,source)


class ControlsSourceTests(unittest.TestCase):
    def test_new_dependencies_explicit(self):
        p=(ROOT/'live/config/package-lists/controls.list.chroot').read_text().splitlines()
        for name in ('python3-apt','flatpak','plasma-discover-backend-flatpak','kde-config-flatpak','packagekit','xdg-desktop-portal-kde'):
            self.assertIn(name,p)

    def test_version(self): self.assertEqual(json.loads((ROOT/'release.json').read_text())['version'],'0.5.0-alpha6')

    def test_gui_async_reader(self):
        source=(ROOT/'app/controlspane.py').read_text()
        self.assertIn('QProcess(self)',source);self.assertIn('self.deadline.start(35000)',source)
        self.assertNotIn('shell=True',source)

    def test_no_silent_remote_or_privileged_install(self):
        for name in ('controlspane.py','package_probe.py','startup.py'):
            source=(ROOT/'app'/name).read_text()
            for token in ('sudo ', 'pkexec ', '--no-sandbox', 'remote-add', 'allow_unauthenticated=True'):
                self.assertNotIn(token,source)

    def test_new_modules_are_packaged(self):
        source=(ROOT/'scripts/make-deb.py').read_text()
        for name in ('desktop_entries.py','activity.py','startup.py','package_probe.py','controlspane.py','gui_checks04.py'):
            self.assertIn('"'+name+'"',source)

    def test_page_navigation_uses_names(self):
        source=(ROOT/'app/center.py').read_text()
        self.assertIn('window.jump("notes"',source)
        self.assertIn('self.jump("apps")',source)
        self.assertNotIn('self.jump(6)',source)


if __name__ == '__main__':unittest.main()


class Pipeline04Tests(unittest.TestCase):
    def test_separate_gui_job_before_image(self):
        import yaml
        workflow=yaml.safe_load((ROOT/'.github/workflows/check.yml').read_text())
        job=workflow['jobs']['gui']
        self.assertEqual(job['needs'],'check')
        cmd=job['steps'][1]['run']
        self.assertIn('debian:trixie-slim',cmd)
        self.assertIn('target=/src,readonly',cmd)
        self.assertNotIn('--privileged',cmd)
        self.assertIn('app/center.py --smoke-test',cmd)
        self.assertIn('app/quicklaunch.py --smoke-test',cmd)

    def test_controls_hook_requires_login_and_apt(self):
        hook=(ROOT/'live/config/hooks/live/040-system-controls.hook.chroot').read_text()
        for name in ('user-setup','python3-apt','kde-config-flatpak','online_checked'):
            self.assertIn(name,hook)
        self.assertNotIn('apt-get update',hook)
        self.assertNotIn('remote-add',hook)

    def test_new_document_packaged(self):
        self.assertTrue((ROOT/'docs/CONTROLS-0.4.md').is_file())
        self.assertIn('docs/CONTROLS-0.4.md',(ROOT/'scripts/make-deb.py').read_text())
