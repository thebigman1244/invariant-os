import unittest

from language.assembler import AssemblyError, assemble_object, assemble_source
from language.include_pack import encode_include_pack


MAIN = ".entry start\nstart: ret\n"


class AssemblyConditionTests(unittest.TestCase):
    def test_branch_selection_and_skipped_operands(self):
        source = """.equ Selector, 3
.if Selector != 3
    .if never_defined / 0
        .error "inactive nested branch"
    .endif
.elseif (Selector + 1) >= 4
    .equ Chosen, 73
.elseif also_undefined / 0
    .error "inactive alternative"
.else
    .error "inactive default"
.endif
.ifdef Chosen
    .ifndef Missing
        .entry start
        start: mov edi, Chosen
        ret
    .endif
.endif
"""
        self.assertEqual(assemble_source(source), assemble_source(".entry start\nstart: mov edi, 73\nret\n"))

    def test_every_signed_comparison(self):
        for expression in ("-3 < -2", "-3 <= -3", "0 > -2", "-4 >= -4", "2 == (1 << 1)", "-2 != 0"):
            with self.subTest(expression=expression):
                self.assertEqual(assemble_source(f'.if {expression}\n{MAIN}.else\n.error "wrong result"\n.endif\n'),
                                 assemble_source(MAIN))

    def test_logic_and_comparisons_preserve_distinct_truth_values(self):
        expressions = {
            "2 < 3": 255, "3 < 2": 0, "1 && -2": 1, "0 || -2": 1,
            "!0": 1, "!!-9": 1, "!(!1)": 1, "!-9": 0,
            "1 || 0 && 0": 1, "(1 || 0) && 0": 0,
            "(1 | 2) == 3 && (3 << 1) >= 6": 1,
            "1 | 2 == 3": 255, "3 > 2 && 2 > 1": 1,
            "(3 > 2) < 0": 255, "1 * !0": 1,
        }
        for expression, expected in expressions.items():
            with self.subTest(expression=expression):
                source = f".equ Value, {expression}\n{MAIN}.byte Value\n"
                self.assertEqual(assemble_source(source)[-1], expected)

    def test_logical_operators_evaluate_both_active_operands(self):
        for expression, message in (
            ("0 && Undefined", "undefined constant"), ("1 || Undefined", "undefined constant"),
            ("0 && (1 / 0)", "division by zero"), ("1 || (1 / 0)", "division by zero"),
        ):
            with self.subTest(expression=expression), self.assertRaisesRegex(AssemblyError, message):
                assemble_source(f".equ Value, {expression}\n{MAIN}")
        inactive = ".if 0\n.equ Value, 1 || Undefined\n.endif\n"
        self.assertEqual(assemble_source(inactive + MAIN), assemble_source(MAIN))

    def test_logical_group_and_unary_bounds(self):
        for prefix, suffix in (("!", ""), ("(", ")")):
            with self.subTest(prefix=prefix):
                allowed = prefix * 8 + "1" + suffix * 8
                too_deep = prefix * 9 + "1" + suffix * 9
                self.assertEqual(assemble_source(f".if {allowed}\n{MAIN}.endif\n"), assemble_source(MAIN))
                with self.assertRaisesRegex(AssemblyError, "exceeds 8"):
                    assemble_source(f".if {too_deep}\n{MAIN}.endif\n")
        with self.assertRaises(AssemblyError):
            assemble_source(MAIN + ".zero 1 || 0\n")

    def test_conditionals_in_scoped_include_pack_and_objects(self):
        pack = encode_include_pack({"/block.inc": b".if SELECT == 1\n.global run\nrun: ret\n.endif"})
        source = '.equ SELECT, 1\n.include "block.inc"\n'
        self.assertEqual(assemble_object(source, include_pack=pack), assemble_object(".global run\nrun: ret\n"))

    def test_structural_errors_and_active_assertions(self):
        for broken, message in (
            (".if 1\n", "missing .endif"), (".else\n", "without an opening"),
            (".if 0\n.endif 1\n", "expects no arguments"),
            (".if 0\n.else\n.elseif 0\n.endif\n", "after .else"),
            (".if 2 > 1 > 0\n.endif\n", "invalid condition expression"),
            (".ifdef a b\n.endif\n", "expects one constant name"),
            ('.if 1\n.error "guard tripped"\n.endif\n', "guard tripped"),
        ):
            with self.subTest(source=broken), self.assertRaisesRegex(AssemblyError, message):
                assemble_source(broken + MAIN)

    def test_exact_nesting_limit(self):
        def nested(depth):
            return ".if 1\n" * depth + MAIN + ".endif\n" * depth

        self.assertEqual(assemble_source(nested(16)), assemble_source(MAIN))
        with self.assertRaisesRegex(AssemblyError, "16 nested blocks"):
            assemble_source(nested(17))
