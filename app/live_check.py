#!/usr/bin/env python3
"""Live VM readiness evidence, reported to the journal and a test serial port."""
from __future__ import annotations

import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import time

from live_session import selected_session


def desktop_state(expected: str) -> dict:
    uid = pwd.getpwnam('live').pw_uid
    shell = subprocess.run(['pgrep', '-u', 'live', '-x', 'plasmashell'],
                           capture_output=True, text=True, timeout=5)
    compositor = subprocess.run(['pgrep', '-u', 'live', '-x', 'kwin_' + expected],
                                capture_output=True, timeout=5)
    splash = subprocess.run(['pgrep', '-u', 'live', '-x', 'ksplashqml'],
                            capture_output=True, timeout=5)
    state = {'plasma_login': shell.returncode == 0, 'compositor': compositor.returncode == 0,
             'splash_finished': splash.returncode == 1, 'session_environment': False,
             'display_socket': False, 'login_session': False}
    if shell.returncode != 0:
        return state
    pid = int(shell.stdout.split()[0])
    environment = {}
    for item in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
        key, separator, value = item.partition(b'=')
        if separator:
            environment[key.decode()] = value.decode()
    state['session_environment'] = environment.get('XDG_SESSION_TYPE') == expected
    if expected == 'wayland':
        runtime = Path('/run/user') / str(uid)
        display = environment.get('WAYLAND_DISPLAY', '')
        if environment.get('XDG_RUNTIME_DIR') == str(runtime) and display and '/' not in display:
            info = (runtime / display).lstat()
            state['display_socket'] = stat.S_ISSOCK(info.st_mode) and info.st_uid == uid
    else:
        display = re.fullmatch(r':(\d+)(?:\.\d+)?', environment.get('DISPLAY', ''))
        if display:
            state['display_socket'] = Path('/tmp/.X11-unix/X' + display[1]).is_socket()
    sessions = subprocess.check_output(['loginctl', 'list-sessions', '--no-legend'],
                                       text=True, timeout=5)
    for line in sessions.splitlines():
        identity = line.split()[0]
        detail = subprocess.check_output(['loginctl', 'show-session', identity,
            '--property=User', '--property=Type', '--property=Class', '--property=Active'],
            text=True, timeout=5)
        properties = dict(item.split('=', 1) for item in detail.splitlines() if '=' in item)
        if (properties.get('User') == str(uid) and properties.get('Type') == expected
                and properties.get('Class') == 'user' and properties.get('Active') == 'yes'):
            state['login_session'] = True
    return state


def main():
    expected = selected_session(Path('/proc/cmdline').read_text())
    report = {'native_high': False, 'native_low': False, 'session_requested': expected,
              'desktop_checks': {}}
    errors = []
    examples = Path('/usr/share/invariant/examples')
    for name, key, expected_output in [('hello.iv', 'native_high', 'Hello from Invariant OS\n42\n'),
                                ('hello.ivl', 'native_low', 'Hello from Invariant Low\n')]:
        try:
            result = subprocess.run(['runuser', '-u', 'live', '--', 'ivc', 'run', str(examples / name)],
                                    capture_output=True, text=True, timeout=20)
            report[key] = result.returncode == 0 and result.stdout == expected_output
            if not report[key]:
                errors.append(f'{name}: {result.stderr or result.stdout}')
        except (OSError, subprocess.TimeoutExpired) as error:
            errors.append(str(error))
    deadline = time.monotonic() + 180
    last_error = ''
    while time.monotonic() < deadline:
        try:
            report['desktop_checks'] = desktop_state(expected)
            if all(report['desktop_checks'].values()):
                break
        except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as error:
            last_error = str(error)
        time.sleep(2)
    if not report['desktop_checks'] or not all(report['desktop_checks'].values()):
        errors.append(last_error or 'The requested desktop did not become ready')
    report['managed_runtime']={'passed':False}
    try:
        display=None
        if expected=='wayland':
            pid=int(subprocess.check_output(['pgrep','-u','live','-x','plasmashell'],text=True,timeout=5).split()[0])
            environment=dict(item.split(b'=',1) for item in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in item)
            display=environment.get(b'WAYLAND_DISPLAY',b'').decode()
            if not display or '/' in display:
                raise ValueError('The live managed check has no valid Wayland display')
        arguments=['runuser','-u','live','--','env','LANG=C.UTF-8','LC_ALL=C.UTF-8',
            'XDG_SESSION_TYPE='+('wayland' if display else 'tty')]
        if display:
            arguments.append('WAYLAND_DISPLAY='+display)
        arguments+=['/usr/bin/invariant-runtime','check','--image']
        result=subprocess.run(arguments,capture_output=True,text=True,timeout=120)
        managed=json.loads(result.stdout) if result.returncode==0 else {'passed':False}
        if (result.returncode!=0 or managed.get('passed') is not True or managed.get('image_verified') is not True
                or managed.get('scope_empty_after_exit') is not True or managed.get('native_wayland') is not (expected=='wayland')):
            raise ValueError('The bundled managed programming check failed: '+(result.stderr or result.stdout)[-3000:])
        report['managed_runtime']=managed
    except (OSError,ValueError,subprocess.SubprocessError) as error:
        errors.append(str(error))
    report['errors'] = errors
    report['passed'] = (report['native_high'] and report['native_low']
                        and bool(report['desktop_checks']) and all(report['desktop_checks'].values())
                        and report['managed_runtime'].get('passed') is True)
    destination = Path('/run/invariant/live-check.json')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + '\n')
    message = ('INVARIANT_LIVE_CHECK_PASS ' if report['passed'] else 'INVARIANT_LIVE_CHECK_FAIL ') + json.dumps(report) + '\n'
    print(message, flush=True)
    try:
        descriptor = os.open('/dev/ttyS0', os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            os.write(descriptor, message.encode())
        finally:
            os.close(descriptor)
    except OSError:
        pass
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
