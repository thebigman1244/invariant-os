"""Execute compiled ELF files on Linux, exercising both language frontends."""
import contextlib
import io
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from ivcompiler import compile_source, main, write_executable
from ivsyntax import CompileError, parse

NATIVE = platform.system() == 'Linux' and platform.machine() in ('x86_64', 'amd64')


class CompilerTests(unittest.TestCase):
    def execute(self, source, language='high'):
        if not NATIVE:
            self.skipTest('native execution requires Linux x86-64')
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / 'program with spaces'
            write_executable(executable, compile_source(source, language))
            return subprocess.run([str(executable)], capture_output=True, timeout=3)

    def test_native_arithmetic_and_precedence(self):
        result = self.execute('let x: i64 = 6 * 7; print(x); print(2 + 3 * 4); return 9;')
        self.assertEqual((result.returncode, result.stdout), (9, b'42\n14\n'))

    def test_loop_and_mutable_variables(self):
        result = self.execute('let i=1; let sum=0; while i<=100 {sum=sum+i; i=i+1;} print(sum);')
        self.assertEqual((result.returncode, result.stdout), (0, b'5050\n'))

    def test_if_else_and_shadowing(self):
        source = 'let x=42; if x==42 {let x=7; print(x);} else {print(9);} print(x); if 0 {print(1);} else {print(2);}'
        self.assertEqual(self.execute(source).stdout, b'7\n42\n2\n')

    def test_signed_limits_and_wrapping(self):
        result = self.execute('print(-9223372036854775808); print(9223372036854775807); print(9223372036854775807+1); print(0);')
        self.assertEqual(result.stdout, b'-9223372036854775808\n9223372036854775807\n-9223372036854775808\n0\n')

    def test_comparisons_and_negative_division(self):
        source = 'print(-7/3); print(-7%3); print(!0); print(!1); print(-2<1); print(3>2); print(2>=2); print(2!=2); print(3<=2); print(-(2+3));'
        self.assertEqual(self.execute(source).stdout, b'-2\n-1\n1\n0\n1\n1\n1\n0\n0\n-5\n')

    def test_utf8_and_escape_sequences(self):
        self.assertEqual(self.execute('print("hello café 🌍\\tworld");').stdout, 'hello café 🌍\tworld\n'.encode())

    def test_arithmetic_errors_have_controlled_exit(self):
        for expression in ('1/0', '1%0', '-9223372036854775808/-1', '-9223372036854775808%-1'):
            with self.subTest(expression=expression):
                result = self.execute(f'print({expression});')
                self.assertEqual(result.returncode, 70)
                self.assertIn(b'ivc runtime:', result.stderr)

    def test_low_stack_and_memory(self):
        result = self.execute('slot answer\npush 40\npush 2\nadd\nstore answer\naddr answer\nread64\nprint\naddr answer\npush 99\nwrite64\nload answer\nprint\npush 0\nexit', 'low')
        self.assertEqual((result.returncode, result.stdout), (0, b'42\n99\n'))

    def test_low_direct_syscall(self):
        source = 'text message "hello\\n"\npush 1\naddr message\npush 6\nsyscall 1 3\ndrop\npush 0\nexit'
        result = self.execute(source, 'low')
        self.assertEqual((result.returncode, result.stdout), (0, b'hello\n'))

    def test_low_branch_loop(self):
        source = 'slot n\npush 3\nstore n\nagain:\nload n\ndup\nprint\npush 1\nsub\ndup\nstore n\njz end\njmp again\nend:\npush 0\nexit'
        self.assertEqual(self.execute(source, 'low').stdout, b'3\n2\n1\n')

    def test_low_swap(self):
        self.assertEqual(self.execute('push 5\npush 9\nswap\nsub\nprint', 'low').stdout, b'4\n')

    def test_high_diagnostics(self):
        cases = {'print(missing);': 'unknown variable', 'let x=1; let x=2;': 'duplicate declaration',
                 'let x=x;': 'unknown variable', 'if 1 {let x=1;} print(x);': 'unknown variable',
                 'let x=;': 'expression', 'print(1)': 'expected', 'let if=1;': 'variable name',
                 'print(9223372036854775808);': 'range', 'print(-9223372036854775809);': 'range',
                 'print("bad\\q");': 'string literal', 'print(@);': 'unexpected character'}
        for source, expected in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, expected):
                parse(source, 'high')

    def test_low_diagnostics_and_control_flow_stack_validation(self):
        cases = {'add': 'underflow', 'jmp missing': 'unknown label', 'a:\na:': 'duplicate label',
                 'load unknown': 'unknown slot', 'addr missing': 'unknown data',
                 'slot a\nslot a': 'duplicate data', 'push 1\npush 0\nexit': 'unused stack',
                 'push 1\njz end\npush 2\nend:\npush 0\nexit': 'stack',
                 'a:\npush 1\njmp a': 'inconsistent stack', 'syscall 1 7': '0..6',
                 'push -9223372036854775809': 'range', 'nonsense': 'invalid low-level'}
        for source, expected in cases.items():
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, expected):
                parse(source, 'low')

    def test_elf_permissions_and_header(self):
        binary = compile_source('print(42);')
        self.assertEqual(binary[:7], b'\x7fELF\x02\x01\x01')
        self.assertEqual(struct.unpack_from('<H', binary, 18)[0], 62)
        self.assertEqual([struct.unpack_from('<I', binary, 64 + i*56 + 4)[0] for i in range(3)], [5, 6, 6])
        # Separate executable/read-only and writable/non-executable mappings.
        self.assertNotIn(7, [struct.unpack_from('<I', binary, 64 + i*56 + 4)[0] for i in range(3)])

    def test_compile_failure_preserves_previous_binary(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary)/'bad.iv', Path(temporary)/'program'
            source.write_text('print(missing);')
            output.write_bytes(b'old binary')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['build', str(source), '-o', str(output)]), 1)
            self.assertEqual(output.read_bytes(), b'old binary')

    def test_source_cannot_be_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/'a.iv'
            source.write_text('print(42);')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['build', str(source), '-o', str(source)]), 1)
            self.assertEqual(source.read_text(), 'print(42);')

    def test_large_and_deep_sources_fail_cleanly(self):
        for source in (' '*1048577, 'print(' + '('*2000 + '1' + ')'*2000 + ');'):
            with self.assertRaises(CompileError):
                parse(source, 'high')

    @unittest.skipUnless(NATIVE, 'native execution requires Linux x86-64')
    def test_run_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/'loop.iv'
            source.write_text('while 1 {}')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['run', str(source), '--timeout', '0.05']), 124)
