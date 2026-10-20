#!/usr/bin/env python3
"""Prepare draft-release assets without relying on Actions artifact storage."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PART_SIZE = 1900 * 1024 * 1024  # Each release asset must remain below 2 GiB.


def bundle(source: Path, output: Path, part_size: int = PART_SIZE) -> dict:
    if not 0 < part_size < 2**31:
        raise ValueError('Part size must be greater than zero and less than 2 GiB')
    images = list(source.glob('*.iso'))
    if len(images) != 1:
        raise ValueError('Expected exactly one ISO')
    if output.exists() and any(output.iterdir()):
        raise FileExistsError('Candidate output directory must be empty')
    output.mkdir(parents=True, exist_ok=True)
    image = images[0]
    metadata = {'schema': 1, 'name': image.name, 'size': 0, 'sha256': '', 'parts': []}
    whole_hash = hashlib.sha256()
    with image.open('rb') as stream:
        index = 0
        while True:
            first = stream.read(min(1024 * 1024, part_size))
            if not first:
                break
            name = f'{image.name}.part-{index:03d}'
            digest, size = hashlib.sha256(), 0
            with (output / name).open('wb') as part:
                data = first
                while data:
                    part.write(data)
                    digest.update(data)
                    whole_hash.update(data)
                    size += len(data)
                    if size == part_size:
                        break
                    data = stream.read(min(1024 * 1024, part_size-size))
            metadata['parts'].append({'name': name, 'size': size, 'sha256': digest.hexdigest()})
            metadata['size'] += size
            index += 1
    if not metadata['parts']:
        raise ValueError('ISO is empty')
    metadata['sha256'] = whole_hash.hexdigest()
    (output / 'iso-parts.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    shutil.copyfile(ROOT / 'scripts/assemble-iso.py', output / 'assemble-iso.py')
    for path in source.iterdir():
        if path.is_file() and (path.suffix == '.deb' or path.name in
                              {'release.json', 'build-info.json', 'boot-menu.json', 'packages.tsv', 'LIVE-TESTING.md',
                               'managed-image.json', 'managed-runtime-provenance.json', 'image-runtime-verification.json',
                               'installer-inputs.json'}):
            # GitHub normalizes '~' in asset names to '.'. Normalize before
            # generating the delivery checksums so downloaded names match them.
            shutil.copyfile(path, output / path.name.replace('~', '.'))
    checksums = [f'{metadata["sha256"]}  ./{image.name}']
    for package in sorted(output.glob('*.deb')):
        with package.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        checksums.append(f'{digest}  ./{package.name}')
    (output / 'SHA256SUMS').write_text('\n'.join(checksums)+'\n', encoding='utf-8')
    if (source / 'build.log').exists():
        with (source / 'build.log').open('rb') as log, (output / 'build.log.gz').open('wb') as raw:
            with gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as compressed:
                shutil.copyfileobj(log, compressed)
    if (source / 'boot-tests').exists():
        with zipfile.ZipFile(output / 'boot-evidence.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
            for path in sorted((source / 'boot-tests').rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(source / 'boot-tests'))
    print(f'Prepared {len(metadata["parts"])} ISO parts; complete SHA256 {metadata["sha256"]}', flush=True)
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    bundle(args.input, args.output)


if __name__ == '__main__':
    main()
