"""Check the hosted oracle for the bounded native kernel linker."""

from dataclasses import replace
from struct import unpack_from
import unittest

from language.kernel_linker import HEADER_TEMPLATE, IMAGE_HEADER, LinkError, decode_ivko, link_ivko
from language.objectfile import ObjectModule, encode_object


def encode_ivko(module):
    return b"IVKO" + encode_object(module)[4:]


class KernelLinkerTests(unittest.TestCase):
    def setUp(self):
        self.head = ObjectModule(HEADER_TEMPLATE + b"\xe8\0\0\0\0\xc3", 16,
                                 (("probe", 16),), ("validate",), ((17, "validate"),))
        self.peer = ObjectModule(b"\xe8\0\0\0\0\xc3", None,
                                 (("validate", 0),), ("probe",), ((1, "probe"),))

    def test_links_calls_in_both_directions_and_seals_kernel_header(self):
        head, peer = encode_ivko(self.head), encode_ivko(self.peer)
        self.assertEqual(decode_ivko(head), self.head)
        self.assertEqual(decode_ivko(peer), self.peer)
        image = link_ivko(head, peer)
        self.assertEqual(IMAGE_HEADER.unpack_from(image), (b"IVK1", 1, len(image), 16))
        first_field = 17
        second_field = len(self.head.code) + 1
        self.assertEqual(first_field + 4 + unpack_from("<i", image, first_field)[0], len(self.head.code))
        self.assertEqual(second_field + 4 + unpack_from("<i", image, second_field)[0], 16)

    def test_rejects_malformed_relocations_and_out_of_profile_data(self):
        original = encode_ivko(self.peer)
        for bad in (
            original[:-1],
            b"IVXO" + original[4:],
            encode_ivko(replace(self.peer, code=b"\xe8\x01\0\0\0\xc3")),
            encode_ivko(replace(self.peer, relocations=((1, "probe"), (1, "probe")))),
            encode_ivko(replace(self.peer, code=bytes(65536))),
        ):
            with self.subTest(size=len(bad)):
                with self.assertRaises(LinkError):
                    decode_ivko(bad)

    def test_maximum_image_patches_a_call_across_a_page_boundary(self):
        head_code = (HEADER_TEMPLATE + b"\x90" * (4093 - len(HEADER_TEMPLATE))
                     + b"\xe8\0\0\0\0").ljust(32768, b"\0")
        first = encode_ivko(replace(self.head, code=head_code, relocations=((4094, "validate"),)))
        second = replace(self.peer, code=self.peer.code.ljust(32768, b"\0"))
        image = link_ivko(first, encode_ivko(second))
        self.assertEqual(IMAGE_HEADER.unpack_from(image), (b"IVK1", 1, 65536, 16))
        self.assertEqual(4098 + unpack_from("<i", image, 4094)[0], 32768)
        with self.assertRaisesRegex(LinkError, "output limit"):
            link_ivko(first, encode_ivko(replace(second, code=second.code + b"\0")))

    def test_rejects_duplicate_unresolved_or_out_of_range_exports(self):
        first = encode_ivko(self.head)
        for bad in (
            replace(self.peer, exports=(("probe", 0),)),
            replace(self.peer, exports=(("other", 0),)),
            replace(self.peer, exports=(("validate", len(self.peer.code)),)),
            replace(self.peer, entry=0),
        ):
            with self.subTest(peer=bad):
                with self.assertRaises(LinkError):
                    link_ivko(first, encode_ivko(bad))
