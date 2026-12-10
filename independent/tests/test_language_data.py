import unittest

from language.compiler import CompileError, HEADER, compile_source


def task(body):
    return f"task status {{ {body} }}"


class PrivateDataTests(unittest.TestCase):
    def test_data_size_and_load_are_i64_and_store_has_no_result(self):
        source = task("""
            data_size 1 sub 7 store8
            data_size 1 sub load8 1 add to_status exit
        """)
        image = compile_source(source)
        self.assertEqual(HEADER.unpack_from(image), (b"IVX1", 1, len(image), HEADER.size))
        self.assertEqual(image, compile_source(
            "task status{data_size 1 sub 7 store8 # Write one byte.\n"
            "data_size 1 sub load8 1 add to_status exit}"
        ))

    def test_new_operations_remain_contextual_after_explicit_name_tokens(self):
        for name in ("data_size", "load8", "store8"):
            source = f"fn {name} i64 -> i64 {{ return }} " + task(f"""
                1 call {name} var {name}
                get {name} 1 add set {name}
                get {name} let saved
                get saved to_status exit
            """)
            with self.subTest(name=name):
                compile_source(source)

    def test_data_operations_require_whitespace_between_words_and_values(self):
        for word in ("0load8", "data_size1", "255store8"):
            with self.subTest(word=word), self.assertRaisesRegex(CompileError, "unknown operation"):
                compile_source(task(word))

    def test_rejects_missing_and_incorrectly_typed_operands(self):
        cases = {
            "load8": r"load8.*i64",
            "1 1 eq load8": r"load8.*i64",
            "1 to_status load8": r"load8.*i64",
            "0 store8": r"store8.*i64",
            "1 1 eq 0 store8": r"store8.*i64",
            "0 1 1 eq store8": r"store8.*i64",
            "1 to_status 0 store8": r"store8.*i64",
            "0 1 to_status store8": r"store8.*i64",
            "0 1 store8 to_status exit": r"to_status requires an i64",
            "data_size exit": r"exit requires exactly one status",
            "0 load8 exit": r"exit requires exactly one status",
        }
        for source, diagnostic in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(task(source))


if __name__ == "__main__":
    unittest.main()
