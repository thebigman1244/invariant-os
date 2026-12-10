from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from directory_volume import EntryType, EXPANDED_VOLUME_MARKER, recover_volume


class FormatTreeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.tree = self.workspace / "tree"
        self.tree.mkdir()
        self.disk = self.workspace / "volume.raw"

    def format(self, destination, *options):
        return subprocess.run(
            [sys.executable, str(TOOLS / "mkvolume.py"), str(destination),
             "--tree", str(self.tree), *options],
            capture_output=True,
        )

    def test_directory_tree_round_trips(self):
        (self.tree / "nested").mkdir()
        (self.tree / "nested" / "binary").write_bytes(bytes(range(256)))
        (self.tree / "empty").touch()
        result = self.format(self.disk)
        self.assertEqual(result.returncode, 0, result.stderr)
        image = self.disk.read_bytes()
        slot, tree = recover_volume(image)
        self.assertEqual(slot.generation, 1)
        self.assertEqual(tree.lookup("/nested").kind, EntryType.DIRECTORY)
        self.assertEqual(tree.lookup("/nested/binary").data, bytes(range(256)))
        self.assertEqual(tree.lookup("/empty").data, b"")
        result = self.format(self.disk)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.disk.read_bytes(), image)

    def test_refuses_symlinks_and_output_inside_tree(self):
        (self.tree / "link").symlink_to(self.workspace)
        result = self.format(self.disk)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"symbolic links", result.stderr)
        self.assertFalse(self.disk.exists())

        result = self.format(self.tree / "output.raw")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"outside the input tree", result.stderr)
        self.assertFalse((self.tree / "output.raw").exists())

    def test_typed_tree_accepts_4096_bytes_and_preserves_flat_limit(self):
        large = self.tree / "binary"
        data = bytes(range(256)) * 16
        large.write_bytes(data)
        result = self.format(self.disk)
        self.assertEqual(result.returncode, 0, result.stderr)
        image = self.disk.read_bytes()
        self.assertEqual(len(image), 23 * 512)
        self.assertEqual(recover_volume(image)[1].lookup("/binary").data, data)

        for options in ((), ("--generations",)):
            flat = self.workspace / "flat.raw"
            result = subprocess.run(
                [sys.executable, str(TOOLS / "mkvolume.py"), str(flat), str(large), *options],
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"must contain 1 to 512 bytes", result.stderr)
            self.assertFalse(flat.exists())

        (self.tree / "extra").write_bytes(b"x")
        result = self.format(self.disk)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"8-sector data area", result.stderr)
        self.assertEqual(self.disk.read_bytes(), image)

    def test_tree_applies_file_limit_for_selected_format(self):
        large = self.tree / "binary"
        data = bytes(range(256)) * 32
        large.write_bytes(data[:4097])
        result = self.format(self.disk)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"file exceeds 4096 bytes", result.stderr)
        self.assertFalse(self.disk.exists())

        large.write_bytes(data)
        result = self.format(self.disk, "--expanded")
        self.assertEqual(result.returncode, 0, result.stderr)
        image = self.disk.read_bytes()
        self.assertTrue(image.startswith(EXPANDED_VOLUME_MARKER))
        self.assertEqual(recover_volume(image)[1].lookup("/binary").data, data)

        large.write_bytes(data + b"x")
        result = self.format(self.disk, "--expanded")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"file exceeds 8192 bytes", result.stderr)
        self.assertEqual(self.disk.read_bytes(), image)
