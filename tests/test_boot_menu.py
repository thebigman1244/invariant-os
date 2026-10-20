import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('boot_menu', ROOT / 'scripts/check-boot-menu.py')
menu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(menu)


class BootMenuTests(unittest.TestCase):
    def prepare(self, root):
        (root / 'boot/grub').mkdir(parents=True)
        (root / 'isolinux').mkdir()
        (root / 'live').mkdir()
        for name in ('vmlinuz', 'initrd.img'):
            (root / 'live' / name).write_bytes(b'test fixture')
        options = 'boot=live username=live live-config.nocomponents=sddm,xinit'
        replacements = {'@KERNEL_LIVE@': '/live/vmlinuz', '@LINUX@': '/live/vmlinuz',
            '@INITRD_LIVE@': '/live/initrd.img', '@INITRD@': '/live/initrd.img',
            '@APPEND_LIVE@': options + ' findiso=${iso_path}',
            '@LB_BOOTAPPEND_LIVE_FAILSAFE@': options + ' invariant.session=x11 noapic nosmp',
            '@APPEND_LIVE_FAILSAFE@': options + ' invariant.session=x11 noapic nosmp',
            '@FLAVOUR@': 'amd64'}
        for source, target in (('grub-pc/grub.cfg', 'boot/grub/grub.cfg'),
                ('syslinux_common/live.cfg.in', 'isolinux/live.cfg')):
            text = (ROOT / 'live/config/bootloaders' / source).read_text()
            for before, after in replacements.items():
                text = text.replace(before, after)
            (root / target).write_text(text)
        (root / 'boot/grub/config.cfg').write_text('set default=0\n')

    def test_actual_template_substitutions_keep_distinct_sessions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            report = menu.validate(root)
            for backend in ('grub', 'syslinux'):
                self.assertEqual([entry['session'] for entry in report[backend]], ['wayland', 'x11', 'x11'])

    def test_missing_payload_or_wrong_compatibility_session_refuses_delivery(self):
        for fault in ('kernel', 'compatibility', 'default'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                self.prepare(root)
                if fault == 'kernel':
                    (root / 'live/vmlinuz').unlink()
                else:
                    path = root / ('isolinux/live.cfg' if fault == 'compatibility' else 'boot/grub/config.cfg')
                    text = path.read_text().replace('invariant.session=x11', 'invariant.session=wayland', 1)
                    if fault == 'default':
                        text = 'set default=1\n'
                    path.write_text(text)
                with self.assertRaises(ValueError):
                    menu.validate(root)
