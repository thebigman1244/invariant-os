"""Read-only checks for specifically reviewed distribution security fixes.

This is a version gate for a known advisory, not a general security rating.
Keep the supported fixed ranges aligned with Debian's security tracker.
"""
from __future__ import annotations

import json
import re
import subprocess

FLATPAK_ADVISORY = 'CVE-2026-90616'
FLATPAK_SOURCE = 'https://security-tracker.debian.org/tracker/CVE-2026-90616'
QUERY_ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}


def fixed_flatpak_version(version: str) -> bool:
    if not isinstance(version, str) or not re.fullmatch(r'(?:0:)?[0-9][0-9A-Za-z.+~\-]{0,100}', version):
        return False
    # The trixie security fix is a backport. Merely requiring >= that Debian
    # version would also accept vulnerable upstream 1.17.x and 1.18.0 releases.
    def compare(operator: str, other: str) -> bool:
        result = subprocess.run(['/usr/bin/dpkg', '--compare-versions', version, operator, other],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=5, env=QUERY_ENV)
        if result.returncode not in (0, 1):
            raise ValueError('the package version could not be compared')
        return result.returncode == 0
    return (compare('ge', '1.16.6-1~deb13u3') and compare('lt', '1.17~')) or compare('ge', '1.18.1')


def flatpak_fix_report() -> dict:
    report = {'advisory': FLATPAK_ADVISORY, 'source': FLATPAK_SOURCE,
              'checks': {'flatpak': False, 'libflatpak0': False}, 'packages': [], 'passed': False}
    try:
        result = subprocess.run(['/usr/bin/dpkg-query', '-W',
            '-f=${binary:Package}\t${db:Status-Status}\t${Version}\n', 'flatpak', 'libflatpak0'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, env=QUERY_ENV)
        if result.returncode != 0:
            report['error'] = 'Flatpak and its library must both be installed'
            return report
        for line in result.stdout.splitlines():
            name, state, version = line.split('\t')
            base = name.split(':', 1)[0]
            if base not in report['checks']:
                raise ValueError('unexpected package in the security version report')
            passed = state == 'installed' and fixed_flatpak_version(version)
            report['packages'].append({'package': name, 'version': version,
                                       'installed': state == 'installed', 'known_fix': passed})
        for name in report['checks']:
            packages = [p for p in report['packages'] if p['package'].split(':', 1)[0] == name]
            report['checks'][name] = bool(packages) and all(p['known_fix'] for p in packages)
        report['passed'] = all(report['checks'].values())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        report['error'] = f'Could not verify the Flatpak security fix: {error}'
    return report


if __name__ == '__main__':
    result = flatpak_fix_report()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
