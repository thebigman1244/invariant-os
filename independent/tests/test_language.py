from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from language.compiler import CompileError, HEADER, IMAGE_LIMIT, compile_source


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
