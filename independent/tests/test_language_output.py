import struct
import unittest

from language.compiler import CompileError, HEADER, compile_source


def task(body):
    return f"task status {{ {body} }}"


def branch_target(code, offset):
    displacement, = struct.unpack_from("<i", code, offset)
    return offset + 4 + displacement


class OutputWriteTests(unittest.TestCase):
    def test_requires_i64_offset_and_count_and_leaves_one_i64(self):
        compile_source(task("70 0 3 output_write add to_status exit"))
        cases = {
            "output_write": r"output_write requires",
            "0 output_write": r"output_write requires",
            "0 0 eq 3 output_write": r"output_write requires",
            "0 0 0 eq output_write": r"output_write requires",
            "0 to_status 3 output_write": r"output_write requires",
            "0 3 to_status output_write": r"output_write requires",
            "0 3 output_write exit": r"exit requires exactly one status",
        }
        for body, diagnostic in cases.items():
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(task(body))

    def test_output_write_remains_a_contextual_identifier(self):
        source = "fn output_write i64 -> i64 { return } " + task("""
            73 call output_write var output_write
            get output_write set output_write
            get output_write to_status exit
        """)
        image = compile_source(source)
        self.assertEqual(image[HEADER.size:HEADER.size + 3], bytes.fromhex("48 89 e5"))
        self.assertNotIn(bytes.fromhex("b8 11 00 00 00 cd 80"), image)

    def test_output_handle_is_saved_when_only_a_function_writes(self):
        source = """
            fn write_chunk i64 i64 -> i64 {
                1 1 eq if { output_write } else { output_write }
                return
            }
            task status { 0 3 call write_chunk to_status exit }
        """
        image = compile_source(source)
        save_handle = bytes.fromhex("49 89 f6")
        use_handle = bytes.fromhex("4c 89 f7 b8 11 00 00 00 cd 80")
        self.assertEqual(image[HEADER.size:HEADER.size + 3], save_handle)
        self.assertEqual(image.count(save_handle), 1)
        self.assertEqual(image.count(use_handle), 2)

    def test_compiler_saves_both_handles_for_a_read_and_write(self):
        image = compile_source(task("0 0 3 input_read let count 0 get count output_write to_status exit"))
        self.assertEqual(image[HEADER.size:HEADER.size + 6], bytes.fromhex("49 89 ff 49 89 f6"))
        self.assertIn(bytes.fromhex("4c 89 ff b8 0d 00 00 00 cd 80"), image)
        self.assertIn(bytes.fromhex("4c 89 f7 b8 11 00 00 00 cd 80"), image)

    def test_unsigned_span_checks_precede_address_and_patch_a_negative_result(self):
        code = compile_source(task("0 1 output_write to_status exit"))[HEADER.size:]
        pops = bytes.fromhex("41 5a 5a")
        guards = (
            bytes.fromhex("48 81 fa 00 10 00 00 0f 87"),
            bytes.fromhex("b9 00 10 00 00 48 29 d1 49 39 ca 0f 87"),
        )
        address_and_syscall = bytes.fromhex("48 81 c2 00 40 00 40 48 89 d6 4c 89 d2 4c 89 f7 b8 11 00 00 00 cd 80")
        error = bytes.fromhex("48 c7 c0 ea ff ff ff")
        error_offset = code.index(error)
        offset = code.index(pops) + len(pops)
        for guard in guards:
            with self.subTest(guard=guard.hex()):
                self.assertEqual(code[offset:offset + len(guard)], guard)
                offset += len(guard)
                self.assertEqual(branch_target(code, offset), error_offset)
                offset += 4
        self.assertEqual(code[offset:offset + len(address_and_syscall)], address_and_syscall)
        jump = offset + len(address_and_syscall)
        self.assertEqual(code[jump], 0xe9)
        self.assertEqual(branch_target(code, jump + 1), error_offset + len(error))
        self.assertEqual(code[error_offset + len(error)], 0x50)

    def test_empty_and_invalid_spans_remain_runtime_operands(self):
        for span in ("4096 0", "-1 0", "4097 0", "4095 2", "0 -1",
                     "4294967296 0", "0 4294967296"):
            with self.subTest(span=span):
                compile_source(task(f"{span} output_write to_status exit"))


if __name__ == "__main__":
    unittest.main()
