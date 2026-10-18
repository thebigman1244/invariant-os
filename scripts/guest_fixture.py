"""Identify only this project's disposable test guests before host-level checks.

This is a test-harness safety gate, not application confinement. No environment
override, caller-selected device or container can opt in.
The provider configures a dedicated virtual disk; guest sysfs/udev verify it.
"""
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys

SECTORS = '67108864'  # Exactly 32 GiB, in Linux's 512-byte sectors.
QEMU_SERIAL = 'INVARIANT_VM_TARGET'
VBOX_SERIAL = 'INVARIANTVMTEST00001'  # Documented 20-byte ATA serial field.
DETECT = '/usr/bin/systemd-detect-virt'
UDEV = '/usr/bin/udevadm'


def _read(path):
    with Path(path).open('rb') as stream:
        value = stream.read(4097)
    if len(value) > 4096:
        raise ValueError('The test guest identity record is too large.')
    return value.decode('utf-8', errors='strict').strip()


def _command(arguments):
    return subprocess.run(arguments, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, timeout=5, env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8'})


def test_vm_context():
    if (sys.platform != 'linux' or platform.machine().lower() not in ('x86_64','amd64')
            or os.getuid() == 0 or os.geteuid() != os.getuid()):
        raise ValueError('Use the ordinary disposable VM account on Linux x86-64.')
    import pwd
    if pwd.getpwuid(os.getuid()).pw_name != 'invariant':
        raise ValueError('Use the ordinary disposable VM account.')
    container = _command([DETECT, '--container'])
    if container.returncode != 1 or container.stdout.strip() != 'none':
        raise ValueError('Container execution is not installed-VM acceptance.')
    virtual = _command([DETECT, '--vm'])
    hint = virtual.stdout.strip()
    if virtual.returncode != 0 or hint not in ('qemu','kvm','oracle'):
        raise ValueError('The test requires a supported actual virtual machine.')
    vendor = _read('/sys/class/dmi/id/sys_vendor')
    product = _read('/sys/class/dmi/id/product_name')
    if product == 'VirtualBox' and vendor in ('innotek GmbH','Oracle Corporation'):
        # VirtualBox's Linux paravirtualization can advertise a KVM hint.
        provider, disk, expected = 'virtualbox', 'sda', VBOX_SERIAL
        properties = _command([UDEV, 'info', '--query=property', '--path=/sys/block/sda'])
        values = dict(line.split('=',1) for line in properties.stdout.splitlines() if '=' in line)
        if (properties.returncode != 0 or values.get('DEVNAME') != '/dev/sda'
                or values.get('DEVTYPE') != 'disk' or values.get('ID_BUS') != 'ata'):
            raise ValueError('The VirtualBox test disk has no verified ATA identity.')
        serial = values.get('ID_SERIAL_SHORT')
    elif hint in ('qemu','kvm') and vendor in ('QEMU','Bochs'):
        provider, disk, expected = 'qemu', 'vda', QEMU_SERIAL
        serial = _read('/sys/block/vda/serial')
    else:
        raise ValueError('The virtual-machine hint and actual DMI identity disagree.')
    if serial != expected or _read('/sys/block/'+disk+'/size') != SECTORS:
        raise ValueError('The dedicated serial-numbered 32 GiB test disk is required.')
    if not stat.S_ISBLK(Path('/dev',disk).stat().st_mode):
        raise ValueError('The test disk must be an actual guest block device.')
    disks = {path.name for path in Path('/sys/block').iterdir()
             if not re.fullmatch(r'(?:loop|ram|zram|sr|fd)[0-9]+',path.name)}
    if disks != {disk}:
        raise ValueError('The disposable guest must contain only its one test hard disk.')
    return {'provider':provider, 'hypervisor_hint':hint, 'disk':'/dev/'+disk,
            'serial':serial, 'sectors':int(SECTORS), 'bytes':32*1024**3,
            'system_vendor':vendor, 'system_product':product, 'container':False}
