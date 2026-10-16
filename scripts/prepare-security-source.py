#!/usr/bin/env python3
"""Create a new, credential-free, read-only VM test payload from this checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(output: Path) -> None:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output/'app').mkdir()
    (output/'tests').mkdir()
    for source in sorted((ROOT/'app').glob('*.py')):
        if source.is_symlink():
            raise ValueError('Security payload does not follow source symlinks')
        shutil.copyfile(source, output/'app'/source.name)
    shutil.copyfile(ROOT/'tests/test_sandbox.py', output/'tests/test_sandbox.py')
    shutil.copyfile(ROOT/'scripts/guest-security-check.py', output/'guest-security-check.py')
    shutil.copyfile(ROOT/'scripts/guest-desktop-check.py', output/'guest-desktop-check.py')
    hashes = {path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(output.rglob('*.py'))}
    (output/'source-hashes.json').write_text(json.dumps({'commit': os.environ.get('GITHUB_SHA'), 'files': hashes}, indent=2)+'\n')
    for path in output.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    prepare(parser.parse_args().output)
