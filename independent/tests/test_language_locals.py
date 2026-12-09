import struct
import unittest

from language.compiler import (
    CompileError, HEADER, STACK_SLOTS, compile_source, lex, lower, parse,
)


def task(body):
    return f"task status {{ {body} }}"


class LocalBindingTests(unittest.TestCase):
    def test_frame_displacements_and_all_three_local_types(self):
        source = task("""
            70 let base
            3 let step
            get base get step gt let ready
            get ready if { get base get step add } else { 1 }
            to_status let result
            get result exit
        """)
        image = compile_source(source)
        self.assertEqual(HEADER.unpack_from(image), (b"IVX1", 1, len(image), HEADER.size))
        self.assertEqual(image[HEADER.size:HEADER.size + 10],
                         bytes.fromhex("48 89 e5 48 81 ec 20 00 00 00"))
        for displacement in (-8, -16, -24, -32):
            encoded = struct.pack("<i", displacement)
            self.assertIn(bytes.fromhex("8f 85") + encoded, image)
            self.assertIn(bytes.fromhex("ff b5") + encoded, image)

    def test_get_preserves_value_and_branch_stack_types(self):
        compile_source(task("""
            70 let count
            3 let Count
            get count get Count gt if {
                get count 1 1 eq if { get Count add } else { 1 add }
            } else {
                get Count
            }
            to_status
            exit
        """))
        compile_source(task("1 1 eq if {73} else {1} let value get value to_status exit"))

    def test_invalid_local_syntax_types_and_scope(self):
        cases = {
            "1 let }": "expected a local name after 'let'",
            "get": "expected a local name after 'get'",
            "1 let 7": "invalid local name",
            "1 let café": "invalid local name",
            "1 let not-valid": "invalid local name",
            "1 let status": "local name 'status' is reserved",
            "let value": "let requires an operand",
            "get value 1 let value": "undefined local 'value'",
            "1 let value get Value to_status exit": "undefined local 'Value'",
            "1 let value 2 let value": "duplicate local 'value'",
            "1 1 eq if { 2 let local } else {}": "let is only allowed at the top level",
            "1 1 eq if { get later } else { 2 } let later": "undefined local 'later'",
            "1 1 eq let choice get choice 2 add": "two i64 operands",
            "1 to_status let statusCode get statusCode to_status": "requires an i64",
            "1 to_status let code get code get code exit": "exactly one status operand",
            "1 let count get count if {} else {}": "if requires a bool",
            "1 to_status exit get old": "operation after exit",
        }
        for body, message in cases.items():
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                compile_source(task(body))

    def test_name_diagnostics_point_to_the_identifier(self):
        source = "task status {\n  1 let value\n  2 let value\n}"
        with self.assertRaisesRegex(CompileError, r"^3:9: duplicate local"):
            compile_source(source)

    def test_frame_counts_locals_before_their_declaration(self):
        prefix = "1 " * (STACK_SLOTS - 1)
        suffix = "add " * (STACK_SLOTS - 2) + "let total get total to_status exit"
        # Lowering verifies the exact 4096-byte bound before the separate
        # executable size check rejects this deliberately large source.
        lower(parse(lex(task(prefix + suffix))))
        with self.assertRaisesRegex(CompileError, "locals and operand stack exceed 4096 bytes"):
            compile_source(task("1 " + prefix + suffix))

    def test_get_and_branches_use_the_same_combined_stack_limit(self):
        heavy = "1 " * (STACK_SLOTS - 1)
        with self.assertRaisesRegex(CompileError, "locals and operand stack exceed"):
            compile_source(task("1 let used " + heavy + "get used"))
        deep = "1 let item 1 1 eq if { 1 } else { " + heavy + "get item }"
        with self.assertRaisesRegex(CompileError, "locals and operand stack exceed"):
            compile_source(task(deep))

    def test_independent_frame_and_image_limits(self):
        too_many = " ".join(f"1 let item{index}" for index in range(STACK_SLOTS + 1))
        with self.assertRaisesRegex(CompileError, "local frame exceeds 4096 bytes"):
            compile_source(task(too_many))
        oversized = "1 let base get base " + "get base add " * 400 + "to_status exit"
        with self.assertRaisesRegex(CompileError, "executable exceeds"):
            compile_source(task(oversized))


if __name__ == "__main__":
    unittest.main()
