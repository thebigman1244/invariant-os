#!/usr/bin/env python3
"""Boot the actual ISO in diskless BIOS/UEFI QEMU guests and collect evidence."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import secrets
import shutil
import socket
import subprocess
import tempfile
import time


LIVE_ENTRIES = {'wayland': ('wayland', 0), 'x11': ('x11', 1), 'x11-failsafe': ('x11', 2)}
FAILSAFE_FLAGS = frozenset(('memtest', 'noapic', 'noapm', 'nodma', 'nomce', 'nosmp', 'nosplash', 'vga=788'))

def readiness_signal(contents: str) -> bool | None:
    """A serial prefix triggers file readback; only the root-owned file can pass.

    BIOS serial output can duplicate/drop bytes inside JSON. Waiting for that
    damaged JSON to decode prevents the existing checksum-framed readback.
    """
    matches=list(re.finditer(r'INVARIANT_LIVE_CHECK_(PASS|FAIL) (?=\{)',contents))
    return matches[-1][1]=='PASS' if matches else None


def raw_readiness_record(contents: str) -> tuple[bool, dict] | None:
    # A serial login prompt may precede the marker without a newline. Readiness
    # can also be observed while the final serial write is still incomplete.
    matches = list(re.finditer(r'INVARIANT_LIVE_CHECK_(PASS|FAIL) (\{[^\r\n]*\})', contents))
    for match in reversed(matches):
        try:
            report = json.loads(match[2])
        except json.JSONDecodeError:
            continue
        return match[1] == 'PASS', report
    return None


def readiness_record(contents: str) -> tuple[bool, dict] | None:
    record = raw_readiness_record(contents)
    return (record[0] and record[1].get('passed') is True, record[1]) if record else None


def file_readiness_record(contents: bytes, nonce: str) -> dict | None:
    pattern = rb'(?:^|[\r\n])INVARIANT_READINESS_CHUNK ' + nonce.encode() + rb' ([0-9]{1,3}) ([0-9]{1,3}) ([0-9a-f]{64}) ([A-Za-z0-9+/=]+)[\r\n]'
    groups = {}
    for match in re.finditer(pattern, contents):
        try:
            index, count = int(match[1]), int(match[2])
            data = base64.b64decode(match[4], validate=True)
            if not 0 <= index < count <= 683 or not 1 <= len(data) <= 48:
                continue
            pieces = groups.setdefault((count, match[3]), {})
            pieces[index] = data
            if len(pieces) == count:
                combined = b''.join(pieces[i] for i in range(count))
                if len(combined) > 32768 or hashlib.sha256(combined).hexdigest().encode() != match[3]:
                    continue
                report = json.loads(combined)
                if isinstance(report, dict):
                    return report
        except (ValueError, UnicodeError):
            continue
    return None


def ready_report(report: dict, session: str, require_managed_runtime: bool = False) -> bool:
    if session not in LIVE_ENTRIES:
        return False
    backend=LIVE_ENTRIES[session][0]
    command=report.get('boot_command_line')
    options=set(command.split()) if isinstance(command,str) else set()
    if session=='x11-failsafe':
        if not FAILSAFE_FLAGS <= options or 'invariant.session=x11' not in options:
            return False
    elif {'noapic','nosmp'} & options:
        return False
    desktop = report.get('desktop_checks', {})
    managed=report.get('managed_runtime',{})
    return (report.get('passed') is True and report.get('native_high') is True
            and report.get('native_low') is True and report.get('session_requested') == backend
            and report.get('errors') == [] and isinstance(desktop, dict)
            and all(desktop.get(key) is True for key in ('plasma_login', 'compositor',
                'splash_finished', 'session_environment', 'display_socket', 'login_session'))
            and (not require_managed_runtime or (isinstance(managed,dict)
                and managed.get('passed') is True and managed.get('image_verified') is True
                and managed.get('scope_empty_after_exit') is True
                and managed.get('native_wayland') is (backend=='wayland'))))


def guest_readiness_file(channel: socket.socket, destination: Path) -> dict | None:
    """Read the root-owned report plus actual kernel options; reject serial damage."""
    nonce = secrets.token_hex(16)
    script = '''import base64,hashlib,json,os,stat,time
fd=os.open('/run/invariant/live-check.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
try:
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_size>32768:
        raise RuntimeError('The live readiness file is not trusted')
    data=os.read(fd,32769)
finally: os.close(fd)
# This extra evidence comes from the running kernel, not the stored readiness
# file or the boot menu text. It also works with already-built older images.
report=json.loads(data)
with open('/proc/cmdline',encoding='utf-8') as stream:
    command=stream.read(4097)
if len(command)>4096: raise RuntimeError('Unexpected kernel command line size')
report['boot_command_line']=command.strip()
data=json.dumps(report,separators=(',',':')).encode()
if len(data)>32768: raise RuntimeError('The augmented live report is too large')
chunks=[data[i:i+48] for i in range(0,len(data),48)]
for index,chunk in enumerate(chunks):
    message='\\nINVARIANT_READINESS_CHUNK __NONCE__ '+str(index)+' '+str(len(chunks))+' '+hashlib.sha256(data).hexdigest()+' '+base64.b64encode(chunk).decode()+'\\n'
    wire=message.encode()
    while wire: wire=wire[os.write(1,wire):]
    time.sleep(.05)
'''.replace('__NONCE__', nonce)
    payload = base64.b64encode(script.encode()).decode()
    command = f"python3 -u -c \"import base64;exec(base64.b64decode('{payload}'))\"\n".encode()
    transcript = bytearray()
    try:
        for _ in range(3):
            channel.sendall(command)
            deadline = time.monotonic()+10
            while time.monotonic() < deadline:
                if not select.select([channel], [], [], 1)[0]:
                    continue
                data = channel.recv(65536)
                if not data:
                    return None
                transcript.extend(data)
                report = file_readiness_record(bytes(transcript), nonce)
                if report is not None:
                    return report
    except OSError as error:
        transcript.extend(f'\nReadiness transfer failed: {error}\n'.encode())
    finally:
        destination.write_bytes(transcript)
    return None


def framebuffer_ready(path: Path) -> bool:
    """Reject black, cursor-only and small-logo startup frames; review still needed."""
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    header = re.match(rb'P6\s+(\d+)\s+(\d+)\s+255(?:\r\n|[ \t\n])', raw)
    if header is None:
        return False
    pixels = int(header[1]) * int(header[2])
    data = raw[header.end():]
    if not pixels or len(data) != pixels * 3:
        return False
    visible = sum(1 for i in range(0, len(data), 3)
                  if data[i] > 12 or data[i+1] > 12 or data[i+2] > 12)
    # A usable desktop/application window covers substantially more than a
    # startup logo. The old 0.5% threshold incorrectly accepted KDE's splash.
    return visible * 100 >= pixels * 15


def terminal_record(contents: bytes) -> bool | None:
    # Bash disables bracketed paste with CSI + CR immediately before a child
    # writes. That leaves a real output marker after CR rather than LF.
    clean = re.sub(rb'\x1b\[[0-?]*[ -/]*[@-~]', b'', contents)
    clean = re.sub(rb'\r\n?', b'\n', clean)
    matches = list(re.finditer(rb'(?m)^(?:[^\n]*[#$] )?INVARIANT_TERMINAL_NATIVE_(PASS|FAIL)$', clean))
    return matches[-1][1] == b'PASS' if matches else None


def guest_diagnostics(channel: socket.socket, destination: Path) -> bool:
    """Read logs from the disposable live account after measuring the desktop."""
    transcript = bytearray()

    def receive_until(pattern: bytes, seconds: int) -> bool:
        received = bytearray()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not select.select([channel], [], [], 1)[0]:
                continue
            data = channel.recv(65536)
            if not data:
                break
            transcript.extend(data)
            received.extend(data)
            if re.search(pattern, received):
                return True
        return False

    try:
        channel.sendall(b'\n')
        if not receive_until(rb'login: *$', 15):
            return False
        channel.sendall(b'live\n')
        if not receive_until(rb'Password: *$', 15):
            return False
        # Debian live's public default password, in a fresh diskless test VM.
        channel.sendall(b'live\n')
        if not receive_until(rb'[$#] *$', 20):
            return False
        command = (
            "printf '\\nINVARIANT_DIAGNOSTICS_BEGIN\\n'; id; "
            "loginctl list-sessions; ps -u live -o pid,stat,args; "
            "ls -l /home/live/.config/invariant; "
            "cat /home/live/.config/invariant/desktop-preset.applied 2>/dev/null; "
            "sudo -n journalctl -b --no-pager _UID=$(id -u) -n 400; "
            "sudo -n journalctl -b --no-pager -u sddm -n 80; "
            "cat /etc/sddm.conf /etc/sddm.conf.d/*.conf 2>/dev/null; "
            "tail -n 160 /home/live/.xsession-errors "
            "/home/live/.local/share/sddm/xorg-session.log 2>/dev/null; "
            "dpkg-query -W 'qml6-module-*'; "
            "printf '\\nINVARIANT_DIAGNOSTICS_END\\n'\n"
        )
        channel.sendall(command.encode())
        return receive_until(rb'\r?\nINVARIANT_DIAGNOSTICS_END\r?\n', 90)
    except (OSError, TimeoutError) as error:
        transcript.extend(f'\nDiagnostic console error: {error}\n'.encode())
        return False
    finally:
        destination.write_bytes(transcript)


def terminal_probe(session: str) -> str:
    if session not in ('wayland', 'x11'):
        raise ValueError('Unsupported desktop session')
    return '''
import os, subprocess, sys, time
from pathlib import Path
pid = subprocess.check_output(['pgrep', '-u', 'live', '-x', 'plasmashell'], text=True).split()[0]
for entry in open('/proc/'+pid+'/environ', 'rb').read().split(b'\\0'):
    key, separator, value = entry.partition(b'=')
    if separator and key.decode() in ('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR', 'XDG_CURRENT_DESKTOP', 'XDG_SESSION_TYPE'):
        os.environ[key.decode()] = value.decode()
expected_session = __EXPECTED_SESSION__
if os.environ.get('XDG_SESSION_TYPE') != expected_session:
    raise RuntimeError('The desktop session does not match the boot entry')
os.environ['QT_QPA_PLATFORM'] = 'wayland' if expected_session == 'wayland' else 'xcb'
sys.path.insert(0, '/usr/lib/invariant')
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication
from terminal import Terminal
app = QApplication([])
app.setApplicationName('Invariant Terminal')
app.setDesktopFileName('invariant-terminal')
if app.platformName() != os.environ['QT_QPA_PLATFORM']:
    raise RuntimeError('Qt did not use the required native display backend')
command = 'ivc run /usr/share/invariant/examples/hello.iv && ivc run /usr/share/invariant/examples/hello.ivl; sleep 60'
window = Terminal(command=['/bin/sh', '-c', command])
window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
window.show()
deadline = time.monotonic()+60
timer = QTimer()
reported = False
done = Path('/tmp/invariant-terminal-check.done')
def check():
    global reported
    if done.exists():
        timer.stop()
        window.close()
        return
    text = '\\n'.join(window.tabs.currentWidget().screen.display)
    exposed = window.windowHandle() is not None and window.windowHandle().isExposed()
    if not reported and exposed and 'Hello from Invariant OS' in text and '42' in text and 'Hello from Invariant Low' in text:
        reported = True
        print('\\nINVARIANT_TERMINAL_NATIVE_PASS', flush=True)
        QTimer.singleShot(180000, window.close)
    elif not reported and time.monotonic() > deadline:
        timer.stop()
        print('\\nINVARIANT_TERMINAL_NATIVE_FAIL', flush=True)
        window.close()
timer.timeout.connect(check)
timer.start(200)
app.exec()
'''.replace('__EXPECTED_SESSION__', repr(session))


def guest_terminal_check(channel: socket.socket, destination: Path, session: str) -> bool:
    """Run both native examples inside the actual terminal on the live display."""
    script = terminal_probe(session)
    payload = base64.b64encode(script.encode()).decode()
    command = f"python3 -u -c \"import base64; exec(base64.b64decode('{payload}'))\" &\n"
    transcript = bytearray()
    try:
        channel.sendall(command.encode())
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if not select.select([channel], [], [], 1)[0]:
                continue
            data = channel.recv(65536)
            if not data:
                break
            transcript.extend(data)
            record = terminal_record(bytes(transcript))
            if record is not None:
                return record
    except OSError as error:
        transcript.extend(f'\nTerminal console error: {error}\n'.encode())
    finally:
        destination.write_bytes(transcript)
    return False


def boot(iso: Path, firmware: str, output: Path, timeout: int, session: str = 'wayland',
         require_managed_runtime: bool = False) -> dict:
    if session not in LIVE_ENTRIES:
        raise ValueError('Unsupported desktop session')
    backend,entry_index=LIVE_ENTRIES[session]
    serial = output / f'{firmware}-serial.log'
    emulator_log = output / f'{firmware}-qemu.log'
    with tempfile.TemporaryDirectory(prefix='invariant-qemu-') as temporary:
        scratch = Path(temporary)
        monitor = scratch / 'monitor.sock'
        console = scratch / 'serial.sock'
        accelerated = platform.machine().lower() in ('x86_64', 'amd64') and os.access('/dev/kvm', os.R_OK | os.W_OK)
        command = ['qemu-system-x86_64', '-machine', 'q35', '-accel', 'kvm' if accelerated else 'tcg',
                   '-cpu', 'host' if accelerated else 'Nehalem', '-m', '4096', '-smp', '2',
                   '-cdrom', str(iso), '-boot', 'order=d', '-display', 'none',
                   '-vga', 'virtio' if session == 'wayland' else 'std',
                   '-chardev', f'socket,id=console,path={console},server=on,wait=off,logfile={serial}',
                   '-serial', 'chardev:console', '-monitor', f'unix:{monitor},server=on,wait=off',
                   '-nic', 'none', '-no-reboot']
        if firmware == 'uefi':
            code = Path('/usr/share/OVMF/OVMF_CODE_4M.fd')
            variables = Path('/usr/share/OVMF/OVMF_VARS_4M.fd')
            if not code.is_file() or not variables.is_file():
                raise RuntimeError('Install ovmf with OVMF_CODE_4M.fd and OVMF_VARS_4M.fd')
            shutil.copyfile(variables, scratch / 'vars.fd')
            command += ['-drive', f'if=pflash,format=raw,readonly=on,file={code}',
                        '-drive', f'if=pflash,format=raw,file={scratch / "vars.fd"}']
        result = {'firmware': firmware, 'acceleration': 'kvm' if accelerated else 'tcg',
                  'cpu_model': 'host' if accelerated else 'Nehalem',
                  'session_requested': backend, 'entry_requested':session,
                  'passed': False, 'physical_disks_attached': False, 'secure_boot_tested': False}
        start = time.monotonic()
        with emulator_log.open('wb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            connection = None
            channel = None
            logged_in = False
            try:
                next_key = start + 20
                entry_selected = False
                while time.monotonic() - start < timeout:
                    if channel is None and console.exists():
                        channel = socket.socket(socket.AF_UNIX)
                        channel.settimeout(1)
                        channel.connect(str(console))
                    if channel and select.select([channel], [], [], 0)[0]:
                        channel.recv(65536)
                    if connection is None and monitor.exists():
                        connection = socket.socket(socket.AF_UNIX)
                        connection.settimeout(1)
                        connection.connect(str(monitor))
                    if connection and time.monotonic() >= next_key and time.monotonic() - start < 80:
                        if not entry_selected:
                            for _ in range(entry_index):
                                connection.sendall(b'sendkey down\n')
                                time.sleep(.3)
                        connection.sendall(b'sendkey ret\n')
                        entry_selected = True
                        next_key += 20
                    contents = serial.read_text(errors='replace') if serial.exists() else ''
                    signal=readiness_signal(contents)
                    if signal is not None:
                        result['serial_signal_seen']=True
                        result['serial_marker_passed']=signal
                        record=raw_readiness_record(contents)
                        result['serial_json_damaged']=record is None
                        if record is not None:
                            result['serial_guest']=record[1]
                        break
                    if process.poll() is not None:
                        result['error'] = f'QEMU exited early: {process.returncode}'
                        break
                    time.sleep(1)
                else:
                    result['error'] = f'No readiness marker within {timeout} seconds'
                if channel and process.poll() is None and result.get('serial_signal_seen'):
                    logged_in = guest_diagnostics(channel, output / f'{firmware}-guest-diagnostics.log')
                    stored = guest_readiness_file(channel, output / f'{firmware}-readiness-file.log') if logged_in else None
                    result['readiness_file_verified'] = stored is not None
                    if stored is not None:
                        result['guest'] = stored
                    result['passed'] = (stored is not None and ready_report(stored, session,require_managed_runtime))
                    if not result['passed']:
                        result['error'] = 'The stored live readiness result did not verify the requested session'
                if result['passed']:
                    # plasmashell starts before its QML desktop has painted.
                    # Let the guest readiness service exit and the session settle.
                    settle_end = min(time.monotonic() + 180, start + timeout)
                    next_capture = time.monotonic() + 45
                    while time.monotonic() < settle_end and process.poll() is None:
                        if channel and select.select([channel], [], [], 0)[0]:
                            channel.recv(65536)
                        if connection and time.monotonic() >= next_capture:
                            capture = output / (firmware + '-desktop.ppm')
                            connection.sendall(f'screendump {capture}\n'.encode())
                            time.sleep(0.3)
                            if framebuffer_ready(capture):
                                break
                            next_capture = time.monotonic() + 10
                        time.sleep(1)
                    if process.poll() is not None:
                        result['passed'] = False
                        result['error'] = 'QEMU exited during desktop settling'
                if connection and process.poll() is None:
                    capture = output / (firmware + '-desktop.ppm')
                    connection.sendall(f'screendump {capture}\n'.encode())
                    time.sleep(0.3)
                    if result['passed']:
                        result['framebuffer_nonblank'] = framebuffer_ready(capture)
                        if not result['framebuffer_nonblank']:
                            result['passed'] = False
                            result['error'] = 'Live-user checks passed but the framebuffer is still blank'
                if channel and process.poll() is None and 'guest' in result:
                    if result['passed']:
                        result['terminal_native_examples'] = logged_in and guest_terminal_check(
                            channel, output / f'{firmware}-terminal.log', backend)
                        if connection and result['terminal_native_examples']:
                            time.sleep(3)  # Let the final PTY output paint before capture.
                            capture = output / f'{firmware}-terminal.ppm'
                            connection.sendall(f'screendump {capture}\n'.encode())
                            time.sleep(0.3)
                            result['terminal_framebuffer_nonblank'] = framebuffer_ready(capture)
                            # Acknowledge the capture before closing the test
                            # window, then preserve a later normal-session view.
                            channel.sendall(b'touch /tmp/invariant-terminal-check.done\n')
                            time.sleep(30)
                            connection.sendall(f'screendump {output / (firmware + "-session.ppm")}\n'.encode())
                            time.sleep(0.3)
                        if not result['terminal_native_examples'] or not result.get('terminal_framebuffer_nonblank'):
                            result['passed'] = False
                            result['error'] = 'Live desktop passed but the terminal/native-example exercise failed'
            finally:
                if channel:
                    channel.close()
                if connection:
                    connection.close()
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
        result['seconds'] = round(time.monotonic() - start, 1)
        (output / f'{firmware}-result.json').write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps(result), flush=True)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('iso', type=Path)
    parser.add_argument('--firmware', choices=('bios', 'uefi', 'all'), default='all')
    parser.add_argument('--session', choices=tuple(LIVE_ENTRIES), default='wayland')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('--require-managed-runtime',action='store_true')
    args = parser.parse_args()
    if not args.iso.is_file() or shutil.which('qemu-system-x86_64') is None:
        parser.error('an existing ISO and qemu-system-x86_64 are required')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    firmwares = ('bios', 'uefi') if args.firmware == 'all' else (args.firmware,)
    results = [boot(args.iso.resolve(), firmware, output, args.timeout, args.session,
                    args.require_managed_runtime) for firmware in firmwares]
    (output / 'boot-results.json').write_text(json.dumps(results, indent=2) + '\n')
    return 0 if all(result['passed'] for result in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
