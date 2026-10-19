#!/usr/bin/env python3
"""Record provenance without claiming a bit-for-bit reproducible image."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

installer_report = Path(sys.argv[1]).parent/'installer-inputs.json'
installer_bytes = installer_report.read_bytes()
installer = json.loads(installer_bytes)
if (installer.get('passed') is not True or installer.get('pre_use_verification') is not True
        or installer.get('cache_cleanup_confirmed') is not True or installer.get('build_returncode') != 0):
    raise ValueError('The completed build needs verified installer inputs and confirmed cache cleanup.')

info = {
    "built_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "source_commit": os.environ.get("SOURCE_COMMIT", "local-uncommitted-or-unknown"),
    "builder_kernel": platform.release(),
    "live_build": subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", "live-build"], text=True),
    "release": json.loads(Path("/src/release.json").read_text(encoding="utf-8")),
    "boot_tested": False,
    "hardware_tested": False,
    "reproducibility": "Scripted build; upstream package versions are not snapshot-pinned.",
    "installer_inputs": {
        "verified_before_use": True,
        "report_sha256": hashlib.sha256(installer_bytes).hexdigest(),
        "scope": installer['scope'],
        "full_antirollback_or_freshness_claim": False,
    },
}
Path(sys.argv[1]).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
