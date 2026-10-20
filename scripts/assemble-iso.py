#!/usr/bin/env python3
"""Reassemble a candidate ISO, verifying every part and the complete image."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


def safe_name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', value):
        raise ValueError('Manifest filenames must be simple local basenames')
    return value


def file_hash(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assemble(manifest: Path) -> Path:
    metadata = json.loads(manifest.read_text(encoding='utf-8'))
    if metadata.get('schema') != 1 or not metadata.get('parts'):
        raise ValueError('Unsupported or empty part manifest')
    directory = manifest.resolve().parent
    output = directory / safe_name(metadata['name'])
    names = [safe_name(part['name']) for part in metadata['parts']]
    if len(names) != len(set(names)) or output.name in names:
        raise ValueError('Manifest has duplicate or conflicting filenames')
    if output.exists():
        if output.stat().st_size == metadata['size'] and file_hash(output) == metadata['sha256']:
            print(f'Already verified: {output}')
            return output
        raise FileExistsError(f'Refusing to replace a different existing file: {output}')
    descriptor, temporary_name = tempfile.mkstemp(prefix='.invariant-assemble-', dir=directory)
    temporary = Path(temporary_name)
    try:
        image_hash, total = hashlib.sha256(), 0
        with os.fdopen(descriptor, 'wb') as destination:
            for part, name in zip(metadata['parts'], names):
                digest, size = hashlib.sha256(), 0
                with (directory / name).open('rb') as source:
                    while data := source.read(1024 * 1024):
                        digest.update(data)
                        image_hash.update(data)
                        destination.write(data)
                        size += len(data)
                if size != part['size'] or digest.hexdigest() != part['sha256']:
                    raise ValueError(f'Part checksum/size mismatch: {name}')
                total += size
                print(f'Verified part: {name}', flush=True)
        if total != metadata['size'] or image_hash.hexdigest() != metadata['sha256']:
            raise ValueError('Complete ISO checksum/size mismatch')
        os.replace(temporary, output)
        print(f'Verified ISO: {output}\nSHA256: {metadata["sha256"]}')
        return output
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', nargs='?', type=Path, default=Path(__file__).resolve().with_name('iso-parts.json'))
    args = parser.parse_args()
    try:
        assemble(args.manifest)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'assemble-iso: {error}\n')


if __name__ == '__main__':
    main()
