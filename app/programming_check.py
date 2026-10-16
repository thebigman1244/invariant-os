"""Exercise private programming projects inside the managed Terminal VM gate."""
from pathlib import Path
import subprocess
import sys
import tempfile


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
