#!/usr/bin/env python3
"""Export a managed-runtime package inventory as SPDX 2.3 JSON, offline.

This describes packages recorded in the clean Debian build root from which the
runtime is assembled. Package files/configuration can be omitted or changed.
It performs no final-file, vulnerability, license or signature verification.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote

MAX_INPUT = 4 * 1024 * 1024


class InventoryError(ValueError):
    pass


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise InventoryError('duplicate JSON key in runtime provenance')
        result[key] = value
    return result


def read_provenance(path: Path) -> dict:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
                         | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_CLOEXEC', 0))
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_INPUT:
            raise InventoryError('choose a regular provenance JSON file no larger than 4 MiB')
        content = bytearray()
        while len(content) <= MAX_INPUT:
            piece = os.read(descriptor, min(65536, MAX_INPUT+1-len(content)))
            if not piece:
                break
            content.extend(piece)
        after = os.fstat(descriptor)
        if (len(content) != before.st_size or len(content) > MAX_INPUT
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                   (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise InventoryError('the provenance file changed during export')
        return json.loads(content, object_pairs_hook=unique_object)
    finally:
        os.close(descriptor)


def make_sbom(record: dict, created: str | None = None) -> dict:
    if (not isinstance(record, dict) or type(record.get('format')) is not int or record['format'] != 1
            or record.get('suite') != 'trixie'):
        raise InventoryError('managed Debian 13 provenance format 1 is required')
    releases, sources = record.get('signed_release_sha256'), record.get('sources')
    if (not isinstance(releases, dict) or len(releases) != 3
            or any(not isinstance(key, str) or not key or not isinstance(value, str)
                   or not re.fullmatch('[0-9a-f]{64}', value) for key, value in releases.items())
            or not isinstance(sources, list) or len(sources) != 3
            or any(not isinstance(value, str) or not value.startswith('deb https://')
                   or '\n' in value or len(value) > 2048 for value in sources)):
        raise InventoryError('the three recorded Debian source/release entries are required')
    inventory = record.get('packages_tsv')
    if not isinstance(inventory, str) or not 0 < len(inventory) <= MAX_INPUT:
        raise InventoryError('a bounded Debian package inventory is required')
    rows, seen = [], set()
    for line in inventory.splitlines():
        parts = line.split('\t')
        if len(parts) != 3:
            raise InventoryError('each inventory line needs package, version and architecture')
        binary, version, architecture = parts
        name, separator, suffix = binary.partition(':')
        if (not re.fullmatch('[a-z0-9][a-z0-9+.-]+', name)
                or not re.fullmatch('[0-9][A-Za-z0-9.+:~-]{0,255}', version)
                or architecture not in ('amd64', 'all')
                or (separator and suffix != architecture)):
            raise InventoryError('an inventory package name, version or architecture is invalid')
        if (name, architecture) in seen:
            raise InventoryError('a package/architecture occurs more than once')
        seen.add((name, architecture))
        rows.append((name, version, architecture))
        if len(rows) > 10000:
            raise InventoryError('the runtime inventory contains too many packages')
    if not rows:
        raise InventoryError('the runtime inventory is empty')
    created = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if created is None else created
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', created):
            raise ValueError('not a UTC timestamp')
        datetime.strptime(created, '%Y-%m-%dT%H:%M:%SZ')
    except (TypeError, ValueError) as error:
        raise InventoryError('creation time must be YYYY-MM-DDTHH:MM:SSZ') from error
    provenance_hash = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    packages = []
    for name, version, architecture in sorted(rows):
        package_id = 'SPDXRef-Package-'+hashlib.sha256((name+'\n'+architecture).encode()).hexdigest()
        packages.append({'SPDXID': package_id, 'name': name, 'versionInfo': version,
            'downloadLocation': 'NOASSERTION', 'filesAnalyzed': False,
            'licenseConcluded': 'NOASSERTION', 'licenseDeclared': 'NOASSERTION',
            'copyrightText': 'NOASSERTION', 'externalRefs': [{
                'referenceCategory': 'PACKAGE-MANAGER', 'referenceType': 'purl',
                'referenceLocator': 'pkg:deb/debian/'+quote(name, safe='')+'@'+quote(version, safe='')
                    +'?arch='+architecture+'&distro=trixie'}]})
    document = {'spdxVersion': 'SPDX-2.3', 'dataLicense': 'CC0-1.0', 'SPDXID': 'SPDXRef-DOCUMENT',
        'name': 'Invariant Debian 13 runtime build-root package inventory',
        'creationInfo': {'created': created, 'creators': ['Tool: invariant-runtime-sbom-1'],
            'comment': 'Recorded clean Debian build-root packages, before runtime assembly omits configuration/files and removes elevated bits. This is not the final runtime/ISO file bill of materials. No file, dependency, license, vulnerability or signature verification is performed by this export.'},
        'comment': 'Canonical input provenance SHA256: '+provenance_hash+'\nRecorded builder sources/releases: '
            +json.dumps({'sources': sources, 'signed_release_sha256': releases}, sort_keys=True),
        'packages': packages, 'documentDescribes': [package['SPDXID'] for package in packages],
        'relationships': [{'spdxElementId': 'SPDXRef-DOCUMENT', 'relationshipType': 'DESCRIBES',
                           'relatedSpdxElement': package['SPDXID']} for package in packages]}
    identity = hashlib.sha256(json.dumps(document, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    document['documentNamespace'] = 'https://spdx.org/spdxdocs/invariant-runtime-'+identity
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('provenance', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--created', help='Optional UTC creation timestamp for repeatable metadata')
    args = parser.parse_args()
    try:
        result = make_sbom(read_provenance(args.provenance), args.created)
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(result, stream, indent=2)
            stream.write('\n')
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(1, f'runtime inventory: {error}\n')
    print(f'Wrote {len(result["packages"])} recorded Debian build-root packages to {args.output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
