import unittest

from language.assembler import AssemblyError, assemble_object, assemble_source


MAIN = ".entry start\nstart: ret\n"


class AssemblyAlignmentTests(unittest.TestCase):
    def test_alignment_uses_the_executable_header_in_both_formats(self):
        for directive, header in (("", 16), (".ivx2 1\n", 20)):
            with self.subTest(header=header):
                image = assemble_source(directive + MAIN + ".p2align 5,0\n.byte 73\n")
                self.assertEqual(len(image), 33)
                self.assertEqual(image[header:32], b"\xc3" + bytes(31 - header))
                self.assertEqual(image[32], 73)

    def test_nop_fill_and_maximum_skip(self):
        prefix = ".ivx2 1\n" + MAIN
        tail = ".byte 73\n"
        nops = bytes.fromhex("66 2e 0f 1f 84 00 00 00 00 00 90")
        expected = assemble_source(prefix + ".p2align 5\n" + tail)
        self.assertEqual(expected[21:32], nops)
        self.assertEqual(expected, assemble_source(prefix + ".balign 32,0x90,11\n" + tail))
        self.assertEqual(expected, assemble_source(prefix + ".p2align 5,,11\n" + tail))
        self.assertEqual(assemble_source(prefix + ".p2align 5,,10\n" + tail),
                         assemble_source(prefix + tail))
        self.assertEqual(assemble_source(prefix + ".balign 0\n" + tail), assemble_source(prefix + tail))

    def test_named_byte_alignment_and_fill(self):
        source = ".equ Boundary, 32\n.equ Fill, 42\n" + MAIN + ".balign Boundary,Fill\n"
        self.assertEqual(assemble_source(source)[17:], bytes((42,)) * 15)

    def test_invalid_alignment_operands_and_unsupported_object_mode(self):
        for directive in (".p2align 13", ".balign 3", ".p2align 2,256", ".p2align 2,,0",
                          ".p2align 2,", ".p2align 2,0,-1", ".balign 8,0,3,1",
                          ".p2align 5,\v0", ".p2align 5,\u00a00"):
            with self.subTest(directive=directive), self.assertRaises(AssemblyError):
                assemble_source(MAIN + directive)
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(MAIN + ".p2align 2,0")
