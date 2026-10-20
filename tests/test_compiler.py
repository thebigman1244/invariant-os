"""Execute compiled ELF files on Linux, exercising both language frontends."""
import contextlib
import io
import os
from pathlib import Path
import platform
import selectors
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

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 writes required')
    def test_partial_output_is_not_silently_accepted_when_a_pipe_fills(self):
        import fcntl,json
        payload='café '+('x'*200000)
        with tempfile.TemporaryDirectory() as temporary:
            executable=Path(temporary)/'output check'
            write_executable(executable,compile_source('print('+json.dumps(payload)+'); print(999);'))
            read_fd,write_fd=os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                fcntl.fcntl(write_fd,fcntl.F_SETPIPE_SZ,4096)
                result=subprocess.run([str(executable)],stdout=write_fd,stderr=subprocess.PIPE,timeout=3)
                partial=os.read(read_fd,300000)
                self.assertEqual(result.returncode,74,result.stderr)
                self.assertEqual(result.stderr,b'ivc runtime: standard output could not be written\n')
                expected=(payload+'\n').encode()
                self.assertGreater(len(partial),0)
                self.assertLess(len(partial),len(expected))
                self.assertTrue(expected.startswith(partial))
                self.assertNotIn(b'999\n',partial)
            finally:
                os.close(read_fd); os.close(write_fd)
        self.assertEqual(self.execute('print("'+('x'*200000)+'");').stdout,b'x'*200000+b'\n')

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 syscall tracing required')
    def test_real_output_retries_eintr_and_a_successful_short_write(self):
        import ctypes,errno,signal,time
        libc=ctypes.CDLL(None,use_errno=True)
        libc.ptrace.argtypes=[ctypes.c_uint,ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p]
        libc.ptrace.restype=ctypes.c_long
        class Registers(ctypes.Structure):
            _fields_=[(name,ctypes.c_ulonglong) for name in
                ('r15','r14','r13','r12','rbp','rbx','r11','r10','r9','r8','rax','rcx','rdx','rsi','rdi',
                 'orig_rax','rip','cs','eflags','rsp','ss','fs_base','gs_base','ds','es','fs','gs')]
        def trace(request,pid,data=0):
            argument=ctypes.cast(ctypes.byref(data),ctypes.c_void_p) if isinstance(data,Registers) else ctypes.c_void_p(data)
            if libc.ptrace(request,pid,None,argument)==-1:
                code=ctypes.get_errno()
                raise OSError(code,os.strerror(code))
        with tempfile.TemporaryDirectory() as temporary:
            executable=Path(temporary)/'interrupted output'
            write_executable(executable,compile_source('print("Write retries café"); print(-42);'))
            child_code=('import ctypes,os,sys\n'
                'libc=ctypes.CDLL(None)\n'
                'if libc.ptrace(0,0,None,None)==-1: sys.exit(126)\n'
                'os.execv(sys.argv[1],[sys.argv[1]])\n')
            process=subprocess.Popen([sys.executable,'-I','-c',child_code,str(executable)],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL)
            try:
                def wait():
                    deadline=time.monotonic()+3
                    while time.monotonic()<deadline:
                        pid,status=os.waitpid(process.pid,os.WNOHANG)
                        if pid:
                            return status
                        time.sleep(.002)
                    self.fail('The traced native program did not stop or exit.')
                status=wait()
                if os.WIFEXITED(status) and os.WEXITSTATUS(status)==126:
                    process.returncode=126
                    if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS')=='1':
                        self.fail('Mandatory native output tracing was refused by the kernel.')
                    self.skipTest('parent-child syscall tracing is unavailable')
                self.assertTrue(os.WIFSTOPPED(status))
                trace(0x4200,process.pid,1)  # SETOPTIONS, TRACESYSGOOD
                entry=True; injected=0; pending=None
                while True:
                    trace(24,process.pid)  # SYSCALL
                    status=wait()
                    if os.WIFEXITED(status) or os.WIFSIGNALED(status):
                        process.returncode=os.waitstatus_to_exitcode(status)
                        break
                    self.assertEqual(os.WSTOPSIG(status),signal.SIGTRAP | 0x80)
                    regs=Registers(); trace(12,process.pid,regs)  # GETREGS
                    if entry:
                        pending=None
                        if regs.orig_rax==1 and regs.rdi==1 and injected<2:
                            if injected==0:
                                # Skip exactly one kernel write, then return EINTR.
                                regs.orig_rax=2**64-1
                                pending=('eintr',regs.rdx)
                            else:
                                # Write five real bytes; restore the caller's
                                # original count at syscall exit, as a short
                                # write would leave its argument register.
                                pending=('short',regs.rdx)
                                regs.rdx=5
                            trace(13,process.pid,regs)  # SETREGS
                    elif pending:
                        kind,original_count=pending
                        if kind=='eintr':
                            regs.rax=(2**64-errno.EINTR)
                        else:
                            self.assertEqual(regs.rax,5)
                            regs.rdx=original_count
                        trace(13,process.pid,regs)
                        injected+=1
                    entry=not entry
                output,errors=process.communicate(timeout=3)
                self.assertEqual(injected,2)
                self.assertEqual((process.returncode,output,errors),(0,'Write retries café\n-42\n'.encode(),b''))
            finally:
                if process.returncode is None:
                    process.kill()
                process.communicate(timeout=3)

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
        for argument in ('9' * 5000, '\u0669' * 5000):
            for source in (f'syscall {argument} 0', f'syscall 1 {argument}'):
                with self.subTest(argument=argument[:10], source=source[:20]):
                    with self.assertRaisesRegex(CompileError, '0..6'):
                        parse(source, 'low')
        for zero in ('0', '\u0660'):
            source = f'syscall {zero * 5000}39 {zero * 5000}\ndrop'
            self.assertEqual(parse(source, 'low').ops[0].arg, (39, 0))
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / 'bad syscall.ivl'
            output = Path(temporary) / 'previous build'
            output.write_bytes(b'previous executable')
            for text in ('syscall ' + '9' * 5000 + ' 0', 'syscall 1 ' + '9' * 5000):
                source.write_text(text)
                error = io.StringIO()
                with contextlib.redirect_stderr(error):
                    self.assertEqual(main(['build', str(source), '-o', str(output)]), 1)
                self.assertIn('syscall needs', error.getvalue())
                self.assertNotIn('Traceback', error.getvalue())
                self.assertEqual(output.read_bytes(), b'previous executable')

    def test_elf_permissions_and_header(self):
        binary = compile_source('print(42);')
        self.assertEqual(binary[:7], b'\x7fELF\x02\x01\x01')
        self.assertEqual(struct.unpack_from('<H', binary, 16)[0], 3)  # ET_DYN
        self.assertEqual(struct.unpack_from('<H', binary, 18)[0], 62)
        self.assertEqual(struct.unpack_from('<Q', binary, 24)[0], 4096)
        headers = [struct.unpack_from('<IIQQQQQQ', binary, 64+i*56) for i in range(3)]
        self.assertEqual([row[0] for row in headers], [1, 1, 0x6474e551])
        self.assertEqual(headers[0][2:5], (0, 0, 0))
        self.assertGreaterEqual(headers[0][5], 4096)
        self.assertLessEqual(headers[0][2]+headers[0][5], headers[1][2])
        self.assertEqual(headers[1][2], headers[1][3])
        self.assertEqual([struct.unpack_from('<I', binary, 64 + i*56 + 4)[0] for i in range(3)], [5, 6, 6])
        # Separate executable/read-only and writable/non-executable mappings.
        self.assertNotIn(7, [struct.unpack_from('<I', binary, 64 + i*56 + 4)[0] for i in range(3)])

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 mappings required')
    def test_real_code_and_data_mappings_randomize_without_a_loader(self):
        if int(Path('/proc/sys/kernel/randomize_va_space').read_text()) == 0:
            self.skipTest('the test host has address randomization disabled')
        sources = {'high': 'let anchor=42; print(anchor); while 1 {}',
                   'low': 'slot anchor\naddr anchor\nprint\nagain:\njmp again'}
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary)/'native aslr proof'
            for language, source in sources.items():
                binary = compile_source(source, language)
                write_executable(executable, binary)
                info = executable.stat()
                data_offset = struct.unpack_from('<Q', binary, 64+56+16)[0]
                addresses = set()
                for _ in range(6):
                    process = subprocess.Popen([str(executable)], stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    try:
                        with selectors.DefaultSelector() as selector:
                            selector.register(process.stdout, selectors.EVENT_READ)
                            self.assertTrue(selector.select(3), 'the native program did not start')
                        output = process.stdout.readline()
                        rows = [line.split(maxsplit=5) for line in Path(f'/proc/{process.pid}/maps').read_text().splitlines()]
                        mappings = [row for row in rows if int(row[4]) == info.st_ino
                            and tuple(int(value,16) for value in row[3].split(':')) == (os.major(info.st_dev),os.minor(info.st_dev))]
                        self.assertEqual(len(mappings), 2)
                        self.assertEqual([row[1] for row in mappings], ['r-xp','rw-p'])
                        code, data = [int(row[0].split('-')[0],16) for row in mappings]
                        self.assertEqual(data-code, data_offset)
                        self.assertEqual(output, b'42\n' if language == 'high' else str(data).encode()+b'\n')
                        self.assertTrue(all('x' not in row[1] for row in rows if len(row)>5 and row[5]=='[stack]'))
                        self.assertTrue(all(row in mappings for row in rows if int(row[4]) != 0))
                        addresses.add(code)
                    finally:
                        process.kill()
                        process.communicate(timeout=3)
                self.assertGreater(len(addresses), 1, language+' kept a fixed load address')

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
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary)/'source.iv', Path(temporary)/'program'
            output.write_bytes(b'previous executable')
            for data in (b' '*1048577,b'print(1);\xff'):
                source.write_bytes(data)
                with contextlib.redirect_stderr(io.StringIO()) as diagnostic:
                    self.assertEqual(main(['build',str(source),'-o',str(output)]),1)
                self.assertNotIn('Traceback',diagnostic.getvalue())
                self.assertEqual(output.read_bytes(),b'previous executable')
            source.write_bytes('print("café");\r\n'.encode('utf-8'))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['check',str(source)]),0)
            if sys.platform=='linux':
                source.unlink(); os.mkfifo(source)
                result=subprocess.run([sys.executable,str(ROOT/'app/ivcompiler.py'),
                    'build',str(source),'-o',str(output)],capture_output=True,text=True,timeout=3)
                self.assertEqual(result.returncode,1)
                self.assertIn('source must be a regular file',result.stderr)
                self.assertNotIn('Traceback',result.stderr)
                self.assertEqual(output.read_bytes(),b'previous executable')
                result=subprocess.run([sys.executable,str(ROOT/'app/ivcompiler.py'),
                    'check','/dev/zero'],capture_output=True,text=True,timeout=3)
                self.assertEqual(result.returncode,1)
                self.assertIn('source must be a regular file',result.stderr)

    @unittest.skipUnless(NATIVE, 'native execution requires Linux x86-64')
    def test_run_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)/'loop.iv'
            source.write_text('while 1 {}')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['run', str(source), '--timeout', '0.05']), 124)
