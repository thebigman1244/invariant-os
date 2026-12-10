import unittest

from language.assembler import AssemblyError, assemble_object, assemble_raw, assemble_source


HEADER = ".raw\n.entry uefi_entry\nuefi_entry:\n"


class TerminalLabelTests(unittest.TestCase):
    def test_raw_terminal_labels_compute_image_size_in_either_order(self):
        source = HEADER + ".long end - uefi_entry, uefi_entry - .Lend\nret\nend:\n.Lend:\n"
        self.assertEqual(assemble_raw(source), bytes.fromhex("09000000f7ffffffc3"))

    def test_raw_instruction_references_cannot_target_terminal_label(self):
        for instruction in ("jmp end", "jne end", "call end", "loop end", "lea rax, [rip + end]",
                            "mov edi, dword ptr [rip + end]", "cmp byte ptr [rip + end], 0"):
            with self.subTest(instruction=instruction), self.assertRaisesRegex(AssemblyError, "target lies at the end"):
                assemble_raw(HEADER + instruction + "\nend:\n")
        self.assertEqual(assemble_raw(HEADER + "loop last\nlast: ret\nend:\n"), bytes.fromhex("e200c3"))

    def test_raw_terminal_entry_and_nonraw_end_labels_are_rejected(self):
        with self.assertRaises(AssemblyError):
            assemble_raw(HEADER)
        source = ".entry start\nstart: ret\nend:\n"
        for assemble, body in ((assemble_source, source), (assemble_source, ".ivx2 1\n" + source),
                               (assemble_object, source)):
            with self.subTest(body=body), self.assertRaisesRegex(AssemblyError, "lies at the end"):
                assemble(body)
