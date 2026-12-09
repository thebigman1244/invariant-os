import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from generations import SLOT_SIZE, SLOT_STARTS, create_volume, replace_volume, slot_footer
from mkvolume import SECTOR
from run_qemu import export_generation, publish_export


class ExportTests(unittest.TestCase):
    def test_rank_only_valid_generations(self):
        image = bytearray(replace_volume(create_volume({"a": b"a"}), {"b": b"b"}))
        start = SLOT_STARTS[1]
        footer = start + SLOT_SIZE
        image[footer:footer + SECTOR] = slot_footer(1, image[start:footer])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            export_generation(image)
        image[start] ^= 1
        image[footer:footer + SECTOR] = slot_footer(1, image[start:footer])
        self.assertEqual(export_generation(image), 1)

    def test_existing_destination_survives_publication_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "volume.raw"
            dest.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                publish_export(dest, b"new")
            self.assertEqual(dest.read_bytes(), b"existing")
            self.assertEqual(list(dest.parent.iterdir()), [dest])
