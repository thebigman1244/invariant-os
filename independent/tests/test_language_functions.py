import struct
import unittest

from language.compiler import CompileError, HEADER, STACK_SLOTS, compile_source, lex, lower, parse


class FunctionTests(unittest.TestCase):
    def test_direct_calls_argument_order_and_return_stack_cleanup(self):
        source = """
            fn reduce i64 i64 -> i64 { sub return }
            task status { 7 3 call reduce to_status exit }
        """
        image = compile_source(source)
        self.assertEqual(HEADER.unpack_from(image), (b"IVX1", 1, len(image), HEADER.size))
        call = HEADER.size + 22
        self.assertEqual(image[call], 0xe8)
        displacement, = struct.unpack_from("<i", image, call + 1)
        function = call + 5 + displacement
        self.assertEqual(image[function:function + 16],
                         bytes.fromhex("55 48 89 e5 ff b5 18 00 00 00 ff b5 10 00 00 00"))
        self.assertIn(bytes.fromhex("58 c9 c2 10 00"), image[function:])
        self.assertIn(bytes.fromhex("58 c9 c3"),
                      compile_source("fn get_value -> i64 { 1 return } task status { call get_value to_status exit }"))

    def test_compiles_forward_calls_typed_locals_and_duplicate_local_names_across_functions(self):
        source = """
            fn build i64 i64 -> status {
                call subtract to_status let answer
                get answer return
            }
            fn subtract i64 i64 -> i64 {
                sub let answer
                get answer return
            }
            fn choose bool -> bool { return }
            task status {
                70 let answer
                get answer 73 lt call choose if {
                    75 2 call build
                } else {
                    1 to_status
                }
                exit
            }
        """
        self.assertEqual(compile_source(source), compile_source(source))

    def test_new_operation_words_still_work_as_legacy_local_names(self):
        source = "task status { 73 let call get call let return get return let fn get fn to_status exit }"
        compile_source(source)

    def test_function_signature_call_and_exit_diagnostics(self):
        cases = {
            "fn": "invalid function name",
            "fn sum i64 { 1 return }": "expected a parameter type",
            "fn sum -> bytes { 1 return }": "expected a function result type",
            "fn sum -> i64 return": "expected .* after function signature",
            "fn 1sum -> i64 { 1 return }": "invalid function name",
            "fn call -> i64 { 1 return }": "function name 'call' is reserved",
            "fn sum -> i64 {1 return} fn sum -> i64 {2 return}": "duplicate function",
            "fn sum -> i64 {1} task status {1 to_status exit}": "function must end with return",
            "fn sum -> i64 {1 to_status return} task status {1 to_status exit}": "requires exactly one i64",
            "fn sum i64 -> i64 {1 return} task status {1 to_status exit}": "requires exactly one i64",
            "fn sum -> i64 {1 return 2} task status {1 to_status exit}": "operation after return",
            "fn sum -> i64 {1 to_status exit} task status {1 to_status exit}": "exit is only allowed in the task",
            "fn sum -> i64 {1 1 eq if {1 return} else {2} return} task status {1 to_status exit}":
                "return is only allowed at a function's top level",
            "task status {1 return}": "return is only allowed at a function's top level",
            "task status {call missing to_status exit}": "undefined function",
            "task status {call }": "expected a function name",
            "task status {1 to_status exit} fn late -> i64 {1 return}": "expected end of source",
            "fn f i64 -> i64 {return} task status {call f to_status exit}": "requires operands of type i64",
            "fn f bool i64 -> i64 {let num let flag get num return} "
            "task status {1 1 1 eq call f to_status exit}": "requires operands of type bool i64",
        }
        for source, diagnostic in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(source)

    def test_rejects_recursive_cycles_even_when_functions_are_not_called(self):
        for functions in (
            "fn one -> i64 {call one return}",
            "fn one -> i64 {call two return} fn two -> i64 {call one return}",
            "fn one -> i64 {1 1 eq if {2} else {call one} return}",
        ):
            with self.subTest(functions=functions), self.assertRaisesRegex(CompileError, "recursive function"):
                compile_source(functions + " task status {1 to_status exit}")

    def test_checks_combined_nested_stack_at_exact_boundary(self):
        leaf = "fn leaf -> i64 {" + "1 " * 350 + "add " * 349 + "return}"
        middle = "fn middle -> i64 {" + "1 " * 100 + "call leaf " + "add " * 100 + "return}"
        # leaf costs 352 slots, middle 454. The task can retain 58.
        within = leaf + middle + "task status {" + "1 " * 58 + "call middle " + "add " * 58 + "to_status exit}"
        lower(parse(lex(within)))
        with self.assertRaisesRegex(CompileError, "call chain exceeds 4096 stack bytes"):
            compile_source(within.replace("task status {", "task status {1 ", 1).replace("to_status", "add to_status"))

    def test_counts_original_arguments_and_callee_copies_together(self):
        def many_arguments(count):
            return ("fn add_many " + "i64 " * count + "-> i64 {" + "add " * (count - 1) + "return}"
                    + "task status {" + "1 " * count + "call add_many to_status exit}")

        lower(parse(lex(many_arguments(STACK_SLOTS // 2 - 1))))
        with self.assertRaisesRegex(CompileError, "call chain exceeds"):
            compile_source(many_arguments(STACK_SLOTS // 2))

    def test_checks_full_linked_image_even_for_unreferenced_functions(self):
        functions = " ".join(f"fn f{i} -> i64 {{1 return}}" for i in range(250))
        with self.assertRaisesRegex(CompileError, "executable exceeds"):
            compile_source(functions + " task status {1 to_status exit}")


if __name__ == "__main__":
    unittest.main()
