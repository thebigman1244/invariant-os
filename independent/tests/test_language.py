from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from language.compiler import CompileError, HEADER, IMAGE_LIMIT, NESTING_LIMIT, compile_source


class CompilerTests(unittest.TestCase):
    def test_image_is_deterministic_and_position_independent(self):
        source = "task status { 6 7 mul # proof runs natively\n to_status exit }"
        image = compile_source(source)
        self.assertEqual(image, compile_source("task status{6 7 mul to_status exit}"))
        self.assertEqual(HEADER.unpack_from(image), (b"IVX1", 1, len(image), 16))
        self.assertLessEqual(len(image), IMAGE_LIMIT)
        self.assertIn(bytes.fromhex("48 0f af c1"), image)
        self.assertIn(bytes.fromhex("b8 01 00 00 00 cd 80"), image)

    def test_overflow_and_range_branches_target_status_255(self):
        image = compile_source("task status {9223372036854775807 1 add to_status exit}")
        trap = bytes.fromhex("bf ff 00 00 00 b8 01 00 00 00 cd 80")
        for opcode in (bytes.fromhex("0f 80"), bytes.fromhex("0f 87")):
            offset = image.index(opcode) + len(opcode)
            displacement, = struct.unpack_from("<i", image, offset)
            target = offset + 4 + displacement
            self.assertEqual(image[target:target + len(trap)], trap)

    def test_valid_i64_bounds_and_native_subtraction(self):
        image = compile_source("task status {-9223372036854775808 -9223372036854775808 sub to_status exit}")
        self.assertIn(struct.pack("<q", -(1 << 63)), image)
        self.assertIn(bytes.fromhex("48 29 c8"), image)

    def test_syntax_and_types(self):
        cases = {
            "": "expected 'task'",
            "task{}": "expected 'status'",
            "task status {": "expected '}'",
            "task status {1 to_status exit}x": "expected end of source",
            "task status {1-2}": "unknown operation",
            "task status {1 add}": "two i64 operands",
            "task status {1 to_status 2 mul}": "two i64 operands",
            "task status {1 to_status to_status}": "requires an i64",
            "task status {1 exit}": "exactly one status",
            "task status {1 2 to_status exit}": "exactly one status",
            "task status {1 to_status exit 2}": "operation after exit",
            "task status {1 to_status}": "must end with exit",
            "task status {9223372036854775808}": "does not fit i64",
            "task status {-9223372036854775809}": "does not fit i64",
            "task status {" + "9" * 5000 + "}": "does not fit i64",
        }
        for source, message in cases.items():
            with self.subTest(source=source[:80]), self.assertRaisesRegex(CompileError, message):
                compile_source(source)

    def test_comparisons_encode_signed_i64_and_push_a_boolean(self):
        for name, condition in (("eq", 0x94), ("ne", 0x95), ("lt", 0x9c),
                                ("le", 0x9e), ("gt", 0x9f), ("ge", 0x9d)):
            with self.subTest(name=name):
                source = f"task status {{-3 2 {name} if {{73}} else {{1}} to_status exit}}"
                image = compile_source(source)
                comparison = bytes.fromhex("59 58 48 39 c8 0f") + bytes((condition, 0xc0))
                self.assertIn(comparison + bytes.fromhex("0f b6 c0 50"), image)

    def test_conditional_jumps_target_the_alternative_and_join(self):
        image = compile_source("task status {7 9 lt if {73} else {1} to_status exit}")
        false_jump = image.index(bytes.fromhex("58 48 85 c0 0f 84")) + 6
        false_distance, = struct.unpack_from("<i", image, false_jump)
        true_start = false_jump + 4
        self.assertEqual(image[true_start:true_start + 11],
                         b"\x48\xb8" + struct.pack("<q", 73) + b"\x50")
        join_jump = true_start + 11
        self.assertEqual(image[join_jump], 0xe9)
        join_distance, = struct.unpack_from("<i", image, join_jump + 1)
        false_start = false_jump + 4 + false_distance
        self.assertEqual(false_start, join_jump + 5)
        self.assertEqual(image[false_start:false_start + 11],
                         b"\x48\xb8" + struct.pack("<q", 1) + b"\x50")
        self.assertEqual(join_jump + 5 + join_distance, false_start + 11)

    def test_nested_conditionals_share_branch_types_and_existing_operands(self):
        source = """task status {
            70 -1 3 lt if {
                3 3 eq if {3 add to_status} else {2 add to_status}
            } else {
                1 add to_status
            }
            exit
        }"""
        compile_source(source)
        compile_source("task status {42 1 1 eq if {} else {} to_status exit}")
        compile_source("task status {1 1 eq if {3 4 ne} else {3 4 gt} "
                       "if {73} else {1} to_status exit}")

    def test_conditional_syntax_and_type_errors(self):
        cases = {
            "1 if {1} else {2}": "requires a bool",
            "1 to_status if {} else {}": "requires a bool",
            "1 lt": "two i64 operands",
            "1 1 eq 2 lt": "two i64 operands",
            "1 1 eq 2 add": "two i64 operands",
            "1 1 eq to_status": "requires an i64",
            "1 1 eq if {1} else {}": "same stack types",
            "1 1 eq if {1} else {1 to_status}": "same stack types",
            "1 1 eq if {1 2} else {1 to_status 2}": "same stack types",
            "1 1 eq if {1} else {add}": "two i64 operands",
            "1 1 eq if {1 to_status exit} else {}": "only allowed at the top level",
            "1 1 eq if {} else {1 to_status exit}": "only allowed at the top level",
            "1 1 eq if {1 to_status} else {2 to_status}": "must end with exit",
            "1 to_status exit 1 1 eq if {} else {}": "operation after exit",
            "1 1 eq if 1 else {2}": r"expected '\{' after 'if'",
            "1 1 eq if {1}": "expected 'else'",
            "1 1 eq if {1} else 2": r"expected '\{' after 'else'",
            "1 1 eq if {1} else {2": r"expected '\}'",
            "1 1 eq else {}": "unexpected 'else'",
            "1 1 eq {1}": r"unexpected '\{'",
        }
        for body, message in cases.items():
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                closing = "" if body.endswith("else {2") else "}"
                compile_source("task status {" + body + closing)

    def test_conditional_error_location(self):
        source = "task status {\n    1 2 lt\n    if {1} else {}\n}"
        with self.assertRaisesRegex(CompileError, r"^3:5: if and else"):
            compile_source(source)

    def test_conditional_limits_cover_both_branches(self):
        def nested(depth):
            return "task status {" + "1 1 eq if {" * depth + "1 " + "} else {1}" * depth + " to_status exit}"

        compile_source(nested(NESTING_LIMIT))
        with self.assertRaisesRegex(CompileError, "conditional nesting exceeds"):
            compile_source(nested(NESTING_LIMIT + 1))
        with self.assertRaisesRegex(CompileError, "operand stack exceeds"):
            compile_source("task status {1 1 eq if {1} else {" + "1 " * 513 + "} to_status exit}")
        balanced_branch = "1 " + "1 add " * 90
        source = f"task status {{1 1 eq if {{{balanced_branch}}} else {{{balanced_branch}}} to_status exit}}"
        with self.assertRaisesRegex(CompileError, "executable exceeds"):
            compile_source(source)

    def test_program_limits(self):
        stack = "task status {" + "1 " * 513 + "}"
        with self.assertRaisesRegex(CompileError, "operand stack exceeds"):
            compile_source(stack)
        image = "task status {1 " + "1 add " * 400 + "to_status exit}"
        with self.assertRaisesRegex(CompileError, "executable exceeds"):
            compile_source(image)

    def test_cli_keeps_prior_output_on_error(self):
        compiler = Path(__file__).resolve().parents[1] / "language" / "compiler.py"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.iv"
            output = Path(directory) / "output.ivx"
            command = [sys.executable, compiler, source, output]
            source.write_text("task status {1 to_status exit}", encoding="utf-8")
            subprocess.run(command, check=True)
            image = output.read_bytes()
            invalid = "task status { exit }"
            source.write_text(invalid, encoding="utf-8")
            process = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(process.returncode, 1)
            self.assertIn("exit requires exactly one status operand", process.stderr)
            self.assertEqual(output.read_bytes(), image)
            self.assertEqual(source.read_text(encoding="utf-8"), invalid)


if __name__ == "__main__":
    unittest.main()
