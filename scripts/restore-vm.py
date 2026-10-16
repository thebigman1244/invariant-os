#!/usr/bin/env python3
"""Verify split VM download hashes and restore a new VirtualBox disk file."""
from __future__ import annotations

import argparse
import gzip
import hashlib
from pathlib import Path
import re
import tempfile


def restore(manifest: Path, output: Path) -> dict:
    if output.exists():
        raise FileExistsError(f'Refusing to overwrite {output}')
    entries = []
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(r'([a-f0-9]{64})  (Invariant-OS-installed-\d+\.vdi\.gz\.part-\d{2})', line)
        if match is None:
            raise ValueError('Invalid VM checksum manifest entry')
        entries.append((match[1], match[2]))
    if not entries or len({name.rsplit('-', 1)[0] for _, name in entries}) != 1:
        raise ValueError('Expected one split VM archive')
    entries.sort(key=lambda item: item[1])
    if [int(name.rsplit('-', 1)[1]) for _, name in entries] != list(range(len(entries))):
        raise ValueError('Missing or repeated VM archive part')
    # Both temporary files live beside the requested output, including Windows.
    with tempfile.TemporaryFile(dir=output.parent) as joined:
        for expected, name in entries:
            path = manifest.parent/name
            if not path.is_file() or path.is_symlink():
                raise ValueError(f'Expected regular archive part: {name}')
            digest = hashlib.sha256()
            with path.open('rb') as source:
                while block := source.read(1024*1024):
                    digest.update(block)
                    joined.write(block)
            if digest.hexdigest() != expected:
                raise ValueError(f'VM archive checksum mismatch: {name}')
            print(f'Verified {name}', flush=True)
        joined.seek(0)
        partial = output.with_name(output.name+'.partial')
        # Exclusive creation leaves any earlier download or disk untouched.
        with partial.open('xb') as target:
            try:
                digest = hashlib.sha256()
                total = 0
                with gzip.GzipFile(fileobj=joined, mode='rb') as compressed:
                    while block := compressed.read(1024*1024):
                        total += len(block)
                        if total > 33*1024**3:
                            raise ValueError('VM disk exceeds the 32 GiB test disk limit')
                        digest.update(block)
                        target.write(block)
                target.flush()
            except BaseException:
                # Keep a partial download for inspection; never present as a VDI.
                raise
        with partial.open('rb') as source:
            if source.read(68)[64:68] != b'\x7f\x10\xda\xbe':
                raise ValueError('Decompressed file is not a VirtualBox VDI disk')
        # A hard link publishes atomically and refuses an existing destination.
        output.hardlink_to(partial)
        partial.unlink()
    return {'disk': str(output), 'size': total, 'sha256': digest.hexdigest()}


if __name__ == '__main__':
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(restore(args.manifest.resolve(strict=True), args.output.resolve()), indent=2))
