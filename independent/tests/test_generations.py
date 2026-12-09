import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from generations import (
    SLOT_SIZE, SLOT_STARTS, committed_slots, create_volume, replace_volume,
    replacement_writes, slot_footer,
)
from mkvolume import SECTOR


class GenerationTests(unittest.TestCase):
    def setUp(self):
        first = create_volume({"file": b"first"})
        self.second = replace_volume(first, {"file": b"second"})

    def test_interrupted_overwrite_preserves_active_generation(self):
        writes = replacement_writes(self.second, {"file": b"third"})
        working = bytearray(self.second)
        for index, (offset, payload) in enumerate(writes):
            step = SECTOR if index == 0 else 1
            for prefix in range(0, len(payload), step):
                interrupted = working.copy()
                interrupted[offset:offset + prefix] = payload[:prefix]
                generation = committed_slots(interrupted)[0].generation
                # Once all significant commit bytes are durable, the rest
                # of that sector is already zero in the old footer.
                expected = 3 if index == 1 and prefix >= 60 else 2
                self.assertEqual(generation, expected)
            working[offset:offset + len(payload)] = payload
        self.assertEqual([slot.generation for slot in committed_slots(working)], [3, 2])

    def test_host_refuses_outer_valid_noncanonical_inner_image(self):
        image = bytearray(self.second)
        offset = SLOT_STARTS[1]
        image[offset] ^= 1
        image[offset + SLOT_SIZE:offset + SLOT_SIZE + SECTOR] = slot_footer(
            2, image[offset:offset + SLOT_SIZE])
        with self.assertRaises(ValueError):
            replace_volume(image, {"file": b"third"})


if __name__ == "__main__":
    unittest.main()
