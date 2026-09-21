#!/usr/bin/env python3
"""Record provenance without claiming a bit-for-bit reproducible image."""
import datetime
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

info = {
    "built_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "source_commit": os.environ.get("SOURCE_COMMIT", "local-uncommitted-or-unknown"),
    "builder_kernel": platform.release(),
    "live_build": subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", "live-build"], text=True),
    "release": json.loads(Path("/src/release.json").read_text(encoding="utf-8")),
    "boot_tested": False,
    "hardware_tested": False,
    "reproducibility": "Scripted build; upstream package versions are not snapshot-pinned.",
}
Path(sys.argv[1]).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
