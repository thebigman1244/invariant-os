"""Execute generated calls and frames; reject invalid function control flow."""
import contextlib
import io
import json
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'app'))
from ivcompiler import compile_source, main, write_executable
from ivsyntax import CompileError, MAX_CALL_DEPTH, parse

NATIVE = platform.system() == 'Linux' and platform.machine() in ('x86_64', 'amd64')


class FunctionSyntaxTests(unittest.TestCase):
    def test_forward_signatures_and_separate_frame_storage(self):
        program = parse('let x=9; print(sum(4, 5)); fn sum(a: i64, b): i64 { let x=a+b; return x; }', 'high')
        self.assertEqual(program.functions['sum'].arity, 2)
        self.assertEqual(len(program.functions['sum'].variables), 3)
        self.assertFalse(set(program.variables) & set(program.functions['sum'].variables))
        self.assertEqual(program.ops[4].name, 'call')
        self.assertTrue(compile_source('fn answer() { return 42; } print(answer());').startswith(b'\x7fELF'))

    def test_high_bad_signatures_and_scope_have_useful_errors(self):
        cases = [
            ('fn f(a,a) {return a;}', 'duplicate parameter'),
            ('fn f() {} fn f() {}', 'duplicate function'),
            ('fn f(a) {} f();', 'expects 1 arguments, got 0'),
            ('fn f() {} f(1);', 'expects 0 arguments, got 1'),
            ('print(absent(1));', 'unknown function absent'),
            ('let secret=1; fn f() {return secret;}', 'unknown variable'),
            ('fn f(a) {} print(a);', 'unknown variable'),
            ('fn f() {fn g() {}}', 'top level'),
            ('if 1 {fn f() {}}', 'top level'),
            ('fn f(a: text) {}', "expected 'i64'"),
            ('fn f() {return 0;} f(1,);', 'i64 expression'),
        ]
        for source, message in cases:
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, message):
                parse(source, 'high')

    def test_low_rejects_bad_returns_calls_and_cross_function_jumps(self):
        cases = [
            ('ret', 'ret requires a function'),
            ('fn f 0\npush 1', 'needs end'),
            ('fn f 0\nfn g 0\nend\nend', 'cannot be nested'),
            ('fn f 0\npush 1\nend', 'fall past its return'),
            ('fn f 0\nret\nend', 'stack underflow'),
            ('fn f 1\npush 1\nret\nend', 'unused stack values'),
            ('call unknown', 'unknown function'),
            ('fn f 2\nadd\nret\nend\npush 1\ncall f', 'stack underflow'),
            ('fn f 0\njmp outside\nend\noutside:', 'unknown label outside'),
            ('fn f 0\ninside:\npush 1\nret\nend\njmp inside', 'unknown label inside'),
            ('fn f 0\npush 0\nret\nend\nfn f 0\npush 0\nret\nend', 'duplicate function'),
            ('fn unused 0\ncall missing\nret\nend', 'unknown function missing'),
            ('fn f 0\nslot x\npush 0\nret\nend\ntext x "conflict"', 'duplicate data symbol'),
            ('text x "conflict"\nfn f 0\nslot x\npush 0\nret\nend', 'duplicate data symbol'),
        ]
        for source, message in cases:
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, message):
                parse(source, 'low')

    def test_limits_cover_arguments_functions_and_whole_frames(self):
        for language, source in (
            ('high', 'fn f('+','.join('p'+str(i) for i in range(65))+') {}'),
            ('low', 'fn f 65\nret\nend'),
        ):
            with self.subTest(language=language), self.assertRaisesRegex(CompileError, 'at most 64 arguments'):
                parse(source, language)
        with self.assertRaisesRegex(CompileError, '1024-function limit'):
            parse('\n'.join(f'fn f{i}() {{}}' for i in range(1025)), 'high')
        source = 'fn f() {'+''.join(f'let v{i}=0;' for i in range(4096))+'return 1;}'
        with self.assertRaisesRegex(CompileError, '4096-value limit'):
            parse(source, 'high')
        with self.assertRaises(CompileError):
            parse('fn f '+'9'*5000+'\nend', 'low')
        source='fn f '+'0'*5000+'1\nret\nend\npush 42\ncall f\nprint'
        self.assertEqual(parse(source,'low').functions['f'].arity,1)

    def test_invalid_function_build_preserves_previous_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, binary = Path(temporary)/'bad.iv', Path(temporary)/'previous'
            source.write_text('fn f(a) { return a; } print(f());', encoding='utf-8')
            binary.write_bytes(b'previous complete build')
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(main(['build',str(source),'-o',str(binary)]),1)
            self.assertIn('expects 1 arguments',error.getvalue())
            self.assertNotIn('Traceback',error.getvalue())
            self.assertEqual(binary.read_bytes(),b'previous complete build')

    def test_ir_exposes_entry_and_forward_function_bodies_with_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'functions.iv'
            source.write_text('print(sum(20,22)); fn sum(a,b){return a+b;}',encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(['ir',str(source)]),0)
            report=json.loads(output.getvalue())
            self.assertEqual((report['format'],report['function_abi']),(1,1))
            self.assertEqual(report['functions']['sum']['arity'],2)
            self.assertEqual(len(report['functions']['sum']['locals']),2)
            self.assertFalse(report['functions']['sum']['stack_arguments'])
            self.assertTrue(any(op['op']=='call' and op['arg']==['sum',2] for op in report['entry']))
            self.assertTrue(any(op['op']=='ret' for op in report['functions']['sum']['ops']))


@unittest.skipUnless(NATIVE, 'generated function execution requires Linux x86-64')
class NativeFunctionTests(unittest.TestCase):
    def execute(self, source, language='high'):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'native calls with spaces'
            write_executable(path,compile_source(source,language))
            return subprocess.run([str(path)],capture_output=True,timeout=3)

    def test_high_recursive_locals_parameters_and_pending_operands(self):
        source = '''
        let keep=123;
        fn factorial(n:i64):i64 {
            let saved=n;
            if n<=1 { return 1; }
            let child=factorial(n-1);
            return saved*child;
        }
        fn sum(a,b) { return a+b; }
        print(7+sum(factorial(5), factorial(4))*2);
        print(factorial(10)); print(keep);
        '''
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout,result.stderr),(0,b'295\n3628800\n123\n',b''))

    def test_mutual_recursion_forward_calls_and_early_returns(self):
        source = '''
        print(even(20)); print(odd(20)); print(odd(21));
        fn odd(n) { if n==0 {return 0;} return even(n-1); }
        fn even(n) { if n==0 {return 1;} return odd(n-1); }
        '''
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout),(0,b'1\n0\n1\n'))

    def test_zero_argument_calls_statement_calls_and_fallthrough_zero(self):
        source='fn emit() {print("café");} fn answer(){return 42;} emit(); print(emit()+answer()); return 9;'
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout),(9,'café\ncafé\n42\n'.encode()))

    def test_each_frame_owns_its_mutable_variables_and_nested_scope(self):
        source='''
        fn accumulate(n) {
            let original=n; n=n+100;
            if original==0 {return n;}
            let child=accumulate(original-1);
            if 1 {let n=900; print(n);}
            return child+n;
        }
        print(accumulate(3)); print(accumulate(1));
        '''
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout),(0,b'900\n900\n900\n406\n900\n201\n'))

    def test_low_recursive_operand_arguments(self):
        source='''
        fn fib 1
        dup
        push 2
        lt
        jz recurse
        ret
        recurse:
        dup
        push 1
        sub
        call fib
        swap
        push 2
        sub
        call fib
        add
        ret
        end
        push 10
        call fib
        print
        '''
        result=self.execute(source,'low')
        self.assertEqual((result.returncode,result.stdout),(0,b'55\n'))

    def test_low_recursive_local_slots_shadow_globals_and_start_zeroed(self):
        source='''
        slot keep
        push 999
        store keep
        fn sum 1
        slot keep
        load keep
        print
        dup
        store keep
        push 0
        eq
        jz more
        push 0
        ret
        more:
        load keep
        push 1
        sub
        call sum
        addr keep
        read64
        add
        ret
        end
        push 3
        call sum
        print
        load keep
        print
        '''
        result=self.execute(source,'low')
        self.assertEqual((result.returncode,result.stdout),(0,b'0\n0\n0\n0\n6\n999\n'))

    def test_low_labels_are_local_to_each_function(self):
        source='''
        fn main 0
        jmp done
        done:
        push 41
        ret
        end
        fn second 1
        jmp done
        done:
        push 1
        add
        ret
        end
        jmp done
        done:
        call main
        call second
        print
        '''
        result=self.execute(source,'low')
        self.assertEqual((result.returncode,result.stdout),(0,b'42\n'))

    def test_call_depth_limit_is_controlled_and_counts_active_frames(self):
        for language, source in (
            ('high','fn again(n){return again(n+1);} print(again(0));'),
            ('low','fn again 0\ncall again\nret\nend\ncall again\nprint'),
        ):
            with self.subTest(language=language):
                result=self.execute(source,language)
                self.assertEqual((result.returncode,result.stdout,result.stderr),
                    (70,b'',f'ivc runtime: call depth exceeds {MAX_CALL_DEPTH}\n'.encode()))
        source='fn descend(n){if n==1 {return 42;} return descend(n-1);} print(descend(128)); print(descend(128));'
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout),(0,b'42\n42\n'))

    def test_many_arguments_keep_source_order_and_survive_nested_calls(self):
        params=','.join('a'+str(i) for i in range(64))
        args=','.join(str(i) for i in range(64))
        source=f'fn combine({params}){{return a0+a31*100+a63*10000;}} print(7+combine({args}));'
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stdout),(0,b'633107\n'))

    def test_random_call_graph_matches_independent_integer_calculation(self):
        randomizer=random.Random(71839)
        definitions=['fn f0(x){return x;}']
        expected=[lambda x:x]
        output=[]
        for i in range(1,30):
            a,b=randomizer.randrange(i),randomizer.randrange(i)
            c=randomizer.randrange(-9,10)
            definitions.append(f'fn f{i}(x){{let old=x; return f{a}(x)+f{b}(old)+{c};}}')
            def calculate(x,a=a,b=b,c=c):
                return (expected[a](x)+expected[b](x)+c+2**63)%2**64-2**63
            expected.append(calculate)
            output.append(expected[i](i-15))
        source='\n'.join(definitions)+''.join(f'print(f{i}({i-15}));' for i in range(1,30))
        result=self.execute(source)
        self.assertEqual((result.returncode,result.stderr),(0,b''))
        self.assertEqual(result.stdout,b''.join(str(value).encode()+b'\n' for value in output))

    def test_arithmetic_inside_functions_retains_checked_failures_and_wrapping(self):
        result=self.execute('fn f(x){return x+1;} print(f(9223372036854775807));')
        self.assertEqual((result.returncode,result.stdout),(0,b'-9223372036854775808\n'))
        for source in ('fn f(x){return 7/x;} print(f(0));',
                       'fn f(x){return -9223372036854775808/x;} print(f(-1));'):
            with self.subTest(source=source):
                result=self.execute(source)
                self.assertEqual(result.returncode,70)
                self.assertIn(b'division by zero or signed division overflow',result.stderr)

    def test_shipped_function_examples_execute_in_both_languages(self):
        for suffix,language in (('iv','high'),('ivl','low')):
            with self.subTest(language=language):
                source=(ROOT/'examples'/('functions.'+suffix)).read_text(encoding='utf-8')
                result=self.execute(source,language)
                self.assertEqual((result.returncode,result.stdout,result.stderr),(0,b'720\n',b''))
