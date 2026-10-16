#!/usr/bin/env python3
"""Verify an installed OS-owned entry guard; never execute it or approve an app."""
import json
import sys

sys.path.insert(0, '/usr/lib/invariant')
from guard_identity import open_system_guard


def check() -> dict:
    with open_system_guard() as guard:
        guard.assert_current()
        return {'passed': True, 'path': str(guard.path), 'sha256': guard.sha256, 'elf': guard.layout}


if __name__ == '__main__':
    print(json.dumps(check(), indent=2))
