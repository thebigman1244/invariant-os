#!/usr/bin/env python3
"""Exercise native Wayland in the disposable installed VM, never a host PC.

The ISO's normal session choice is unchanged. A temporary SDDM test override
is restored before returning; the current test session remains for capture.
This proves a desktop prerequisite, not confinement of all desktop apps.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from guest_fixture import test_vm_context

USER = 'invariant'
PASSWORD = 'invariant-vm\n'  # Public account on the new disposable test disk only.

SDDM_SETUP = r'''
from pathlib import Path
import json,os,stat,subprocess
path=Path('/etc/sddm.conf')
backup=Path('/run/invariant-desktop-test')
backup.mkdir(mode=0o700,exist_ok=False)
state={'exists':path.exists()}
if path.exists():
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode): raise ValueError('Unexpected SDDM configuration type')
    (backup/'original').write_bytes(path.read_bytes())
    state['mode']=stat.S_IMODE(info.st_mode)
(backup/'state.json').write_text(json.dumps(state))
path.write_text('[Autologin]\nUser=invariant\nSession=plasma.desktop\nRelogin=false\n')
path.chmod(0o644)
subprocess.run(['/usr/bin/systemctl','restart','sddm.service'],check=True,timeout=90)
'''

SDDM_RESTORE = r'''
from pathlib import Path
import json
backup=Path('/run/invariant-desktop-test')
state=json.loads((backup/'state.json').read_text())
path=Path('/etc/sddm.conf')
if state['exists']:
    path.write_bytes((backup/'original').read_bytes())
    path.chmod(state['mode'])
else: path.unlink()
'''

GUI_PROBE = r'''
import json,os,sys,time
from pathlib import Path
sys.path.insert(0,'/usr/lib/invariant')
from frontend_guard import harden_frontend
harden_frontend()
from PySide6.QtCore import QSettings,QTimer
from PySide6.QtWidgets import QApplication
from center import Center
from terminal import Terminal
scratch=Path(sys.argv[1])
app=QApplication(['Invariant Wayland check'])
app.setStyle('Fusion')
settings=QSettings(str(scratch/'center.ini'),QSettings.Format.IniFormat)
center=Center(settings,smoke_test=True)
center.show()
command=('ivc run /usr/share/invariant/examples/hello.iv --isolated && '
         'ivc run /usr/share/invariant/examples/hello.ivl --isolated; sleep 120')
terminal=Terminal(command=['/bin/sh','-c',command])
terminal.show()
sys.path.insert(0,sys.argv[2])
from native_desktop_lease import NativeDisplayLease
capture_lease=NativeDisplayLease('unix:path='+os.environ['XDG_RUNTIME_DIR']+'/bus').acquire()
app.aboutToQuit.connect(capture_lease.close)
from recovery_flow import exercise_recovery_desktop
recovery=exercise_recovery_desktop(app,scratch/'Recovery project')
from draft_flow import exercise_draft_recovery_window
draft_recovery=exercise_draft_recovery_window(app,json.loads((scratch/'draft-fixture.json').read_text()))
started=time.monotonic()
timer=QTimer()
def check():
    text='\n'.join(terminal.tabs.currentWidget().screen.display)
    checks={'qt_native_wayland':app.platformName()=='wayland',
        'center_exposed':center.windowHandle() is not None and center.windowHandle().isExposed(),
        'terminal_exposed':terminal.windowHandle() is not None and terminal.windowHandle().isExposed(),
        'both_isolated_languages':'Hello from Invariant OS' in text and 'Hello from Invariant Low' in text and '42' in text}
    if all(checks.values()) or time.monotonic()-started>60:
        timer.stop()
        capture_lease.verify()
        checks.update(recovery['checks'])
        checks.update(draft_recovery['checks'])
        report={'checks':checks,'qt_platform':app.platformName(),'terminal_text':text,'recovery':recovery,
                'draft_recovery':draft_recovery,
                'capture_display_lease':capture_lease.evidence(),
                'image_release':json.loads(Path('/usr/lib/invariant/release.json').read_text())}
        (scratch/'gui-result.json').write_text(json.dumps(report))
        QTimer.singleShot(120000,app.quit)
timer.timeout.connect(check)
timer.start(100)
app.exec()
capture_lease.close()
center.close()
terminal.close()
'''


def root_script(source: str) -> subprocess.CompletedProcess:
    encoded = base64.b64encode(source.encode()).decode('ascii')
    return subprocess.run(['sudo', '-S', '-p', '', '/usr/bin/python3', '-c',
        'import base64;exec(base64.b64decode(' + repr(encoded) + '))'], input=PASSWORD,
        text=True, capture_output=True, timeout=110)


def wait_wayland() -> tuple[dict, int]:
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        shell = subprocess.run(['/usr/bin/pgrep', '-u', USER, '-x', 'plasmashell'],
                               capture_output=True, text=True, timeout=5)
        compositor = subprocess.run(['/usr/bin/pgrep', '-u', USER, '-x', 'kwin_wayland'],
                                    capture_output=True, text=True, timeout=5)
        if shell.returncode == 0 and compositor.returncode == 0:
            pid = int(shell.stdout.split()[0])
            try:
                values = {}
                for item in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
                    key, separator, value = item.partition(b'=')
                    if separator:
                        values[key.decode()] = value.decode()
                if values.get('WAYLAND_DISPLAY') and values.get('XDG_SESSION_TYPE') == 'wayland':
                    return values, pid
            except (OSError, UnicodeError):
                pass
        time.sleep(1)
    raise TimeoutError('Plasma did not establish a native Wayland session')


def wait_splash() -> float:
    started = time.monotonic()
    while time.monotonic() - started < 180:
        splash = subprocess.run(['/usr/bin/pgrep', '-u', USER, '-x', 'ksplashqml'],
                                capture_output=True, timeout=5)
        if splash.returncode == 1:
            return round(time.monotonic() - started, 3)
        if splash.returncode != 0:
            raise RuntimeError('Could not inspect the Plasma startup splash')
        time.sleep(.5)
    raise TimeoutError('The Plasma startup splash still covers the desktop')


def main() -> dict:
    root = Path(__file__).resolve().parent
    report = {'passed': False, 'checks': {}, 'session_requested': 'wayland'}
    try:
        report['vm_fixture'] = test_vm_context()
        report['checks']['disposable_vm'] = True
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report['checks']['disposable_vm'] = False
        report['fixture_error'] = str(error)
        return report
    manifest_bytes = (root/'source-hashes.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    report['source_commit'] = manifest['commit']
    report['source_manifest_sha256'] = hashlib.sha256(manifest_bytes).hexdigest()
    report['checks']['source_hashes'] = bool(manifest['files']) and all(
        (root/name).resolve().is_relative_to(root) and hashlib.sha256((root/name).read_bytes()).hexdigest() == digest
        for name, digest in manifest['files'].items())
    if not report['checks']['source_hashes']:
        return report
    sys.path.insert(0, str(root/'app'))
    from security_baseline import flatpak_fix_report
    report['flatpak_known_fix'] = flatpak_fix_report()
    report['checks']['flatpak_known_fix'] = report['flatpak_known_fix']['passed']
    report['checks']['wayland_entry'] = Path('/usr/share/wayland-sessions/plasma.desktop').is_file()
    if not all(report['checks'].values()):
        return report
    attempted_setup = False
    display_lease = None
    try:
        attempted_setup = True
        setup = root_script(SDDM_SETUP)
        report['setup_log'] = (setup.stdout + setup.stderr)[-8000:]
        report['checks']['session_setup'] = setup.returncode == 0
        if not report['checks']['session_setup']:
            return report
        session, pid = wait_wayland()
        report['plasma_pid'] = pid
        report['checks']['splash_finished'] = False
        report['splash_wait_seconds'] = wait_splash()
        report['checks']['splash_finished'] = True
        runtime = Path(session['XDG_RUNTIME_DIR'])
        display = session['WAYLAND_DISPLAY']
        if '/' in display or runtime != Path('/run/user')/str(os.getuid()):
            raise ValueError('Unexpected native session socket path')
        info = (runtime/display).lstat()
        report['checks']['wayland_socket'] = stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()
        sessions = subprocess.check_output(['/usr/bin/loginctl', 'list-sessions', '--no-legend'], text=True, timeout=5)
        report['login_sessions'] = []
        report['checks']['login_wayland'] = False
        for line in sessions.splitlines():
            identity = line.split()[0]
            detail = subprocess.check_output(['/usr/bin/loginctl', 'show-session', identity,
                '--property=User', '--property=Type', '--property=Class', '--property=Service'], text=True, timeout=5)
            properties = dict(item.split('=', 1) for item in detail.splitlines() if '=' in item)
            report['login_sessions'].append(dict(properties, id=identity))
            if properties.get('User') == str(os.getuid()) and properties.get('Type') == 'wayland':
                report['session_id'] = identity
                report['session_type'] = 'wayland'
                report['checks']['login_wayland'] = True
                break
        environment = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8',
            'HOME': str(Path.home()), 'USER': USER, 'LOGNAME': USER, 'QT_QPA_PLATFORM': 'wayland'}
        for key in ('WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS',
                    'XDG_SESSION_TYPE', 'XDG_CURRENT_DESKTOP', 'XDG_SESSION_DESKTOP'):
            if key in session:
                environment[key] = session[key]
        portal = subprocess.run(['/usr/bin/gdbus', 'call', '--session', '--dest', 'org.freedesktop.portal.Desktop',
            '--object-path', '/org/freedesktop/portal/desktop', '--method', 'org.freedesktop.DBus.Properties.Get',
            'org.freedesktop.portal.FileChooser', 'version'], env=environment, capture_output=True, text=True, timeout=60)
        report['portal_version'] = (portal.stdout + portal.stderr)[-2000:]
        report['checks']['file_chooser_portal'] = portal.returncode == 0 and 'uint32' in portal.stdout
        sys.path.insert(0, str(Path(__file__).resolve().parent/'tests'))
        from native_desktop_lease import NativeDisplayLease
        display_lease = NativeDisplayLease('unix:path='+str(runtime/'bus')).acquire()
        report['native_display_lease'] = display_lease.evidence()
        report['checks']['native_display_inhibitor'] = display_lease.held
        from managed_launch import run_terminal
        managed = run_terminal(smoke=True, wayland=display, hold_seconds=2, smoke_capture=True)
        report['managed_terminal'] = dict(managed.evidence, returncode=managed.returncode,
            stdout=managed.stdout.decode(errors='replace'), stderr=managed.stderr.decode(errors='replace'))
        shared=managed.evidence['aggregate']
        report['checks']['managed_shared_budget'] = (shared['verified'] is True
            and shared['tasks_max']==256 and shared['cpu_weight']==80
            and Path(shared['app_scope']).parent.as_posix()==shared['group'])
        preparation=managed.evidence['preparation_resources']
        report['checks']['managed_preparation_budget'] = (preparation['verified'] is True
            and preparation['memory_max']==512*1024*1024 and preparation['tasks_max']==32
            and preparation['memory_swap_max']==0 and preparation['cpu_percent']==100
            and preparation['aggregate_group']==shared['group']
            and Path(preparation['scope']).parent.as_posix()==shared['group']
            and managed.evidence['preparation_scope_empty_after_exit'] is True)
        report['checks']['managed_terminal_native_wayland'] = (managed.returncode == 0
            and b'Qt platform: wayland' in managed.stdout
            and managed.evidence['profile']['native_wayland'] is True
            and managed.evidence['profile']['wayland_binding']['security_context'] is True
            and bool(managed.evidence['frame']['sha256'])
            and managed.evidence['released'] is True
            and managed.evidence['scope_empty_after_exit'] is True)
        report['checks']['managed_editor_native_workflow'] = (managed.returncode == 0
            and b'Invariant Editor edit/save/run workflow passed for both languages.' in managed.stdout
            and bool(managed.evidence['editor_frame']['sha256']))
        report['checks']['managed_host_integrations_filtered'] = (managed.returncode == 0
            and b'Managed host integration isolation checks passed.' in managed.stdout
            and managed.evidence['preparation']['private_state'] is True
            and managed.evidence['preparation']['private_pseudo_devices'] is True
            and managed.evidence['profile']['filtered_host_integrations_required'] is True
            and '/run/systemd/journal' in managed.evidence['preparation']['filtered_directories'])
        report['checks']['managed_native_compiler_layout'] = (managed.returncode == 0
            and b'Managed native compiler layout checks passed.' in managed.stdout)
        report['checks']['managed_native_function_calls'] = (managed.returncode == 0
            and b'Managed native function call checks passed for both languages.' in managed.stdout)
        sys.path.insert(0, str(Path(__file__).resolve().parent/'tests'))
        from project_flow import exercise_persistent_projects
        projects = exercise_persistent_projects(wayland=display, capture=True)
        report['persistent_projects'] = projects['sessions']
        report['checks']['managed_project_durable_reopen'] = projects['passed']
        report['checks']['managed_project_review_workflow'] = (all(row['kept_tree'] and row['tree_reopened']
            for row in projects['sessions']) and bool(projects['native_high']['review_frame']['sha256']))
        report['checks']['managed_project_final_checkpoint'] = (all(
            row['final_checkpoints'] == (1 if row['instance'] == 1 else 0)
            and (row['instance'] != 1 or row['commands_stopped'] > 0)
            for row in projects['sessions']))
        report['checks']['managed_project_fresh_instances'] = (len(projects['sessions']) == 6
            and all(item['fresh_cache'] and item['scope_empty_after_exit'] and item['native_wayland']
                    for item in projects['sessions']))
        # Retain the earlier baseline hashes, but export the actual persistent
        # Editor/Terminal windows as the primary frames for visual review.
        baseline = report['managed_terminal']
        for key in ('frame', 'editor_frame'):
            baseline[key] = {'sha256': baseline[key]['sha256']}
        report['managed_baseline'] = baseline
        report['managed_terminal'] = projects['native_high']
        scratch = Path(tempfile.mkdtemp(prefix='invariant-wayland-check-'))
        from default_entry_flow import exercise_default_entries
        default_entries = exercise_default_entries(wayland=display)
        report['default_programming_entries'] = default_entries
        report['checks']['default_terminal_private'] = default_entries['sessions'][0]['passed']
        report['checks']['default_editor_private'] = default_entries['sessions'][1]['passed']
        from draft_flow import exercise_draft_termination
        draft_proof=exercise_draft_termination(wayland=display,capture=True,directory=scratch/'draft-check')
        report['draft_termination']=draft_proof
        report['checks']['managed_draft_crash_recovery']=draft_proof['passed']
        report['checks']['managed_draft_fresh_instance']=draft_proof['fresh_instance']
        (scratch/'draft-fixture.json').write_text(json.dumps(draft_proof['fixture']))
        import programming_benchmark
        measured=programming_benchmark.collect(display,samples=20)
        report['programming_performance']=measured
        report['checks']['programming_measurements_complete']=measured['passed']
        script = scratch/'probe.py'
        script.write_text(GUI_PROBE)
        with (scratch/'gui.log').open('wb') as log:
            child = subprocess.Popen(['/usr/bin/python3', '-u', str(script), str(scratch),
                str(Path(__file__).resolve().parent/'tests')],
                env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 90
        while not (scratch/'gui-result.json').exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(.1)
        report['gui_log'] = (scratch/'gui.log').read_text(errors='replace')[-12000:]
        if (scratch/'gui-result.json').exists():
            gui = json.loads((scratch/'gui-result.json').read_text())
            report['gui'] = gui
            report['checks'].update(gui['checks'])
        else:
            report['checks']['gui_result'] = False
        report['checks']['gui_still_visible_for_capture'] = child.poll() is None
        capture_lease = report.get('gui', {}).get('capture_display_lease', {})
        report['checks']['native_capture_inhibitor'] = (child.poll() is None
            and capture_lease.get('held') is True and capture_lease.get('lock_settings_changed') is False)
        display_lease.verify()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, TimeoutError) as error:
        report['checks']['runner_completed'] = False
        report['error'] = f'{type(error).__name__}: {error}'
    finally:
        if display_lease is not None:
            try:
                display_lease.close()
                report['native_display_lease'] = display_lease.evidence()
                report['checks']['native_display_controller_released'] = (
                    report['native_display_lease']['released'] is True
                    and report['native_display_lease']['connection_closed'] is True)
            except RuntimeError as error:
                report['checks']['native_display_controller_released'] = False
                report['display_lease_release_error'] = str(error)
        if attempted_setup:
            try:
                restored = root_script(SDDM_RESTORE)
                report['checks']['session_config_restored'] = restored.returncode == 0
                report['restore_log'] = (restored.stdout + restored.stderr)[-2000:]
            except (OSError, subprocess.SubprocessError) as error:
                report['checks']['session_config_restored'] = False
                report['restore_log'] = str(error)
        report['passed'] = bool(report['checks']) and all(value is True for value in report['checks'].values())
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', choices=('wayland',), required=True)
    parser.parse_args()
    try:
        result = main()
    except Exception as error:
        result = {'checks': {'runner_completed': False}, 'passed': False, 'error': f'{type(error).__name__}: {error}'}
    print('\nINVARIANT_DESKTOP_RESULT ' + json.dumps(result), flush=True)
    raise SystemExit(0 if result['passed'] else 1)
