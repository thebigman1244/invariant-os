import unittest

from language.compiler import CompileError, NESTING_LIMIT, compile_source, lex, lower, parse


def task(body):
    return f"task status {{ {body} }}"


class LoopTests(unittest.TestCase):
    def test_contextual_keywords_remain_usable_as_names(self):
        for word in ("var", "set", "while", "do"):
            with self.subTest(word=word):
                source = f"fn {word} -> i64 {{ 1 return }} " + task(f"""
                    call {word} var {word}
                    while {{ get {word} 2 lt }} do {{
                        get {word} 1 add set {word}
                    }}
                    get {word} to_status exit
                """)
                compile_source(source)

    def test_set_preserves_the_declared_type(self):
        cases = (
            ("1 var value 2 set value get value to_status exit", None),
            ("1 1 eq var value 2 3 eq set value get value if { 1 } else { 2 } to_status exit", None),
            ("1 to_status var value 2 to_status set value get value exit", None),
            ("1 let value 2 set value", "cannot set immutable local"),
            ("1 set value", "undefined local"),
            ("1 var value set value", "requires .*i64"),
            ("1 var value 1 to_status set value", "requires .*i64"),
            ("1 to_status var value 1 1 eq set value", "requires .*status"),
            ("1 1 eq var value 1 set value", "requires .*bool"),
            ("1 var value 2 let value", "duplicate local"),
            ("1 let value 2 var value", "duplicate local"),
            ("1 1 eq if { 1 var value } else {}", "var is only allowed at the top level"),
            ("while { 1 var value 0 1 eq } do {}", "var is only allowed at the top level"),
            ("while { 0 1 eq } do { 1 var value }", "var is only allowed at the top level"),
        )
        for body, diagnostic in cases:
            with self.subTest(body=body):
                if diagnostic:
                    with self.assertRaisesRegex(CompileError, diagnostic):
                        compile_source(task(body))
                else:
                    compile_source(task(body))

    def test_condition_and_body_must_preserve_stack_shape_and_types(self):
        compile_source(task("9 while { 0 1 eq } do { 1 add } to_status exit"))
        condition = "while condition must leave the incoming stack types followed by a bool"
        body = "while body must preserve the incoming stack types"
        cases = {
            "while { 1 } do {}": condition,
            "while { 1 0 1 eq } do {}": condition,
            "9 while { 0 eq } do {}": condition,
            "9 while { to_status 0 1 eq } do {}": condition,
            "while { 0 1 eq } do { 1 }": body,
            "9 while { 0 1 eq } do { 1 eq }": body,
            "9 while { 0 1 eq } do { to_status }": body,
        }
        for source, diagnostic in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(task(source))

    def test_while_requires_condition_and_do_blocks(self):
        cases = {
            "while 1 do {}": "expected.*after 'while'",
            "while { 0 1 eq } {}": "expected 'do' after while block",
            "while { 0 1 eq } do 1": "expected.*after 'do'",
            "while { 0 1 eq } do { 1 to_status exit }": "exit is only allowed at the top level",
        }
        for source, diagnostic in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, diagnostic):
                compile_source(task(source))

    def test_while_and_if_share_the_nesting_limit(self):
        def nested(depth):
            body = ""
            for level in range(depth - 1, -1, -1):
                if level % 2 == 0:
                    body = f"0 1 eq if {{ {body} }} else {{}}"
                else:
                    body = f"while {{ 0 1 eq }} do {{ {body} }}"
            return task(body + " 1 to_status exit")

        lower(parse(lex(nested(NESTING_LIMIT))))
        with self.assertRaisesRegex(CompileError, f"nesting exceeds {NESTING_LIMIT} levels"):
            compile_source(nested(NESTING_LIMIT + 1))

    def test_calls_in_both_loop_blocks_participate_in_cycle_detection(self):
        for loop in (
            "while { call recurse 1 eq } do {}",
            "while { 0 1 eq } do { call recurse 1 eq if {} else {} }",
        ):
            with self.subTest(loop=loop), self.assertRaisesRegex(CompileError, "recursive function"):
                compile_source(f"fn recurse -> i64 {{ {loop} 1 return }} " + task("1 to_status exit"))


if __name__ == "__main__":
    unittest.main()
