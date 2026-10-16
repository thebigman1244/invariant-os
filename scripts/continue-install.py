#!/usr/bin/env python3
"""Continue a known Invariant test installation or recheck its existing disk.

Controller replacement preserves the running QEMU guest. It is allowed only
after the guest has loaded its preseed and started copying the live filesystem.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import struct
import time

spec = importlib.util.spec_from_file_location('install_harness', Path(__file__).with_name('test-install.py'))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


def validate_disk(output: Path) -> None:
    disk = output/'installed.qcow2'
    if not disk.is_file() or disk.is_symlink():
        raise ValueError('Expected the original regular test disk file')
    with disk.open('rb') as source:
        header = source.read(32)
    if len(header) != 32 or header[:4] != b'QFI\xfb' or struct.unpack('>Q', header[24:32])[0] != 32*1024**3:
        raise ValueError('Expected the original 32 GiB QCOW2 test disk')
    if not (output/'vars.fd').is_file():
        raise ValueError('Missing original test firmware variables')
    original = json.loads((output/'install-command.json').read_text())
    if original[0] != 'qemu-system-x86_64' or f'if=none,id=target,format=qcow2,file={disk}' not in original:
        raise ValueError('Original installation does not identify this test disk')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--installer-pid', type=int)
    parser.add_argument('--replace-controller', type=int)
    parser.add_argument('--timeout', type=int, default=7200)
    args = parser.parse_args()
    output = args.output.resolve(strict=True)
    validate_disk(output)
    serial = output/'install-serial.log'
    result = {'passed': False, 'firmware': 'uefi', 'physical_disks_attached': False,
              'disk_size_gib': 32, 'install_completed': False, 'boot_without_iso': False,
              'continued_existing_installation': True}
    start = time.monotonic()
    try:
        if args.installer_pid:
            actual = Path('/proc', str(args.installer_pid), 'cmdline').read_bytes().split(b'\0')
            expected = f'if=none,id=target,format=qcow2,file={output/"installed.qcow2"}'.encode()
            if not actual[0].endswith(b'qemu-system-x86_64') or expected not in actual:
                raise ValueError('Installer PID is not the original test guest')
            pidfd = os.pidfd_open(args.installer_pid)
            try:
                if args.replace_controller:
                    controller = Path('/proc', str(args.replace_controller), 'cmdline').read_bytes().split(b'\0')
                    if not any(Path(os.fsdecode(item)).name == 'test-install.py' for item in controller if item) or os.fsencode(str(output)) not in controller:
                        raise ValueError('Controller PID does not identify this installation')
                    if "Menu item 'live-installer' selected" not in serial.read_text(errors='replace'):
                        raise ValueError('Guest has not finished reading its preseed yet')
                    # SIGKILL only this superseded Python controller, bypassing
                    # its finally block that would otherwise stop the guest.
                    os.kill(args.replace_controller, signal.SIGKILL)
                    result['superseded_controller_pid'] = args.replace_controller
                (output.parent/'active-test.json').write_text(json.dumps({'pid': os.getpid(), 'output': str(output), 'continued': True}, indent=2)+'\n')
                while not select.select([pidfd], [], [], 30)[0]:
                    print('Installer progress:\n'+serial.read_text(errors='replace')[-1800:], flush=True)
                    if time.monotonic()-start > args.timeout:
                        raise TimeoutError('Installer still running; guest was left untouched')
            finally:
                os.close(pidfd)
        result['install_completed'] = 'INVARIANT_INSTALL_COMPLETED' in serial.read_text(errors='replace')
        if not result['install_completed']:
            raise ValueError('Installer completion marker is absent')
        parts = json.loads((output.parent/'iso-parts.json').read_text())
        result['iso_parts_manifest'] = parts
        result['iso_sha256'] = parts['sha256']
        common = harness.qemu_base(output)
        result['acceleration'] = common[common.index('-accel')+1]
        result['verification_harness_sha256'] = hashlib.sha256(Path(harness.__file__).read_bytes()).hexdigest()
        harness.verify_disk(common, output, result)
        return 0 if result['passed'] else 1
    except Exception as error:
        result['passed'] = False
        result['error'] = f'{type(error).__name__}: {error}'
        print(result['error'], flush=True)
        return 1
    finally:
        result['controller_elapsed_seconds'] = round(time.monotonic()-start, 1)
        (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
