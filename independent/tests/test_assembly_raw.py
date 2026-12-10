import unittest

from language.assembler import AssemblyError, assemble_raw, assemble_source


HEADER = ".raw\n.entry uefi_entry\n"


class RawAssemblyTests(unittest.TestCase):
    def test_headerless_uefi_entry_and_prelude(self):
        source = HEADER + ".intel_syntax noprefix\n.text\nuefi_entry: cld\nret\n"
        self.assertEqual(assemble_raw(source), b"\xfc\xc3")
        with self.assertRaises(AssemblyError):
            assemble_source(source)
        for bad in (".byte 0\nuefi_entry: ret\n", ".text ignored\nuefi_entry: ret\n"):
            with self.subTest(source=bad), self.assertRaises(AssemblyError):
                assemble_raw(HEADER + bad)
        with self.assertRaisesRegex(AssemblyError, "byte zero"):
            assemble_raw(".raw\n.entry other\nother: ret\n")

    def test_raw_noop_directives_on_labelled_lines(self):
        source = HEADER + "uefi_entry: .intel_syntax\tnoprefix\n.TeXt\nret\n"
        self.assertEqual(assemble_raw(source), b"\xc3")
        for directive in (".Intel_syntax noprefix", ".intel_syntax NOPREFIX", ".text ignored"):
            with self.subTest(directive=directive), self.assertRaises(AssemblyError):
                assemble_raw(HEADER + f"uefi_entry: {directive}\nret\n")

    def test_raw_alignment_accepts_quoted_values(self):
        source = HEADER + "uefi_entry: ret\n.balign '@', ',', '?'\n.byte '''\n"
        self.assertEqual(assemble_raw(source), b"\xc3" + b"," * 63 + b"'")

    def test_raw_macro_body_accepts_raw_instructions(self):
        definitions = ".macro Setup\ncld\nrep stosq\n.endm\n"
        self.assertEqual(assemble_raw(HEADER + definitions + "uefi_entry:\nSetup\nret\n"),
                         bytes.fromhex("fcf348abc3"))
        with self.assertRaisesRegex(AssemblyError, "macro bodies accept supported instructions"):
            assemble_source(".entry start\n" + definitions + "start: ret\n")

    def test_constant_table_and_raw_bit_patterns(self):
        prefix = "".join(f".equ Item_{index}, {index}\n" for index in range(118))
        source = HEADER + prefix + ".equ Failure, 0x8000000000000002\nuefi_entry: ret\n.quad Failure\n.byte Item_117\n"
        self.assertEqual(assemble_raw(source), b"\xc3\x02\0\0\0\0\0\0\x80\x75")
        with self.assertRaisesRegex(AssemblyError, "119 definitions"):
            assemble_raw(source + ".equ Extra, 1\n")
        with self.assertRaises(AssemblyError):
            assemble_source(".equ Failure, 0x8000000000000002\n.entry start\nstart: ret\n")

    def test_character_quoting_and_computed_immediates(self):
        source = HEADER + "uefi_entry: mov ecx, 4096 / 8\nret\n.byte ',', ';', '#', 'a' - '9' - 1\n"
        self.assertEqual(assemble_raw(source), bytes.fromhex("b900020000c32c3b2327"))

    def test_raw_interrupt_and_shift_expressions(self):
        body = ("uefi_entry: shl rax, 2 + 1\n"
                "shr dword ptr [r12], 4 / 4\n"
                "sar rdx, CL\n"
                "int 64 + 64\n")
        self.assertEqual(assemble_raw(HEADER + body), bytes.fromhex("48c1e00341d12c2448d3facd80"))
        for instruction in ("shl rax, 255 + 1", "int 64 + 63"):
            with self.subTest(instruction=instruction), self.assertRaises(AssemblyError):
                assemble_raw(HEADER + f"uefi_entry: {instruction}\n")
        for instruction in ("shl rax, 2 + 1", "int 64 + 64"):
            with self.subTest(instruction=instruction), self.assertRaises(AssemblyError):
                assemble_source(f".entry start\nstart: {instruction}\n")

    def test_raw_loop_rel8_bounds(self):
        self.assertEqual(assemble_raw(HEADER + "uefi_entry: loop last\nnop\nlast: ret\n"),
                         bytes.fromhex("e20190c3"))
        with self.assertRaisesRegex(AssemblyError, "signed byte"):
            assemble_raw(HEADER + "uefi_entry: loop last\n.zero 128\nlast: ret\n")
