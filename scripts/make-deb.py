#!/usr/bin/env python3
"""Build our small desktop package in a temporary directory, never install it."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> Path:
    metadata = json.loads((ROOT / "release.json").read_text(encoding="utf-8"))
    version = metadata["version"]
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-zA-Z0-9.]+)?", version):
        raise ValueError("Unsafe or unsupported version in release.json")
    debian_version = version.replace("-", "~", 1)
    if shutil.which("dpkg-deb") is None:
        raise RuntimeError("dpkg-deb is required; use Debian 13 or the supplied build container.")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"invariant-desktop_{debian_version}_amd64.deb"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite {destination}")
    with tempfile.TemporaryDirectory(prefix="invariant-package-") as temporary:
        package = Path(temporary) / "package"
        shutil.copytree(ROOT / "packaging/root", package)
        library = package / "usr/lib/invariant"
        library.mkdir(parents=True, exist_ok=True)
        for name in ("core.py", "cli.py", "center.py", "storage.py", "workspaces.py", "style.qss", "style-light.qss", "sessionkit.py", "sessionpane.py", "launchercatalog.py", "quicklaunch.py", "desktop_init.py", "desktop_entries.py", "startup.py", "activity.py", "package_probe.py", "controlspane.py", "gui_checks04.py"):
            shutil.copyfile(ROOT / "app" / name, library / name)
        for name in ("ivsyntax.py", "ivnative.py", "ivcompiler.py", "ivproject.py", "isolation_scope.py", "sandbox.py", "security_baseline.py", "launch_peer.py", "guard_identity.py", "flatpak_scope.py", "instance_profile.py", "managed_runtime.py", "managed_launch.py", "terminal_child.py", "terminal_pty.py", "terminal_stream.py", "terminal.py", "live_check.py", "live_session.py"):
            shutil.copyfile(ROOT / "app" / name, library / name)
        shutil.copyfile(ROOT/'app/ivfiles.py',library/'ivfiles.py')
        shutil.copyfile(ROOT/'app/ivwinfiles.py',library/'ivwinfiles.py')
        # The guard is independent of app deployments and has no interpreter.
        shutil.copyfile(ROOT/'app/programming_check.py', library/'programming_check.py')
        shutil.copyfile(ROOT/'app/wayland_binding.py', library/'wayland_binding.py')
        shutil.copyfile(ROOT/'app/preparation_view.py', library/'preparation_view.py')
        # Host-side storage core; it is not imported into the untrusted app.
        shutil.copyfile(ROOT/'app/project_store.py', library/'project_store.py')
        shutil.copyfile(ROOT/'app/project_channel.py', library/'project_channel.py')
        for name in ('aggregate_scope.py', 'scope_lease.py', 'project_worker.py', 'project_worker_host.py', 'workspace_grant.py', 'frontend_guard.py', 'recovery_io.py', 'recovery.py', 'session_quiesce.py'):
            shutil.copyfile(ROOT/'app'/name, library/name)
        for name in ('editor.py', 'editor_files.py', 'programming_style.py', 'project_client.py', 'workspace_changes.py', 'project_review.py'):
            shutil.copyfile(ROOT/'app'/name, library/name)
        # It is ordinary executable code, with no setuid bit or capabilities.
        spec = importlib.util.spec_from_file_location('package_guard_builder', ROOT / 'scripts/build-launch-guard.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        guard = package / 'opt/invariant/libexec/launch-guard'
        layout = builder.build(guard)
        (library / 'launch-guard.json').write_text(json.dumps({
            'format': 1, 'path': '/opt/invariant/libexec/launch-guard',
            'sha256': hashlib.sha256(guard.read_bytes()).hexdigest(),
            'elf': layout,
        }, indent=2) + '\n', encoding='utf-8')
        shutil.copytree(ROOT / "examples", package / "usr/share/invariant/examples")
        shutil.copyfile(ROOT / "release.json", library / "release.json")
        documentation = package / "usr/share/doc/invariant-desktop"
        documentation.mkdir(parents=True)
        shutil.copyfile(ROOT / "LICENSE", documentation / "copyright")
        shutil.copyfile(ROOT / "docs/LIVE-TESTING.md", documentation / "LIVE-TESTING.md")
        shutil.copyfile(ROOT / "docs/VM-COMPATIBILITY-0.2.1.md", documentation / "VM-COMPATIBILITY-0.2.1.md")
        shutil.copyfile(ROOT / "docs/DESKTOP-0.3.md", documentation / "DESKTOP-0.3.md")
        shutil.copyfile(ROOT / "docs/CONTROLS-0.4.md", documentation / "CONTROLS-0.4.md")
        for name in ("LANGUAGES.md", "LANGUAGE-ABI.md", "PROJECT-IO.md", "DEVELOPMENT-0.5.md", "INSTALLATION.md", "RELEASE-READINESS.md", "APP-ISOLATION.md", "MANAGED-RUNTIME.md", "PROJECT-ACCESS.md"):
            content = (ROOT / "docs" / name).read_text(encoding="utf-8")
            content = content.replace("(../SECURITY.md)", "(SECURITY.md)")
            (documentation / name).write_text(content, encoding="utf-8")
        content = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        content = content.replace("(docs/RELEASE-READINESS.md)", "(RELEASE-READINESS.md)")
        content = content.replace("(docs/APP-ISOLATION.md)", "(APP-ISOLATION.md)")
        (documentation / "SECURITY.md").write_text(content, encoding="utf-8")
        changelog = (
            f"invariant-desktop ({debian_version}) unstable; urgency=low\n\n"
            "  * Add Invariant projects and terminal check/build/run/editor actions.\n"
            "  * Keep terminal font metrics aligned with the PTY grid.\n"
            "  * Add fresh offline program isolation, syscall restrictions and kernel tests.\n"
            "  * Simplify Center home and show the welcome once by default.\n\n"
            " -- Invariant OS contributors <maintainers@invariant.invalid>  Fri, 16 Oct 2026 12:00:00 +0000\n"
        )
        (documentation / "changelog.gz").write_bytes(gzip.compress(changelog.encode(), mtime=0))
        (package / "etc/invariant-release").write_text(
            f'NAME="Invariant OS"\nVERSION="{version}"\nBASE="Debian 13"\nCHANNEL="developer alpha; experimental interactive installer"\n',
            encoding="utf-8",
        )
        control = package / "DEBIAN"
        control.mkdir()
        size_kib = sum(path.stat().st_size for path in package.rglob("*") if path.is_file()) // 1024 + 1
        (control / "control").write_text(
            "Package: invariant-desktop\n"
            f"Version: {debian_version}\n"
            "Section: x11\nPriority: optional\nArchitecture: amd64\n"
            "Maintainer: Invariant OS contributors <maintainers@invariant.invalid>\n"
            f"Installed-Size: {size_kib}\n"
            "Depends: python3 (>= 3.11), python3-pyside6.qtwidgets, python3-apt, python3-pyte, fonts-dejavu-core, bubblewrap (>= 0.9.0), libseccomp2, util-linux, systemd (>= 252), dbus-user-session, bash\n"
            "Recommends: konsole, dolphin, systemsettings, plasma-discover, plasma-systemmonitor, firefox-esr, kate, htop, flatpak, mmdebstrap, debian-archive-keyring\n"
            "Description: Invariant OS desktop prototype\n"
            " Native welcome center, read-only diagnostics, fixed desktop launchers\n"
            " and initial KDE defaults. This package does not install a bootloader\n"
            " or partition disks.\n",
            encoding="utf-8",
        )
        configs = sorted("/" + str(path.relative_to(package)) for path in (package / "etc").rglob("*") if path.is_file())
        (control / "conffiles").write_text("\n".join(configs) + "\n", encoding="utf-8")
        # GitHub browser uploads and Windows ZIP extraction can lose execute bits.
        for path in package.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        package.chmod(0o755)
        for name in ("invariant", "invariant-center", "invariant-launcher", "invariant-desktop-init"):
            (package / "usr/bin" / name).chmod(0o755)
        for name in ("ivc", "invariant-terminal", "invariant-system-terminal", "invariant-runtime", "invariant-run", "invariant-recover"):
            (package / "usr/bin" / name).chmod(0o755)
        guard.chmod(0o755)
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(package), str(destination)], check=True)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.output))


if __name__ == "__main__":
    main()
