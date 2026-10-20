"""Exercise private programming projects inside the managed Terminal VM gate."""
from pathlib import Path
import errno
import os
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time


def wait_for_window_exposed(window, message='Native Wayland window was not exposed', *, timeout=5):
    """Pump real GUI events until exposure is confirmed, within a fixed bound."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    deadline = time.monotonic()+timeout
    while True:
        app.processEvents()
        handle = window.windowHandle()
        if window.isVisible() and handle is not None and handle.isExposed():
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(message)
        time.sleep(.01)


def check_host_integrations(*, project_session: bool = False) -> None:
    """Attempt real host-service connections from the approved app instance."""
    for name, minor in (('null', 3), ('zero', 5), ('random', 8), ('urandom', 9)):
        descriptor = os.open('/dev/'+name, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(1, minor):
                raise RuntimeError('an expected private pseudo-device is invalid')
        finally:
            os.close(descriptor)
    for path, kind in (('/run/systemd/journal/socket', socket.SOCK_DGRAM),
                       ('/run/systemd/journal/stdout', socket.SOCK_STREAM),
                       ('/run/systemd/journal/dev-log', socket.SOCK_DGRAM),
                       ('/dev/log', socket.SOCK_DGRAM)):
        if os.path.lexists(path):
            raise RuntimeError('a host journal path is visible in the managed session')
        with socket.socket(socket.AF_UNIX, kind) as connection:
            connection.settimeout(1)
            try:
                connection.connect(path)
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.EPERM):
                    raise RuntimeError('the host-service refusal was not an isolation denial') from error
            else:
                raise RuntimeError('the managed session connected to a host journal socket')
    for name in ('fonts', 'local-fonts', 'fonts-cache', 'user-fonts', 'user-fonts-cache',
                 'share/icons', 'user-share/icons'):
        path = Path('/run/host')/name
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISDIR(info.st_mode) or any(path.iterdir())
                or not os.statvfs(path).f_flag & os.ST_RDONLY):
            raise RuntimeError('host font/icon data is exposed in the managed session')
    runtime = Path('/run/user')/str(os.getuid())
    endpoints = list(runtime.glob('invariant-gate-*'))
    if len(endpoints) != (2 if project_session else 1):
        raise RuntimeError('the managed session exposes unexpected preparation channels')
    for endpoint in endpoints:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
            connection.settimeout(1)
            try:
                connection.connect(str(endpoint))
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ECONNREFUSED):
                    raise
            else:
                raise RuntimeError('an initial frontend or launch approval listener remained reachable')
    print('Host integration isolation checks passed.', flush=True)


def check_native_layout(compiler: Path, root: Path) -> None:
    """Check the actual app's emitted binaries, not a host compiler fixture."""
    for language in ('high', 'low'):
        with (root/language/'build'/language).open('rb') as stream:
            header = stream.read(232)
        if (len(header) != 232 or header[:7] != b'\x7fELF\x02\x01\x01'
                or struct.unpack_from('<H', header, 16)[0] != 3
                or [struct.unpack_from('<I', header, 64+index*56)[0] for index in range(3)]
                   != [1, 1, 0x6474e551]
                or [struct.unpack_from('<I', header, 68+index*56)[0] for index in range(3)]
                   != [5, 6, 6]):
            raise RuntimeError('the app compiler did not emit the expected static position-independent ELF')
    source, output = root/'layout.ivl', root/'layout-proof'
    source.write_text('slot anchor\naddr anchor\nprint\npush 0\nexit\n')
    subprocess.run([sys.executable, str(compiler), 'build', str(source), '-o', str(output)],
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=True)
    addresses = set()
    for _ in range(6):
        result = subprocess.run([str(output)], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=3, check=True)
        address = int(result.stdout.strip())
        if address <= 4096 or address % 4096:
            raise RuntimeError('the app compiler returned an invalid data address')
        addresses.add(address)
    if len(addresses) < 2:
        raise RuntimeError('the actual native app programs retained a fixed data address')
    examples = {
        'iv': 'fn factorial(n) { if n<=1 {return 1;} let saved=n; return saved*factorial(n-1); } print(factorial(6));',
        'ivl': 'fn factorial 1\ndup\npush 1\nle\njz recurse\ndrop\npush 1\nret\nrecurse:\ndup\npush 1\nsub\ncall factorial\nmul\nret\nend\npush 6\ncall factorial\nprint\n',
    }
    for suffix, contents in examples.items():
        source, output = root/('function-proof.'+suffix), root/('function-proof-'+suffix)
        source.write_text(contents, encoding='utf-8')
        subprocess.run([sys.executable, str(compiler), 'build', str(source), '-o', str(output)],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=True)
        result = subprocess.run([str(output)], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=3, check=True)
        if result.stdout != b'720\n' or result.stderr:
            raise RuntimeError('the actual app compiler did not preserve recursive function arguments and locals')
    print('Native function call checks passed for both languages.', flush=True)
    print('Native compiler layout checks passed.', flush=True)


def check_editor(window, screenshot: Path | None = None) -> None:
    """Use the real project menus, editor Save and PTY Run for both languages."""
    from PySide6.QtWidgets import QApplication
    from ivproject import create_project

    app = QApplication.instance()
    previous_project, previous_cwd = window.project, window.cwd
    previous_tab = window.tabs.currentIndex()
    previous_title = window.windowTitle()
    previous_status = window.statusBar().currentMessage()
    try:
        with tempfile.TemporaryDirectory(prefix='invariant-editor-check-') as temporary:
            for language in ('high', 'low'):
                project = create_project(Path(temporary)/language, language)
                window.set_project(project)
                window.project_actions['edit'].trigger()
                editor = window.editors[-1]
                if app.platformName() == 'wayland':
                    wait_for_window_exposed(editor, 'the native source editor was not exposed')
                else:
                    deadline = time.monotonic()+5
                    while (not editor.windowHandle() or not editor.windowHandle().isExposed()) and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(.01)
                source = ('// Edited in Invariant Editor\nprint("Edited café");\nprint(6 * 7);\n' if language == 'high'
                          else '# Edited in Invariant Editor\npush 6\npush 7\nmul\nprint\npush 0\nexit\n')
                editor.text.selectAll()
                editor.text.insertPlainText(source)
                editor.save_action.trigger()
                if editor.text.document().isModified() or project.source.read_text() != source:
                    raise RuntimeError('the editor did not save the actual project source')
                window.project_actions['run'].trigger()
                view = window.tabs.currentWidget()
                deadline = time.monotonic()+10
                while not view.session.closed and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                text = '\n'.join(view.screen.display)
                if not view.session.closed or view.session.status != 0 or '42' not in text:
                    raise RuntimeError('the edited source did not run successfully in the real PTY')
                if language == 'high' and 'Edited café' not in text:
                    raise RuntimeError('the edited UTF-8 program output was not displayed')
                if screenshot is not None and language == 'high':
                    app.processEvents()
                    if not editor.grab().save(str(screenshot)):
                        raise RuntimeError('the private editor frame could not be saved')
                editor.close()
                window.close_tab(window.tabs.indexOf(view))
    finally:
        window.cwd = previous_cwd
        if previous_project is not None:
            window.set_project(previous_project)
        else:
            window.project = None
            window.setWindowTitle('Invariant Terminal')
            for action in window.project_actions.values():
                action.setEnabled(False)
        window.tabs.setCurrentIndex(previous_tab)
        window.setWindowTitle(previous_title)
        window.statusBar().showMessage(previous_status)
    print('Invariant Editor edit/save/run workflow passed for both languages.', flush=True)


def persistent_source(language: str) -> str:
    if language == 'high':
        return '// Saved from Invariant Editor\nprint("Saved café");\nprint(4242);\n'
    if language == 'low':
        return '# Saved from Invariant Editor\npush 4242\nprint\npush 0\nexit\n'
    if language == 'c':
        return '// Saved from Invariant Editor\n#include <stdio.h>\nint main(void) { puts("4242"); return 0; }\n'
    raise ValueError('Unknown persistent editor test language')


def check_project_editor(window, screenshot: Path | None = None) -> None:
    """Mutate only an explicitly opted-in, disposable host test project."""
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtGui import QTextCursor
    app = QApplication.instance()
    project = window.project
    language = project.language if project is not None else 'c'
    source_path = project.source if project is not None else window.project_client.root/'main.c'
    editor = window.open_editor(source_path)
    old_warning = QMessageBox.warning
    def unexpected_warning(*args):
        raise RuntimeError('Persistent editor warning: '+str(args[2]))
    QMessageBox.warning = unexpected_warning
    try:
        source = persistent_source(language)
        editor.text.selectAll()
        editor.text.insertPlainText(source)
        editor.save_action.trigger()
        if not editor.saving or not editor.text.document().isModified():
            raise RuntimeError('The editor acknowledged a save before the host receipt.')
        # Keep typing before the first asynchronous receipt. It must not clear
        # the newer edit's modified state or close the editor over that edit.
        addition = '# New edit while saving\n' if language == 'low' else '// New edit while saving\n'
        editor.text.moveCursor(QTextCursor.MoveOperation.End)
        editor.text.insertPlainText(addition)
        deadline = time.monotonic()+15
        while editor.saving and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if editor.saving or not editor.text.document().isModified():
            raise RuntimeError('The first receipt lost or acknowledged the newer edit.')
        editor.save_action.trigger()
        deadline = time.monotonic()+15
        while editor.saving and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if editor.saving or editor.text.document().isModified() or source_path.read_text() != source+addition:
            raise RuntimeError('The persistent Editor did not receive the final durable save acknowledgment.')
        if project is not None:
            window.project_actions['run'].trigger()
        else:
            code = ('import subprocess; subprocess.run(["/usr/bin/cc","-Wall","-Wextra","-Werror",'
                    '"main.c","-o","c-program"],check=True); subprocess.run(["./c-program"],check=True);'
                    'subprocess.run(["/usr/bin/git","status","--short"],check=True)')
            window.new_tab(['/usr/bin/python3', '-I', '-c', code], 'C and Git')
        view = window.tabs.currentWidget()
        deadline = time.monotonic()+10
        while not view.session.closed and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if not view.session.closed or view.session.status != 0 or '4242' not in '\n'.join(view.screen.display):
            raise RuntimeError('The persistently saved project did not run in the real PTY.')
        if screenshot is not None:
            app.processEvents()
            if app.platformName() == 'wayland':
                wait_for_window_exposed(editor, 'The persistent native editor was not exposed.')
            if not editor.grab().save(str(screenshot)):
                raise RuntimeError('The persistent editor frame could not be captured.')
        if (window.project_client.root/'.invariant-recovery').exists():
            raise RuntimeError('Host project recovery data was exposed to the app.')
        editor.close()
        print('Persistent Editor durable save/new-edit/PTY workflow passed: '+language, flush=True)
    finally:
        QMessageBox.warning = old_warning


def session_binary():
    return b'\x00\xffInvariant terminal work\n'+bytes(range(256))


def draft_crash_source(mode):
    if mode not in ('kill','oom'):
        raise ValueError('Unknown disposable draft check.')
    return '// Unsaved after '+mode+'\nprint("Recovered café");\nprint(8181);\n'


def check_project_draft_crash(window,mode,screenshot=None):
    """Only the explicit disposable-project gate calls this terminating check."""
    import hashlib
    import json
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    client = window.project_client
    source = window.project.source
    relative = client.connection.relative(source)
    original = source.read_bytes()
    editor = window.open_editor(source)
    editor.text.selectAll()
    editor.text.insertPlainText(draft_crash_source(mode))
    expected = draft_crash_source(mode).encode('utf-8')
    deadline = time.monotonic()+15
    while editor.recovery_status.text() != 'Recovery copy saved' and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    if (editor.recovery_status.text() != 'Recovery copy saved' or not editor.text.document().isModified()
            or editor.text.toPlainText().encode('utf-8') != expected or source.read_bytes() != original
            or client.baseline.files[relative].sha256 != hashlib.sha256(original).hexdigest()):
        raise RuntimeError('The actual unsaved draft was not acknowledged independently of project Save.')
    if app.platformName() == 'wayland':
        wait_for_window_exposed(editor, 'The actual unsaved native editor was not exposed.')
    if screenshot is not None:
        if (not editor.grab().save(str(screenshot.with_name('invariant-editor-proof.png')))
                or not window.grab().save(str(screenshot))):
            raise RuntimeError('The terminating draft check could not capture its actual windows.')
    print('Unsaved draft recovery receipt confirmed before '+mode+'.',flush=True)
    marker = Path('/tmp/invariant-draft-ready.json')
    staged = marker.with_suffix('.new')
    staged.write_text(json.dumps({'v':1,'mode':mode,'sha256':hashlib.sha256(expected).hexdigest()}),encoding='utf-8')
    staged.replace(marker)
    if mode == 'oom':
        # The whole verified app scope has a 1GiB cap, no swap and group OOM
        # policy. This real child must exhaust that scope, not the IO worker.
        window.new_tab(['/usr/bin/python3','-I','-c',
            'import time; data=bytearray(2*1024*1024*1024); time.sleep(30)'],'Memory limit check')
    deadline = time.monotonic()+20
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    raise RuntimeError('The terminating draft check was not killed as requested.')


def check_project_review(window, screenshot: Path | None = None):
    """Opted-in disposable fixture only; real PTY, review and durable receipts."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from project_review import ProjectReview
    app = QApplication.instance()
    root = window.project_client.root
    folder = root/'session-work'
    marker = folder/'to-move'
    if not marker.exists():
        if ((folder/'deep/data.bin').read_bytes() != session_binary()
                or (folder/'moved.txt').read_bytes() != b'move this file\n'
                or (folder/'moved.txt').stat().st_mode & 0o777 != 0o750
                or (folder/'to-remove').exists() or (folder/'empty').exists()):
            raise RuntimeError('A fresh instance did not reopen the kept terminal work.')
        counter = (folder/'final-counter.txt').read_bytes()
        if not counter.strip().isdigit() or not 0 < int(counter) < 10**9:
            raise RuntimeError('A fresh instance did not reopen the final stopped-writer contents.')
        print('Persistent Terminal kept tree reopened.',flush=True)
        return
    if (marker.read_bytes() != b'move this file\n'
            or (folder/'to-remove').read_bytes() != b'remove this file\n'
            or any((folder/'empty').iterdir())):
        raise RuntimeError('The disposable terminal-review fixture is invalid.')
    code = ('from pathlib import Path; p=Path("session-work"); '
            '(p/"deep").mkdir(); (p/"to-move").rename(p/"moved.txt"); '
            '(p/"moved.txt").chmod(0o750); (p/"to-remove").unlink(); '
            '(p/"empty").rmdir(); (p/"deep/data.bin").write_bytes('
            'b"\\x00\\xffInvariant terminal work\\n"+bytes(range(256))); '
            'print("Terminal work ready for review",flush=True)')
    window.new_tab(['/usr/bin/python3','-I','-c',code],'Terminal work')
    view = window.tabs.currentWidget()
    def wait(condition):
        deadline = time.monotonic()+20
        while not condition() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if not condition():
            raise RuntimeError('Terminal review workflow did not finish.')
    wait(lambda: view.session.closed)
    if view.session.status != 0:
        raise RuntimeError('The actual terminal tree changes failed: '+'\n'.join(view.screen.display))
    dialog = ProjectReview(window.project_client,window)
    dialog.show()
    try:
        wait(lambda: not dialog.busy)
        for index in range(dialog.tree.topLevelItemCount()):
            item = dialog.tree.topLevelItem(index)
            row = item.data(0,Qt.ItemDataRole.UserRole)
            if row.path.startswith('session-work/'):
                item.setCheckState(0,Qt.CheckState.Checked)
                if row.path == 'session-work/moved.txt':
                    dialog.tree.setCurrentItem(item)
        wait(lambda: not dialog.busy)
        if dialog.preview.toPlainText() != 'move this file\n':
            raise RuntimeError('The renamed file was not previewed from its sealed copy.')
        if screenshot is not None:
            app.processEvents()
            if app.platformName() == 'wayland':
                wait_for_window_exposed(dialog, 'The native terminal review window was not exposed.')
            if not dialog.grab().save(str(screenshot)):
                raise RuntimeError('The terminal review frame could not be captured.')
        dialog.keep_selected()
        wait(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        remaining = [dialog.tree.topLevelItem(index).data(0,Qt.ItemDataRole.UserRole)
                     for index in range(dialog.tree.topLevelItemCount())]
        if any(row.path.startswith('session-work/') for row in remaining):
            raise RuntimeError('Reviewed terminal changes remained unconfirmed: '+dialog.status.text())
        print('Persistent Terminal review/keep workflow passed.',flush=True)
    finally:
        dialog.close()
        wait(lambda: not dialog.io.isRunning())
        app.processEvents()


def check_project_checkpoint(window, screenshot=None):
    """Disposable installed fixture: detached writer, final review, keep, close."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from project_review import ProjectReview
    app = QApplication.instance()
    root = window.project_client.root
    counter = root/'session-work/final-counter.txt'
    if counter.exists():
        raise RuntimeError('The disposable final-checkpoint fixture already exists.')
    # Keep the PTY leader alive until its child has detached. Otherwise the
    # leader's exit can deliver SIGHUP before the child reaches setsid.
    code = '''import os,time
ready_read,ready_write=os.pipe()
if os.fork()==0:
    os.close(ready_read)
    os.setsid()
    for fd in (0,1,2): os.close(fd)
    os.write(ready_write,b'1')
    os.close(ready_write)
    number=0
    while True:
        number+=1
        with open('session-work/counter.tmp','w') as output: output.write(str(number)+'\\n')
        os.replace('session-work/counter.tmp','session-work/final-counter.txt')
        time.sleep(.005)
else:
    os.close(ready_write)
    if os.read(ready_read,1)!=b'1': raise RuntimeError('Detached writer did not become ready.')
    os.close(ready_read)
    print('Detached writer started',flush=True)
'''
    window.new_tab(['/usr/bin/python3','-I','-c',code],'Final checkpoint')
    def wait(condition):
        deadline = time.monotonic()+20
        while not condition() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        if not condition():
            raise RuntimeError('Final project checkpoint did not finish.')
    wait(lambda: counter.exists() and counter.stat().st_size > 0)
    window.final_review = True
    dialog = ProjectReview(window.project_client,window,final=True,on_quiesced=window.commands_stopped)
    dialog.show()
    try:
        wait(lambda: not dialog.busy)
        if not dialog.quiesced or dialog.current is None:
            raise RuntimeError('Detached commands were not stopped: '+dialog.status.text())
        frozen = counter.read_bytes()
        time.sleep(.04)
        if frozen != counter.read_bytes() or not frozen.strip().isdigit():
            raise RuntimeError('The detached writer changed its file after the final checkpoint.')
        row = None
        for index in range(dialog.tree.topLevelItemCount()):
            item = dialog.tree.topLevelItem(index)
            if item.data(0,Qt.ItemDataRole.UserRole).path == 'session-work/final-counter.txt':
                row = item
                item.setCheckState(0,Qt.CheckState.Checked)
        if row is None:
            raise RuntimeError('The final detached-writer file was missing from review.')
        dialog.tree.setCurrentItem(row)
        wait(lambda: not dialog.busy)
        if screenshot is not None:
            app.processEvents()
            if app.platformName() == 'wayland':
                wait_for_window_exposed(dialog, 'The final native review window was not exposed.')
            if not dialog.grab().save(str(screenshot)):
                raise RuntimeError('The final checkpoint review frame could not be captured.')
        dialog.keep_selected()
        wait(lambda: not dialog.busy and not dialog.awaiting and not dialog.plan)
        if any(dialog.tree.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole).path == 'session-work/final-counter.txt'
               for i in range(dialog.tree.topLevelItemCount())):
            raise RuntimeError('The final detached-writer save was not confirmed.')
        if counter.read_bytes() != frozen or not window.isVisible():
            raise RuntimeError('The checkpoint lost its stable workspace or visible frontend.')
        # This helper is restricted to a disposable opt-in project. Exercise
        # the explicit discard choice for its remaining private build outputs.
        original_exec = QMessageBox.exec
        def discard_fixture_remaining(choice):
            button = next((button for button in choice.buttons()
                           if button.text() == 'Close and discard remaining'),None)
            if button is None:
                raise RuntimeError('Unexpected final checkpoint confirmation.')
            button.click()
            return 0
        QMessageBox.exec = discard_fixture_remaining
        try:
            dialog.finish_project()
            wait(lambda: not dialog.io.isRunning())
            app.processEvents()
        finally:
            QMessageBox.exec = original_exec
        if dialog.result() != QDialog.DialogCode.Accepted or window.project_client.review_owner is not None:
            raise RuntimeError('Final checkpoint did not release the review before closing.')
        print('Persistent Terminal stopped-writer final review/keep/close passed.',flush=True)
    finally:
        window.final_review = False
        dialog.close()
        wait(lambda: not dialog.io.isRunning())
        app.processEvents()


def main() -> int:
    if '--isolation-test' in sys.argv[1:]:
        check_host_integrations(project_session='--project-session' in sys.argv[1:])
    if '--project-session' in sys.argv[1:]:
        import ctypes
        pid = int(sys.argv[sys.argv.index('--frontend-pid')+1])
        inode = int(sys.argv[sys.argv.index('--frontend-channel-inode')+1])
        for descriptor in Path('/proc/self/fd').iterdir():
            try:
                if os.readlink(descriptor) == 'socket:['+str(inode)+']':
                    raise RuntimeError('The editor saving connection leaked into its untrusted child.')
            except FileNotFoundError:
                pass
        libc = ctypes.CDLL(None, use_errno=True)
        libc.ptrace.restype = ctypes.c_long
        ctypes.set_errno(0)
        if libc.ptrace(16, pid, 0, 0) != -1 or ctypes.get_errno() != errno.EPERM:
            raise RuntimeError('An app child could attach to the protected saving frontend.')
        print('Project child authority checks passed.', flush=True)
    compiler = Path(__file__).with_name('ivcompiler.py')
    print('Invariant Terminal\nPTY + UTF-8: café', flush=True)
    with tempfile.TemporaryDirectory(prefix='invariant-programming-') as temporary:
        root = Path(temporary)
        for language in ('high', 'low'):
            project = root/language
            for arguments in (['new', str(project), '--language', language],
                              ['check', str(project)], ['build', str(project)], ['run', str(project)]):
                result = subprocess.run([sys.executable, str(compiler), *arguments],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=True)
                print(result.stdout, end='', flush=True)
                if arguments[0] == 'run':
                    greeting = 'Hello from Invariant' if language == 'high' else 'Hello from Invariant Low'
                    if result.stdout != greeting+'\n42\n':
                        raise RuntimeError('the native language program output is missing')
        check_native_layout(compiler, root)
        source = root/'main.c'
        source.write_text('#include <stdio.h>\nint main(void) { puts("C toolchain: 42"); return 0; }\n')
        subprocess.run(['/usr/bin/cc', '-Wall', '-Wextra', '-Werror', '-o', str(root/'c-program'), str(source)],
                       stdin=subprocess.DEVNULL, timeout=10, check=True)
        result = subprocess.run([str(root/'c-program')], capture_output=True, text=True, timeout=5, check=True)
        if result.stdout != 'C toolchain: 42\n':
            raise RuntimeError('the C toolchain program output is incorrect')
        print(result.stdout, end='', flush=True)
        subprocess.run(['/usr/bin/git', '-c', 'init.defaultBranch=main', 'init', str(root/'repository')],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True)
    print('Managed programming checks passed.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
