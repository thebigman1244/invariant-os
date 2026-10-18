"""Safety conditions for actual QEMU/VirtualBox test guests, never host writes."""
from contextlib import ExitStack
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import guest_fixture as fixture


@unittest.skipUnless(sys.platform=='linux','Linux guest identity checks')
class GuestFixtureTests(unittest.TestCase):
    def environment(self, *, provider='qemu', hint=None, serial=None, sectors=fixture.SECTORS,
                    disks=None, container=False, vendor=None, block=True, properties=None):
        stack = self.enterContext(ExitStack())
        for name in ('getuid','geteuid'):
            stack.enter_context(patch('guest_fixture.os.'+name,return_value=1000))
        stack.enter_context(patch('guest_fixture.platform.machine',return_value='x86_64'))
        stack.enter_context(patch('pwd.getpwuid',return_value=SimpleNamespace(pw_name='invariant')))
        virtualbox = provider=='virtualbox'
        disk = 'sda' if virtualbox else 'vda'
        serial = serial if serial is not None else fixture.VBOX_SERIAL if virtualbox else fixture.QEMU_SERIAL
        data = {'/sys/class/dmi/id/sys_vendor':vendor or ('innotek GmbH' if virtualbox else 'QEMU'),
            '/sys/class/dmi/id/product_name':'VirtualBox' if virtualbox else 'Standard PC (Q35 + ICH9, 2009)',
            '/sys/block/vda/serial':serial,'/sys/block/'+disk+'/size':sectors}
        stack.enter_context(patch('guest_fixture._read',side_effect=lambda path:data[str(path)]))
        paths = [Path('/sys/block')/name for name in (disks if disks is not None else [disk,'sr0','loop0'])]
        stack.enter_context(patch('guest_fixture.Path.iterdir',side_effect=lambda:iter(paths)))
        stack.enter_context(patch('guest_fixture.Path.stat',return_value=SimpleNamespace(
            st_mode=stat.S_IFBLK if block else stat.S_IFREG)))
        def command(arguments):
            if arguments==[fixture.DETECT,'--container']:
                return SimpleNamespace(returncode=0 if container else 1,stdout='docker' if container else 'none')
            if arguments==[fixture.DETECT,'--vm']:
                return SimpleNamespace(returncode=0,stdout=hint or ('oracle' if virtualbox else 'kvm'))
            if arguments==[fixture.UDEV,'info','--query=property','--path=/sys/block/sda']:
                values = properties if properties is not None else {
                    'DEVNAME':'/dev/sda','DEVTYPE':'disk','ID_BUS':'ata','ID_SERIAL_SHORT':serial}
                return SimpleNamespace(returncode=0,stdout='\n'.join(k+'='+v for k,v in values.items()))
            raise AssertionError('Unexpected identity command: '+repr(arguments))
        return stack.enter_context(patch('guest_fixture._command',side_effect=command))

    def assert_qemu_identity(self,hint):
        self.environment(hint=hint)
        result = fixture.test_vm_context()
        self.assertEqual(result['provider'],'qemu')
        self.assertEqual(result['serial'],fixture.QEMU_SERIAL)
        self.assertEqual(result['bytes'],32*1024**3)

    def test_qemu_keeps_the_original_exact_disk_identity(self):
        self.assert_qemu_identity('qemu')

    def test_kvm_keeps_the_original_exact_disk_identity(self):
        self.assert_qemu_identity('kvm')

    def test_virtualbox_requires_actual_dmi_and_ata_serial(self):
        self.environment(provider='virtualbox',hint='kvm')
        result = fixture.test_vm_context()
        self.assertEqual(result['provider'],'virtualbox')
        self.assertEqual(result['hypervisor_hint'],'kvm')
        self.assertEqual(result['disk'],'/dev/sda')
        self.assertEqual(len(result['serial']),20)

    def test_root_effective_root_and_wrong_accounts_refuse_before_detection(self):
        import pwd
        for uid,euid,name in ((0,0,'invariant'),(1000,0,'invariant'),(1000,1000,'bryce')):
            with self.subTest(uid=uid,euid=euid,name=name), \
                    patch('guest_fixture.os.getuid',return_value=uid), \
                    patch('guest_fixture.os.geteuid',return_value=euid), \
                    patch.object(pwd,'getpwuid',return_value=SimpleNamespace(pw_name=name)), \
                    patch('guest_fixture._command') as command:
                with self.assertRaises(ValueError): fixture.test_vm_context()
                command.assert_not_called()

    def test_container_is_refused_even_with_a_matching_underlying_vm_disk(self):
        command = self.environment(container=True)
        with self.assertRaisesRegex(ValueError,'Container'): fixture.test_vm_context()
        self.assertEqual(command.call_count,1)

    def test_wrong_serial_is_refused(self):
        self.environment(serial='other-disk')
        with self.assertRaisesRegex(ValueError,'32 GiB'): fixture.test_vm_context()

    def test_wrong_size_is_refused(self):
        self.environment(sectors='134217728')
        with self.assertRaisesRegex(ValueError,'32 GiB'): fixture.test_vm_context()

    def test_additional_hard_disk_is_refused(self):
        self.environment(disks=['vda','vdb','sr0'])
        with self.assertRaisesRegex(ValueError,'one test hard disk'): fixture.test_vm_context()

    def test_regular_file_cannot_replace_the_guest_block_device(self):
        self.environment(block=False)
        with self.assertRaisesRegex(ValueError,'block device'): fixture.test_vm_context()

    def test_hypervisor_hint_cannot_replace_virtualbox_dmi_identity(self):
        self.environment(provider='virtualbox',vendor='physical-machine')
        with self.assertRaisesRegex(ValueError,'DMI'): fixture.test_vm_context()

    def test_virtualbox_metadata_must_describe_the_same_ata_disk(self):
        self.environment(provider='virtualbox',properties={
            'DEVNAME':'/dev/sdb','DEVTYPE':'disk','ID_BUS':'ata','ID_SERIAL_SHORT':fixture.VBOX_SERIAL})
        with self.assertRaisesRegex(ValueError,'ATA identity'): fixture.test_vm_context()
