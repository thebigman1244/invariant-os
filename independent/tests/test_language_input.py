import struct
import unittest

from language.compiler import CompileError, HEADER, compile_source


def task(body):
    return f"task status {{ {body} }}"


def branch_target(code, offset):
    displacement, = struct.unpack_from("<i", code, offset)
    return offset + 4 + displacement


class InputReadTests(unittest.TestCase):
    def test_requires_three_i64_operands_and_returns_one_i64(self):
        compile_source(task("70 0 0 3 input_read add to_status exit"))
        cases = {
            "0 0 input_read": r"input_read requires i64",
            "0 0 0 eq 0 input_read": r"input_read requires i64",
            "0 0 to_status 0 input_read": r"input_read requires i64",
            "0 0 0 to_status input_read": r"input_read requires i64",
            "0 0 0 input_read exit": r"exit requires exactly one status",
        }
        for body, diagnostic in cases.items():
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(task(body))

    def test_input_read_remains_a_contextual_identifier(self):
        source = "fn input_read i64 -> i64 { return } " + task("""
            73 call input_read var input_read
            get input_read set input_read
            get input_read to_status exit
        """)
        image = compile_source(source)
        self.assertEqual(image[HEADER.size:HEADER.size + 3], b"\x48\x89\xe5")
        self.assertNotIn(b"\xb8\x0d\x00\x00\x00\xcd\x80", image)

    def test_launch_handle_is_saved_once_even_when_only_a_function_reads(self):
        source = """
            fn read_chunk i64 i64 i64 -> i64 {
                1 1 eq if { input_read } else { input_read }
                return
            }
            task status {
                9 let sentinel
                3 17 4 call read_chunk
                get sentinel add to_status exit
            }
        """
        image = compile_source(source)
        save_handle = bytes.fromhex("49 89 ff")
        use_handle = bytes.fromhex("4c 89 ff b8 0d 00 00 00 cd 80")
        self.assertEqual(image[HEADER.size:HEADER.size + 6], save_handle + b"\x48\x89\xe5")
        self.assertEqual(image.count(save_handle), 1)
        self.assertEqual(image.count(use_handle), 2)

    def test_unsigned_span_guards_branch_to_a_signed_error_before_pointer_formation(self):
        code = compile_source(task("0 0 1 input_read to_status exit"))[HEADER.size:]
        pops = bytes.fromhex("41 5a 5a 5e")
        guards = (
            bytes.fromhex("48 85 f6 0f 88"),
            bytes.fromhex("48 81 fa 00 10 00 00 0f 87"),
            bytes.fromhex("b9 00 10 00 00 48 29 d1 49 39 ca 0f 87"),
        )
        pointer = bytes.fromhex("48 81 c2 00 40 00 40")
        error = bytes.fromhex("48 c7 c0 ea ff ff ff")
        error_offset = code.index(error)
        offset = code.index(pops) + len(pops)
        for guard in guards:
            with self.subTest(guard=guard.hex()):
                self.assertEqual(code[offset:offset + len(guard)], guard)
                offset += len(guard)
                self.assertEqual(branch_target(code, offset), error_offset)
                offset += 4
        self.assertEqual(code[offset:offset + len(pointer)], pointer)
        syscall_end = code.index(b"\xcd\x80", offset) + 2
        self.assertEqual(code[syscall_end], 0xe9)
        self.assertEqual(branch_target(code, syscall_end + 1), error_offset + len(error))
        self.assertEqual(code[error_offset + len(error)], 0x50)

    def test_empty_and_invalid_spans_remain_runtime_operands(self):
        for span in ("0 4096 0", "-1 0 0", "0 4097 0", "0 4095 2", "0 0 -1",
                     "0 4294967296 0", "0 0 4294967296"):
            with self.subTest(span=span):
                compile_source(task(f"{span} input_read to_status exit"))


if __name__ == "__main__":
    unittest.main()
