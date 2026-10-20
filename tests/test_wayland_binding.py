"""Use a real transferred listener, as Flatpak transfers one to the compositor."""
import array
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from wayland_binding import WaylandBindingError, socket_creator

SERVER = '''
import array,os,socket,sys
os.umask(0o077)
control=socket.socket(fileno=int(sys.argv[2]))
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
    listener.bind(sys.argv[1])
    listener.listen(8)
    control.sendmsg([b'R'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[listener.fileno()]))])
    control.recv(1)
control.close()
'''


@unittest.skipUnless(platform.system() == 'Linux' and os.getuid() != 0,
                     'ordinary Linux user and Unix socket credentials required')
class WaylandSocketTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='invariant-wl-', dir='/dev/shm')
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)/'listener'
        self.control, child = socket.socketpair()
        self.addCleanup(self.control.close)
        self.control.settimeout(5)
        try:
            self.child = subprocess.Popen([sys.executable, '-I', '-c', SERVER, str(self.path), str(child.fileno())],
                pass_fds=(child.fileno(),), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        finally:
            child.close()
        self.addCleanup(self.finish_child)
        data, ancillary, flags, _address = self.control.recvmsg(1, socket.CMSG_SPACE(4))
        self.assertEqual((data, flags), (b'R', 0))
        self.assertEqual(len(ancillary), 1)
        level, kind, content = ancillary[0]
        self.assertEqual((level, kind), (socket.SOL_SOCKET, socket.SCM_RIGHTS))
        descriptors = array.array('i')
        descriptors.frombytes(content)
        self.assertEqual(len(descriptors), 1)
        self.listener = socket.socket(fileno=descriptors[0])
        self.listener.set_inheritable(False)
        self.addCleanup(self.listener.close)

    def finish_child(self):
        self.control.close()
        try:
            self.child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait(timeout=2)
        self.child.stderr.close()

    def test_transferred_listener_retains_the_original_creator_credentials(self):
        self.assertNotEqual(self.child.pid, os.getpid())
        expected = self.path.stat()
        self.assertEqual(socket_creator(self.path, self.child.pid), (expected.st_dev, expected.st_ino))
        connection, _ = self.listener.accept()
        connection.close()

    def test_listener_created_by_a_different_process_is_refused(self):
        with self.assertRaisesRegex(WaylandBindingError, 'owned Flatpak process'):
            socket_creator(self.path, os.getpid())

    def test_shared_listener_permissions_are_refused(self):
        for mode in (0o770, 0o702, 0o777, 0o500):
            with self.subTest(mode=oct(mode)):
                self.path.chmod(mode)
                with self.assertRaisesRegex(WaylandBindingError, 'permissions'):
                    socket_creator(self.path, self.child.pid)

    def test_flatpak_socket_mode_keeps_connect_permission_owner_only(self):
        self.path.chmod(0o755)
        expected = self.path.stat()
        self.assertEqual(socket_creator(self.path, self.child.pid), (expected.st_dev, expected.st_ino))
        connection, _ = self.listener.accept()
        connection.close()

    def test_symlink_cannot_substitute_a_listener(self):
        alias = self.path.with_name('alias')
        alias.symlink_to(self.path)
        with self.assertRaises(WaylandBindingError):
            socket_creator(alias, self.child.pid)

    def test_regular_file_is_refused_before_connect(self):
        path = self.path.with_name('ordinary')
        path.write_bytes(b'not a socket')
        with self.assertRaises(WaylandBindingError):
            socket_creator(path, self.child.pid)

    def test_listener_from_an_exited_creator_is_refused(self):
        self.child.terminate()
        self.child.wait(timeout=2)
        with self.assertRaises((WaylandBindingError, OSError)):
            socket_creator(self.path, self.child.pid)

    def test_repeated_creator_checks_do_not_leak_kernel_process_descriptors(self):
        before = len(list(Path('/proc/self/fd').iterdir()))
        for _ in range(5):
            socket_creator(self.path, self.child.pid)
        self.assertEqual(len(list(Path('/proc/self/fd').iterdir())), before)
