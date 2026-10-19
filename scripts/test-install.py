#!/usr/bin/env python3
"""Install the unchanged candidate ISO onto one NEW disposable QEMU disk.

This harness never accepts a disk device or an existing output directory. The
unattended answers are generated here, outside the distributable ISO. QEMU runs
unprivileged with a file-backed disk; the test account has a public VM-only password.
"""
from __future__ import annotations

import argparse
import base64
from functools import partial
import hashlib
import inspect
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import socket
import subprocess
import threading
import time
import zlib

USER = 'invariant'
PASSWORD = 'invariant-vm'
SERIAL = 'INVARIANT_VM_TARGET'
QEMU_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
DESKTOP_LINE = re.compile(rb'(?:^|[\r\n])INVARIANT_DESKTOP_RESULT (\{[^\r\n]*\})[\r\n]')
EMBEDDED_LINE = re.compile(rb'(?:^|[\r\n])INVARIANT_EMBEDDED_RUNTIME_RESULT (\{[^\r\n]*\})[\r\n]')


def preseed(port: int) -> str:
    # Fail closed before partman: QEMU's single, exactly 32 GiB test disk only.
    guard = ("test \"$(cat /sys/block/vda/serial)\" = INVARIANT_VM_TARGET && "
             "test \"$(cat /sys/block/vda/size)\" = 67108864 && "
             "test \"$(list-devices disk)\" = /dev/vda")
    return f'''# VM TEST ONLY. Not included in the OS ISO.
d-i debian-installer/locale string en_US.UTF-8
d-i keyboard-configuration/xkb-keymap select us
d-i netcfg/choose_interface select auto
d-i netcfg/get_hostname string invariant-vm
d-i netcfg/get_domain string local
d-i netcfg/hostname string invariant-vm
d-i mirror/country string manual
d-i mirror/http/hostname string deb.debian.org
d-i mirror/http/directory string /debian
d-i mirror/http/proxy string
d-i mirror/suite string trixie
d-i passwd/root-login boolean false
d-i passwd/user-fullname string Invariant VM
d-i passwd/username string {USER}
d-i passwd/user-password password {PASSWORD}
d-i passwd/user-password-again password {PASSWORD}
d-i clock-setup/utc boolean true
d-i time/zone string America/Los_Angeles
d-i clock-setup/ntp boolean false
d-i preseed/early_command string (while sleep 30; do tail -n 8 /var/log/syslog > /dev/ttyS0; done) >/dev/null 2>&1 &
d-i partman/early_command string {guard} || {{ echo VM_DISK_GUARD_FAILED > /dev/ttyS0; poweroff -f; }}
d-i partman-auto/disk string /dev/vda
d-i partman-auto/method string regular
d-i partman-partitioning/choose_label select gpt
d-i partman-partitioning/default_label string gpt
d-i partman-auto/choose_recipe select atomic
d-i partman-partitioning/confirm_write_new_label boolean true
d-i partman/choose_partition select finish
d-i partman/confirm boolean true
d-i partman/confirm_nooverwrite boolean true
d-i apt-setup/use_mirror boolean true
d-i apt-setup/disable-cdrom-entries boolean true
d-i apt-setup/non-free-firmware boolean true
d-i apt-setup/contrib boolean true
d-i apt-setup/non-free boolean true
d-i pkgsel/run_tasksel boolean false
d-i pkgsel/upgrade select none
popularity-contest popularity-contest/participate boolean false
d-i grub-installer/only_debian boolean true
d-i grub-installer/bootdev string /dev/vda
d-i grub-installer/force-efi-extra-removable boolean true
d-i debian-installer/add-kernel-opts string console=tty0 console=ttyS0,115200n8
d-i preseed/late_command string in-target systemctl enable serial-getty@ttyS0.service; mkdir -p /target/var/lib/invariant; echo VM_INSTALL_COMPLETED > /target/var/lib/invariant/vm-install-test; cp /var/log/syslog /target/var/log/installer-test.log; echo INVARIANT_INSTALL_COMPLETED > /dev/ttyS0
d-i finish-install/reboot_in_progress note
d-i cdrom-detect/eject boolean false
d-i debian-installer/exit/poweroff boolean true
'''


def receive(channel: socket.socket, pattern: bytes, timeout: int, transcript: bytearray) -> bytes:
    data = bytearray()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not select.select([channel], [], [], 1)[0]:
            continue
        chunk = channel.recv(65536)
        if not chunk:
            break
        data.extend(chunk)
        transcript.extend(chunk)
        if re.search(pattern, data):
            return bytes(data)
    raise TimeoutError(f'Guest did not produce {pattern!r}; last output: {data[-700:]!r}')


def connect(path: Path, process: subprocess.Popen, timeout: int = 30) -> socket.socket:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if process.poll() is not None:
            raise RuntimeError(f'QEMU exited: {process.returncode}')
        if path.exists():
            channel = socket.socket(socket.AF_UNIX)
            channel.settimeout(10)
            channel.connect(str(path))
            return channel
        time.sleep(.25)
    raise TimeoutError(f'No QEMU socket {path}')


def monitor_command(channel: socket.socket, command: str) -> None:
    channel.sendall((command + '\n').encode())
    time.sleep(.2)
    while select.select([channel], [], [], 0)[0]:
        if not channel.recv(65536):
            break


def wait_for_shutdown(channel: socket.socket, process: subprocess.Popen,
                      transcript: bytearray, timeout: int = 180) -> None:
    # QEMU's socket serial backend can block the guest when its output is not
    # consumed. Keep draining it while systemd and the kernel power down.
    deadline = time.monotonic() + timeout
    while process.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Installed guest did not shut down cleanly')
        if select.select([channel], [], [], min(1, remaining))[0]:
            chunk = channel.recv(65536)
            if chunk:
                transcript.extend(chunk)
            else:
                process.wait(timeout=max(.1, deadline-time.monotonic()))
    while select.select([channel], [], [], 0)[0]:
        chunk = channel.recv(65536)
        if not chunk:
            break
        transcript.extend(chunk)
    if process.returncode != 0:
        raise RuntimeError(f'Installed guest QEMU exited: {process.returncode}')


RESULT_LINE = rb'\r?\nINVARIANT_INSTALLED_RESULT (\{[^\r\n]*\})\r?\n'
SECURITY_LINE = rb'\r?\nINVARIANT_SECURITY_RESULT (\{[^\r\n]*\})\r?\n'


def installed_record(contents: bytes, pattern: bytes = RESULT_LINE) -> dict | None:
    # Wait for LF: the first nested object's closing brace can arrive in an
    # earlier serial packet than the rest of the JSON record.
    for match in reversed(list(re.finditer(pattern, contents))):
        try:
            report = json.loads(match[1])
        except json.JSONDecodeError:
            continue
        if isinstance(report, dict) and isinstance(report.get('checks'), dict):
            return report
    return None


def valid_apt_repositories(sources, identifiers: str) -> bool:
    suites = {suite for uri, suite in sources if uri.startswith(('http://', 'https://'))}
    return {'trixie', 'trixie-updates', 'trixie-security'} <= suites and 'Packages' in identifiers.splitlines()


def package_status_delta(before,after):
    """Describe package-record changes; diagnostic only, never launch authority."""
    def parse(data):
        records={}
        for paragraph in data.decode('utf-8').split('\n\n'):
            fields={}
            current=None
            for line in paragraph.splitlines():
                if line.startswith((' ','\t')):
                    if current is None: raise ValueError('Unexpected package field continuation')
                    fields[current]+='\n'+line
                elif line:
                    current,separator,value=line.partition(':')
                    if not separator or current in fields: raise ValueError('Invalid package field')
                    fields[current]=value.removeprefix(' ')
            if 'Package' in fields:
                key=(fields['Package'],fields.get('Architecture',''))
                if key in records: raise ValueError('Duplicate package record')
                records[key]=fields
        return records
    old,new=parse(before),parse(after)
    changes=[]
    for key in sorted(old.keys()|new.keys()):
        first,second=old.get(key,{}),new.get(key,{})
        if first!=second:
            changes.append({'package':key[0],'architecture':key[1],
                'before_version':first.get('Version'),'after_version':second.get('Version'),
                'changed_fields':sorted(name for name in first.keys()|second.keys() if first.get(name)!=second.get(name))})
    return {'changed_package_count':len(changes),'changed_packages':changes[:64],
        'partial':len(changes)>64,'bytes_changed_without_field_change':not changes and before!=after}


def runtime_status_diagnostic():
    """Read the image's original status snapshot after a refused first launch."""
    import hashlib,json,re,sys
    try:
        sys.path.insert(0,'/usr/lib/invariant')
        from managed_runtime import _read_root,_unique,REGISTRY,STORE,STATUS
        record=json.loads(_read_root(REGISTRY,2*1024*1024),object_pairs_hook=_unique)
        generation=record.get('generation','')
        expected=record.get('host_status_sha256','')
        if (not isinstance(generation,str) or not re.fullmatch('[0-9a-f]{32}',generation)
                or not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected)):
            raise ValueError('Invalid diagnostic registration')
        original=_read_root(STORE/'generations'/generation/'host-status',32*1024*1024)
        actual=_read_root(STATUS,32*1024*1024)
        if hashlib.sha256(original).hexdigest()!=expected:
            raise ValueError('The original diagnostic status does not match its registration')
        return {'registered_status_sha256':expected,'actual_status_sha256':hashlib.sha256(actual).hexdigest(),
            **package_status_delta(original,actual)}
    except (OSError,ValueError,ImportError,AttributeError) as error:
        return {'diagnostic_error':str(error)}


EMBEDDED_CHECK_SCRIPT = inspect.getsource(package_status_delta)+inspect.getsource(runtime_status_diagnostic)+r'''
import json,os,subprocess,time
from pathlib import Path
checks={'ordinary_user':os.getuid()!=0,
    'disposable_vm':Path('/sys/block/vda/serial').read_text().strip()=='INVARIANT_VM_TARGET'
        and Path('/sys/block/vda/size').read_text().strip()=='67108864',
    'disk_boot':'boot=live' not in Path('/proc/cmdline').read_text()}
report={'passed':False,'checks':checks}
try:
    deadline=time.monotonic()+5
    while True:
        interfaces=[path for path in Path('/sys/class/net').iterdir() if path.name!='lo']
        states=[]
        for path in interfaces:
            try: down=(path/'carrier').read_text().strip()=='0'
            except OSError: down=(path/'operstate').read_text().strip() in ('down','lowerlayerdown','notpresent')
            states.append(down)
        if (bool(states) and all(states)) or time.monotonic()>=deadline: break
        time.sleep(.05)
    checks['network_link_down']=bool(states) and all(states)
    if all(checks.values()):
        result=subprocess.run(['/usr/bin/invariant-runtime','check','--image'],
            env=dict(os.environ,QT_QPA_PLATFORM='offscreen',XDG_SESSION_TYPE='tty'),
            capture_output=True,text=True,timeout=120)
        report['returncode']=result.returncode
        report['stderr']=result.stderr[-4000:]
        if result.returncode!=0: report['stdout']=result.stdout[-4000:]
        runtime=json.loads(result.stdout) if result.returncode==0 else {}
        report['runtime']=runtime
        checks['bundled_runtime_works']=(result.returncode==0 and runtime.get('passed') is True
            and runtime.get('image_verified') is True and runtime.get('scope_empty_after_exit') is True)
        if not checks['bundled_runtime_works']: report['status_diagnostic']=runtime_status_diagnostic()
    else: checks['bundled_runtime_works']=False
    report['passed']=all(checks.values())
except (OSError,ValueError,subprocess.SubprocessError) as error:
    report['error']=f'{type(error).__name__}: {error}'
print('\nINVARIANT_EMBEDDED_RUNTIME_RESULT '+json.dumps(report),flush=True)
'''


CHECK_SCRIPT = inspect.getsource(valid_apt_repositories) + r'''
import json, os, shutil, subprocess, tempfile
from pathlib import Path
checks = {}
def run(command, **kwargs):
    return subprocess.run(command, text=True, capture_output=True, timeout=kwargs.pop('timeout',180), **kwargs)
checks['ordinary_user'] = os.getuid() != 0 and os.environ.get('USER') == 'invariant'
cmdline = Path('/proc/cmdline').read_text()
root = run(['findmnt', '-no', 'SOURCE,FSTYPE', '/']).stdout.strip()
checks['disk_root'] = '/dev/vda' in root and 'ext4' in root and 'boot=live' not in cmdline
checks['installation_marker'] = Path('/var/lib/invariant/vm-install-test').read_text().strip() == 'VM_INSTALL_COMPLETED'
checks['live_account_removed'] = run(['getent', 'passwd', 'live']).returncode != 0
checks['no_live_autologin'] = not Path('/run/invariant/sddm-live.conf').exists()
checks['sudo_password'] = run(['sudo', '-S', '-k', '-p', '', 'true'], input='invariant-vm\n').returncode == 0
checks['native_high'] = run(['ivc', 'run', '/usr/share/invariant/examples/hello.iv']).stdout == 'Hello from Invariant OS\n42\n'
checks['native_low'] = run(['ivc', 'run', '/usr/share/invariant/examples/hello.ivl']).stdout == 'Hello from Invariant Low\n'
tools = ['gcc', 'g++', 'clang', 'gdb', 'make', 'cmake', 'ninja', 'python3', 'rustc', 'cargo', 'node', 'npm', 'git', 'rg', 'strace', 'invariant-terminal', 'xdg-open', 'xdg-mime', 'xdg-settings']
checks['development_tools'] = all(shutil.which(tool) for tool in tools)
checks['terminal_smoke'] = run(['invariant-terminal','--smoke-test'], env=dict(os.environ,QT_QPA_PLATFORM='offscreen')).returncode == 0
with tempfile.TemporaryDirectory() as temporary:
    path = Path(temporary)
    (path/'hello.c').write_text('#include <stdio.h>\nint main(void){puts("installed C works");}\n')
    compiled = run(['gcc', str(path/'hello.c'), '-o', str(path/'hello')])
    checks['c_compiler'] = compiled.returncode == 0 and run([str(path/'hello')]).stdout == 'installed C works\n'
    checks['python_venv'] = run(['python3', '-m', 'venv', str(path/'venv')]).returncode == 0
update = run(['sudo', '-S', '-p', '', 'apt-get', 'update', '-o', 'APT::Update::Error-Mode=any'], input='invariant-vm\n', timeout=600)
checks['apt_update'] = update.returncode == 0
import apt_pkg
apt_pkg.init()
sources = apt_pkg.SourceList()
sources.read_main_list()
network_sources = [(entry.uri,entry.dist) for entry in sources.list]
indices = run(['apt-get','indextargets','--format','$(IDENTIFIER)']).stdout
checks['apt_repositories'] = valid_apt_repositories(network_sources, indices)
checks['uefi'] = Path('/sys/firmware/efi').is_dir()
checks['gpt'] = run(['lsblk', '-dno', 'PTTYPE', '/dev/vda']).stdout.strip() == 'gpt'
report = {'checks': checks, 'root': root, 'cmdline': cmdline, 'apt_sources': network_sources, 'apt_output': update.stdout[-3000:] + update.stderr[-3000:]}
report['passed'] = all(checks.values())
print('\nINVARIANT_INSTALLED_RESULT ' + json.dumps(report), flush=True)
'''


SECURITY_BOOTSTRAP = r'''
import json, os, subprocess
from pathlib import Path
setup = subprocess.run(['sudo','-S','-p','','sh','-c',
    'mkdir -p /mnt/invariant-tests && mount -t 9p -o trans=virtio,ro,version=9p2000.L invariant_tests /mnt/invariant-tests'],
    input='invariant-vm\n',text=True,capture_output=True,timeout=60)
if setup.returncode != 0:
    print('\nINVARIANT_SECURITY_RESULT '+json.dumps({'checks':{'source_mount':False},'passed':False,
        'error':setup.stdout+setup.stderr}),flush=True)
else:
    os.execv('/usr/bin/python3',['python3','-u','/mnt/invariant-tests/guest-security-check.py'])
'''

DESKTOP_BOOTSTRAP = r'''
import os
os.execv('/usr/bin/python3',['python3','-u','/mnt/invariant-tests/guest-desktop-check.py','--session','wayland'])
'''


def guest_check_command(script: str = CHECK_SCRIPT) -> str:
    payload = base64.b64encode(zlib.compress(script.encode())).decode()
    return f'python3 -u -c "import base64,zlib; exec(zlib.decompress(base64.b64decode(\'{payload}\')))"\n'


def qemu_acceleration() -> tuple[str, str]:
    # ARM hosts can expose /dev/kvm, but cannot use it for an x86-64 guest.
    accelerated = platform.machine().lower() in ('x86_64', 'amd64') and os.access('/dev/kvm', os.R_OK | os.W_OK)
    return ('kvm', 'host') if accelerated else ('tcg', 'Nehalem')


def qemu_base(output: Path, desktop_session: str = 'none') -> list[str]:
    if desktop_session not in ('none', 'wayland'):
        raise ValueError('Unsupported desktop test session')
    acceleration, cpu = qemu_acceleration()
    return ['qemu-system-x86_64', '-machine', 'q35', '-accel', acceleration,
            '-cpu', cpu, '-m', '3072', '-smp', '2',
            '-display', 'none', '-vga', 'virtio' if desktop_session == 'wayland' else 'std', '-no-reboot',
            '-drive', 'if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd',
            '-drive', f'if=pflash,format=raw,file={output/"vars.fd"}',
            '-drive', f'if=none,id=target,format=qcow2,file={output/"installed.qcow2"}',
            '-device', f'virtio-blk-pci,drive=target,serial={SERIAL}',
            '-netdev','user,id=invariant_net',
            '-device','virtio-net-pci,netdev=invariant_net,id=invariant_nic']


def verify_disk(common: list[str], output: Path, result: dict, boot_timeout: int = 1800,
                security_source: Path | None = None, desktop_session: str = 'none',
                require_managed_runtime: bool = False) -> bool:
    """Verify an already installed test disk; never attach installation media."""
    if desktop_session not in ('none', 'wayland') or (desktop_session != 'none' and security_source is None):
        raise ValueError('A desktop test requires the read-only security payload')
    # A hosted runner's device permissions can change after the first VM exits.
    # Select both acceleration and CPU again; '-cpu host' cannot run with TCG.
    acceleration, cpu = qemu_acceleration()
    common = common.copy()
    common[common.index('-accel')+1] = acceleration
    common[common.index('-cpu')+1] = cpu
    result['disk_acceleration'] = acceleration
    (output/'progress.json').write_text(json.dumps({'stage': 'booting_installed_disk'})+'\n')
    console, monitor = output/'console.sock', output/'monitor.sock'
    command = common + ['-boot', 'order=c', '-chardev',
                        f'socket,id=serial,path={console},server=on,wait=off,logfile={output/"disk-serial.log"}',
                        '-serial', 'chardev:serial', '-monitor', f'unix:{monitor},server=on,wait=off']
    if security_source is not None:
        if any(character in str(security_source) for character in (',', '\n', '\r')):
            raise ValueError('Security source path cannot contain QEMU option separators')
        command.extend(['-virtfs', f'local,path={security_source},mount_tag=invariant_tests,security_model=none,readonly=on'])
    (output/'disk-boot-command.json').write_text(json.dumps(command, indent=2)+'\n')
    transcript = bytearray()
    process = None
    try:
        with (output/'disk-qemu.log').open('wb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=QEMU_ENV)
            channel = connect(console, process)
            hmp = connect(monitor, process)
            with channel, hmp:
                receive(channel, rb'login: *$', boot_timeout, transcript)
                time.sleep(30)
                monitor_command(hmp, f'screendump {output/"installed-greeter.ppm"}')
                channel.sendall((USER+'\n').encode())
                receive(channel, rb'Password: *$', 60, transcript)
                channel.sendall((PASSWORD+'\n').encode())
                receive(channel, rb'[$] *$', 120, transcript)
                result['boot_without_iso'] = True
                embedded=None
                if require_managed_runtime:
                    # Before APT, source-payload mounting or package replacement:
                    # prove the image's original runtime works with its NIC off.
                    monitor_command(hmp,'set_link invariant_nic off')
                    try:
                        channel.sendall(guest_check_command(EMBEDDED_CHECK_SCRIPT).encode())
                        response=receive(channel,EMBEDDED_LINE,180,transcript)
                        embedded=installed_record(response,EMBEDDED_LINE)
                        if embedded is None:
                            raise ValueError('No complete offline bundled-runtime result')
                        result['embedded_runtime']=embedded
                        (output/'embedded-runtime-result.json').write_text(json.dumps(embedded,indent=2)+'\n')
                    finally:
                        monitor_command(hmp,'set_link invariant_nic on')
                channel.sendall(guest_check_command().encode())
                response = receive(channel, RESULT_LINE, 1200, transcript)
                report = installed_record(response)
                if report is None:
                    raise ValueError('No complete installed-system result')
                result['installed'] = report
                result['passed'] = report.get('passed') is True and bool(report['checks']) and all(value is True for value in report['checks'].values())
                if require_managed_runtime:
                    result['passed']=(result['passed'] and embedded['passed'] is True
                        and bool(embedded['checks']) and all(value is True for value in embedded['checks'].values()))
                if security_source is not None:
                    (output/'progress.json').write_text(json.dumps({'stage': 'checking_security_boundaries'})+'\n')
                    channel.sendall(guest_check_command(SECURITY_BOOTSTRAP).encode())
                    response = receive(channel, SECURITY_LINE, 2400, transcript)
                    security = installed_record(response, SECURITY_LINE)
                    if security is None:
                        raise ValueError('No complete security test result')
                    result['security'] = security
                    (output/'security-result.json').write_text(json.dumps(security, indent=2)+'\n')
                    result['passed'] = (result['passed'] and security.get('passed') is True
                                        and bool(security['checks'])
                                        and all(value is True for value in security['checks'].values()))
                if desktop_session != 'none':
                    (output/'progress.json').write_text(json.dumps({'stage': 'checking_native_wayland'})+'\n')
                    channel.sendall(guest_check_command(DESKTOP_BOOTSTRAP).encode())
                    response = receive(channel, DESKTOP_LINE, 600, transcript)
                    desktop = installed_record(response, DESKTOP_LINE)
                    if desktop is None:
                        raise ValueError('No complete native desktop result')
                    result['desktop'] = desktop
                    (output/'desktop-result.json').write_text(json.dumps(desktop, indent=2)+'\n')
                    time.sleep(3)
                    capture = output/'installed-native-wayland.ppm'
                    monitor_command(hmp, f'screendump {capture}')
                    from importlib.util import module_from_spec, spec_from_file_location
                    spec = spec_from_file_location('boot_frame_check', Path(__file__).with_name('test-boot.py'))
                    frame_check = module_from_spec(spec)
                    spec.loader.exec_module(frame_check)
                    result['desktop_framebuffer_nonblank'] = frame_check.framebuffer_ready(capture)
                    result['passed'] = (result['passed'] and desktop.get('passed') is True
                        and bool(desktop['checks']) and all(value is True for value in desktop['checks'].values())
                        and result['desktop_framebuffer_nonblank'])
                # Cold SDDM startup can lag behind the serial login. Retain the
                # early frame, plus another after the development checks finish.
                monitor_command(hmp, 'sendkey shift')
                time.sleep(2)
                monitor_command(hmp, f'screendump {output/"installed-greeter-ready.ppm"}')
                # sudo -k intentionally prevents relying on an earlier timestamp.
                result['clean_shutdown'] = False
                channel.sendall(f"printf '%s\\n' '{PASSWORD}' | sudo -S -p '' poweroff\n".encode())
                wait_for_shutdown(channel, process, transcript)
                result['clean_shutdown'] = True
        return result['passed']
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        (output/'installed-console.log').write_bytes(transcript)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('iso', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=7200, help='Maximum installer seconds (default: 7200 for software emulation)')
    parser.add_argument('--no-export', action='store_true', help='Keep QCOW2 only; skip the optional VirtualBox VDI export')
    parser.add_argument('--security-source', type=Path, help='Read-only prepared test payload to execute inside the installed guest')
    parser.add_argument('--require-managed-runtime',action='store_true',
                        help='Require the bundled programming runtime to work offline before test setup')
    parser.add_argument('--desktop-session', choices=('none', 'wayland'), default='none',
                        help='Test native Wayland with a VirtIO GPU and temporary SDDM test login')
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    if not iso.is_file() or iso.suffix != '.iso':
        parser.error('A regular candidate ISO file is required')
    security_source = args.security_source.resolve(strict=True) if args.security_source else None
    if security_source is not None and not (security_source/'guest-security-check.py').is_file():
        parser.error('Prepare the security test payload first')
    if args.desktop_session != 'none' and (security_source is None or not (security_source/'guest-desktop-check.py').is_file()):
        parser.error('Desktop testing requires the prepared read-only security payload')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    disk = output/'installed.qcow2'
    subprocess.run(['qemu-img', 'create', '-f', 'qcow2', str(disk), '32G'], check=True)
    # Extraction does not mount the ISO or expose any host block device.
    media = output/'media'
    media.mkdir()
    for item in ('vmlinuz', 'initrd.gz'):
        subprocess.run(['xorriso', '-osirrox', 'on', '-indev', str(iso),
                        '-extract', '/install/'+item, str(media/item)], check=True)
    shutil.copyfile('/usr/share/OVMF/OVMF_VARS_4M.fd', output/'vars.fd')
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(media)))
    port = server.server_address[1]
    (media/'preseed.cfg').write_text(preseed(port))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    common = qemu_base(output, args.desktop_session)
    result = {'passed': False, 'firmware': 'uefi', 'physical_disks_attached': False,
              'iso_sha256': hashlib.file_digest(iso.open('rb'), 'sha256').hexdigest(),
              'acceleration': common[common.index('-accel')+1], 'disk_size_gib': 32,
              'install_completed': False, 'boot_without_iso': False}
    process = None
    start = time.monotonic()
    try:
        (output/'progress.json').write_text(json.dumps({'stage': 'installing', 'started': start})+'\n')
        command = common + ['-cdrom', str(iso), '-kernel', str(media/'vmlinuz'),
                            '-initrd', str(media/'initrd.gz'), '-serial', f'file:{output/"install-serial.log"}',
                            '-append', f'auto=true priority=critical url=http://10.0.2.2:{port}/preseed.cfg '
                            'DEBIAN_FRONTEND=text locale=en_US.UTF-8 keymap=us '
                            'console=tty0 console=ttyS0,115200n8 --- console=tty0 console=ttyS0,115200n8']
        (output/'install-command.json').write_text(json.dumps(command, indent=2)+'\n')
        with (output/'install-qemu.log').open('wb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=QEMU_ENV)
            next_report = start + 30
            while process.poll() is None and time.monotonic()-start < args.timeout:
                time.sleep(5)
                if time.monotonic() >= next_report:
                    contents = (output/'install-serial.log').read_text(errors='replace')
                    print('Installer progress:\n'+contents[-1800:], flush=True)
                    next_report += 30
            if process.poll() is None:
                raise TimeoutError('Installer timed out; inspect install-serial.log')
        serial_text = (output/'install-serial.log').read_text(errors='replace')
        result['install_completed'] = 'INVARIANT_INSTALL_COMPLETED' in serial_text and process.returncode == 0
        if not result['install_completed']:
            raise RuntimeError('Installer did not complete successfully')
        verify_disk(common, output, result, security_source=security_source, desktop_session=args.desktop_session,
                    require_managed_runtime=args.require_managed_runtime)
        if result['passed'] and not args.no_export:
            subprocess.run(['qemu-img', 'convert', '-O', 'vdi', str(disk), str(output/'Invariant-OS.vdi')], check=True)
        return 0 if result['passed'] else 1
    except Exception as error:
        result['passed'] = False
        result['error'] = f'{type(error).__name__}: {error}'
        print(result['error'], flush=True)
        return 1
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        server.shutdown()
        result['elapsed_seconds'] = round(time.monotonic()-start, 1)
        (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
