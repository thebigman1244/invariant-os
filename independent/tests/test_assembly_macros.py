import unittest

from language.assembler import AssemblyError, assemble_object, assemble_source
from language.include_pack import encode_include_pack


MAIN = ".entry start\nstart: ret\n"
MACRO = ".macro emit_value target, value\nmov \\target, \\value\n.endm\n"


class AssemblyMacroTests(unittest.TestCase):
    def test_positional_substitution_from_an_included_template(self):
        pack = encode_include_pack({"/params.inc": MACRO.encode("ascii")})
        source = '.include "params.inc"\n.entry start\nstart:\nemit_value edi, 73\nret\n'
        self.assertEqual(assemble_source(source, include_pack=pack),
                         assemble_source(".entry start\nstart: mov edi, 73\nret\n"))

    def test_inactive_definition_does_not_resolve_its_body(self):
        source = '.if 0\n.macro hidden\n.include "ungranted.inc"\n.else\n.endm\n.endif\n' + MAIN
        self.assertEqual(assemble_source(source), assemble_source(MAIN))

    def test_macro_reports_bad_arity_and_unknown_parameters(self):
        for source, message in (
            (MACRO + MAIN + "emit_value edi\n", "expects 2 literal arguments"),
            (MACRO.replace("\\value", "\\unknown") + MAIN, "unknown macro parameter"),
            (MACRO.replace("mov ", "worker: mov ") + MAIN, "supported instructions"),
            (MACRO + MAIN + "emit_value edi, 73\n" * 129, "too many macro expansions"),
            (".if 0\n.endm\n.endif\n" + MAIN, "without an opening macro"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(AssemblyError, message):
                assemble_source(source)

    def test_indirect_call_has_the_expected_width_and_displacements(self):
        source = (".entry start\nstart:\ncall qword ptr [r12 + 40]\n"
                  "call qword ptr [rcx + 8]\ncall qword ptr [r12 + 232]\nret\n")
        expected = bytes.fromhex("41 ff 54 24 28 ff 51 08 41 ff 94 24 e8 00 00 00 c3")
        self.assertEqual(assemble_source(source)[16:], expected)
        named_slot = ".equ Slot, 40\n" + source.replace("r12 + 40", "r12 + Slot")
        self.assertEqual(assemble_source(named_slot), assemble_source(source))
        with self.assertRaisesRegex(AssemblyError, "standalone executable"):
            assemble_object(source)
        for operand in ("dword ptr [r12]", "qword ptr [rip + start]", "qword ptr [rax + rcx]"):
            with self.subTest(operand=operand), self.assertRaisesRegex(AssemblyError, "qword memory"):
                assemble_source(f".entry start\nstart: call {operand}\nret\n")
