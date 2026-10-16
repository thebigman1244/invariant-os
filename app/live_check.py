#!/usr/bin/env python3
"""Live VM readiness evidence, reported to the journal and a test serial port."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time


def main():
    report = {'native_high': False, 'native_low': False, 'plasma_login': False, 'x11_session': False}
    errors = []
    examples = Path('/usr/share/invariant/examples')
    for name, key, expected in [('hello.iv', 'native_high', 'Hello from Invariant OS\n42\n'),
                                ('hello.ivl', 'native_low', 'Hello from Invariant Low\n')]:
        try:
            result = subprocess.run(['runuser', '-u', 'live', '--', 'ivc', 'run', str(examples / name)],
                                    capture_output=True, text=True, timeout=20)
            report[key] = result.returncode == 0 and result.stdout == expected
            if not report[key]:
                errors.append(f'{name}: {result.stderr or result.stdout}')
        except (OSError, subprocess.TimeoutExpired) as error:
            errors.append(str(error))
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        result = subprocess.run(['pgrep', '-u', 'live', '-x', 'plasmashell'], capture_output=True, timeout=5)
        if result.returncode == 0:
            report['plasma_login'] = True
        window_manager = subprocess.run(['pgrep', '-u', 'live', '-x', 'kwin_x11'], capture_output=True, timeout=5)
        report['x11_session'] = window_manager.returncode == 0
        if report['plasma_login'] and report['x11_session']:
            break
        time.sleep(2)
    report['errors'] = errors
    report['passed'] = all(report[key] for key in ('native_high', 'native_low', 'plasma_login', 'x11_session'))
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
