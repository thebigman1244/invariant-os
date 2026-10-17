"""Exercise private programming projects inside the managed Terminal VM gate."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time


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
                deadline = time.monotonic()+5
                while (not editor.windowHandle() or not editor.windowHandle().isExposed()) and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                if app.platformName() == 'wayland' and not editor.windowHandle().isExposed():
                    raise RuntimeError('the native source editor was not exposed')
                source = ('// Edited in Invariant Editor\nprint("Edited café");\nprint(6 * 7);\n' if language == 'high'
                          else '# Edited in Invariant Editor\npush 6\npush 7\nmul\nprint\npush 0\nexit\n')
                editor.text.selectAll()
                editor.text.insertPlainText(source)
                editor.menuBar().actions()[0].menu().actions()[1].trigger()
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


def main() -> int:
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
