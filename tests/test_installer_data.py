import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('installer_data', Path(__file__).resolve().parents[1]/'scripts/prepare-installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerDataTests(unittest.TestCase):
    def test_mirror_is_available_and_loaded_without_changing_other_exclusions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'udeb_exclude').write_text('# preserve\napt-mirror-setup\nother-udeb\n')
            (root/'amd64_netinst_udeb_include').write_text('netcfg\nethdetect\n')
            installer.enable_mirror(root)
            self.assertEqual((root/'udeb_exclude').read_text(), '# preserve\nother-udeb\n')
            self.assertEqual((root/'amd64_netinst_udeb_include').read_text(), 'netcfg\nethdetect\napt-mirror-setup\n')
            before = [path.read_bytes() for path in sorted(root.iterdir())]
            installer.enable_mirror(root)
            self.assertEqual([path.read_bytes() for path in sorted(root.iterdir())], before)

    def test_missing_include_does_not_change_exclusions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root/'udeb_exclude'
            path.write_text('apt-mirror-setup\n')
            with self.assertRaises(FileNotFoundError):
                installer.enable_mirror(root)
            self.assertEqual(path.read_text(), 'apt-mirror-setup\n')

    def test_unexpected_template_is_rejected_before_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'udeb_exclude').write_text('apt-mirror-setup\n')
            (root/'amd64_netinst_udeb_include').write_text('unrelated-data\n')
            with self.assertRaises(ValueError):
                installer.enable_mirror(root)
            self.assertEqual((root/'udeb_exclude').read_text(), 'apt-mirror-setup\n')
