"""PTY integration: real child processes, signals, resize, output and cleanup."""
import os
from pathlib import Path
import platform
import select
import shlex
import sys
import tempfile
import threading
import time
import unittest
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
if platform.system() == 'Linux':
    from terminal_pty import PtySession


@unittest.skipUnless(platform.system() == 'Linux', 'Linux PTY required')
class PtyTests(unittest.TestCase):
    def collect(self, session, timeout=3):
        output = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            select.select([session.fd], [], [], 0.05)
            data = session.read()
            if data == b'':
                break
            if data:
                output.extend(data)
        return bytes(output)

    def test_output_exit_and_utf8(self):
        session = PtySession(['/bin/sh', '-c', 'printf "café\\n"; exit 7'])
        try:
            self.assertIn('café'.encode(), self.collect(session))
        finally:
            session.close()
        self.assertEqual(session.status, 7)

    def test_input_and_terminal_detection(self):
        session = PtySession(['/bin/sh', '-c', 'test -t 0 && test -t 1; read answer; printf "answer=%s\\n" "$answer"'])
        try:
            session.write(b'hello\n')
            self.assertIn(b'answer=hello', self.collect(session))
        finally:
            session.close()

    def test_resize_and_cwd(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = PtySession(['/bin/sh', '-c', 'read ready; stty size; pwd'], Path(temporary), 91, 33)
            try:
                session.resize(120, 40)
                session.write(b'go\n')
                output = self.collect(session)
                self.assertIn(b'40 120', output)
                self.assertIn(str(Path(temporary)).encode(), output)
            finally:
                session.close()

    def test_control_c_interrupts_foreground_program(self):
        with tempfile.TemporaryDirectory() as temporary:
            rc = Path(temporary)/'bashrc'
            rc.write_text("PS1='INVARIANT_INTERRUPT_READY> '\nPROMPT_COMMAND=()\nHISTFILE=/dev/null\n")
            session = PtySession(['/bin/bash', '--noprofile', '--rcfile', str(rc), '-i'])
            def wait_output(marker):
                output = bytearray()
                deadline = time.monotonic()+5
                while time.monotonic() < deadline:
                    select.select([session.fd], [], [], .02)
                    data = session.read()
                    if data:
                        output.extend(data)
                    if marker in output:
                        return bytes(output)
                    if data == b'':
                        break
                self.fail('The terminal did not reach '+repr(marker)+': '+repr(bytes(output)))
            pin = -1
            try:
                wait_output(b'INVARIANT_INTERRUPT_READY> ')
                # Foreground process-group transfer alone can precede exec
                # and signal initialization. Wait for the program itself to
                # announce readiness with default SIGINT handling installed.
                # Split the marker so the echoed command cannot satisfy it.
                code = ('import os,signal,time;signal.signal(signal.SIGINT,signal.SIG_DFL);'
                        'print("INVARIANT_FOREGROUND_"+"READY",flush=True);time.sleep(30)')
                session.write((shlex.join([sys.executable, '-I', '-c', code])+'\n').encode())
                wait_output(b'INVARIANT_FOREGROUND_READY\r\n')
                foreground = os.tcgetpgrp(session.fd)
                self.assertNotIn(foreground, (0, session.pid))
                pin = os.pidfd_open(foreground)
                session.write(b'\x03')
                # SIGINT flushes input. A following command must wait for the
                # actual new prompt, not race the shell's interrupt handler.
                wait_output(b'INVARIANT_INTERRUPT_READY> ')
                self.assertTrue(select.select([pin], [], [], 0)[0], 'the foreground program survived Ctrl+C')
                session.write(b'printf "INTERRUPT_%s\\n" DONE\nexit\n')
                self.assertIn(b'INTERRUPT_DONE', self.collect(session))
            finally:
                if pin >= 0:
                    os.close(pin)
                session.close()
            self.assertEqual(session.status, 0)

    def test_missing_command_and_repeat_close(self):
        session = PtySession(['/no/such/program'])
        self.assertIn(b'invariant-terminal:', self.collect(session))
        session.close()
        session.close()
        self.assertEqual(session.status, 127)
        with self.assertRaises(ChildProcessError):
            os.waitpid(session.pid, os.WNOHANG)

    def test_disappearing_working_directory_reports_a_terminal_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            session = PtySession(['/usr/bin/true'], Path(temporary) / 'removed-project')
            try:
                self.assertIn(b'invariant-terminal:', self.collect(session))
            finally:
                session.close()
            self.assertEqual(session.status, 127)

    def test_close_reaps_even_a_stubborn_child(self):
        session = PtySession(['/bin/sh', '-c', 'trap "" HUP; exec sleep 30'])
        time.sleep(0.05)
        session.close()
        self.assertIsNotNone(session.status)
        with self.assertRaises(ChildProcessError):
            os.waitpid(session.pid, os.WNOHANG)

    def test_command_owns_its_controlling_terminal_and_initial_size(self):
        code = ('import os; print("OWNER",os.getsid(0)==os.getpid(),'
                'os.tcgetpgrp(0)==os.getpgrp(),os.get_terminal_size(0))')
        session = PtySession([sys.executable, '-c', code], columns=83, rows=27)
        try:
            output = self.collect(session)
            self.assertIn(b'OWNER True True', output)
            self.assertIn(b'columns=83, lines=27', output)
        finally:
            session.close()

    def test_tabs_start_while_parent_threads_are_active(self):
        stopped = threading.Event()
        worker = threading.Thread(target=stopped.wait)
        worker.start()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', DeprecationWarning)
                for _ in range(4):
                    session = PtySession(['/usr/bin/printf', 'THREAD_READY\n'])
                    try:
                        self.assertIn(b'THREAD_READY', self.collect(session))
                    finally:
                        session.close()
                    self.assertEqual(session.status, 0)
        finally:
            stopped.set()
            worker.join(timeout=1)
