#!/usr/bin/env python3
"""Create a new, credential-free, read-only VM test payload from this checkout."""
import argparse
import hashlib
import importlib.util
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
    (output/'scripts').mkdir()
    (output/'native').mkdir()

    def copy(relative: str) -> None:
        source = ROOT/relative
        if (source.is_symlink() or not source.resolve(strict=True).is_relative_to(ROOT.resolve())
                or any(parent.is_symlink() for parent in source.parents if parent.is_relative_to(ROOT))):
            raise ValueError('Security payload does not follow source symlinks')
        (output/relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output/relative)

    for source in sorted((ROOT/'app').glob('*.py')):
        copy('app/'+source.name)
    for relative in ('tests/test_sandbox.py', 'tests/test_runtime_bytecode.py', 'tests/test_draft_store.py', 'tests/test_session_quiesce.py', 'tests/test_launch_guard.py', 'tests/test_guard_identity.py', 'tests/test_flatpak_runtime.py',
                     'tests/test_flatpak_scope.py', 'tests/test_managed_launch.py', 'tests/test_preparation_view.py', 'tests/test_compiler.py', 'tests/test_project_store.py', 'tests/test_project_channel.py', 'tests/test_project_worker.py', 'tests/test_frontend_guard.py', 'tests/test_project_editor.py', 'tests/test_recovery.py', 'tests/test_project_tree.py', 'tests/test_workspace_changes.py', 'tests/project_flow.py', 'tests/recovery_flow.py', 'tests/draft_flow.py',
                     'tests/test_runtime_jobs.py', 'packaging/root/usr/bin/invariant-runtime',
                     'scripts/build-launch-guard.py', 'native/launch-guard.c',
                     'native/flatpak-probe.c',
                     'packaging/root/usr/lib/systemd/user/app-flatpak-.scope.d/50-invariant.conf'):
        copy(relative)
    copy('tests/default_entry_flow.py')
    copy('tests/test_aggregate_scope.py')
    copy('tests/local_worker_policy.py')
    copy('tests/native_desktop_lease.py')
    copy('tests/test_compiler_functions.py')
    copy('tests/test_project_io.py')
    copy('tests/test_ivproject.py')
    copy('examples/functions.iv')
    copy('examples/functions.ivl')
    for name in ('guest-security-check.py', 'guest-desktop-check.py', 'programming_benchmark.py', 'guest_fixture.py', 'vm_refresh.py'):
        source = ROOT/'scripts'/name
        if source.is_symlink() or not source.resolve(strict=True).is_relative_to(ROOT.resolve()):
            raise ValueError('Security payload does not follow source symlinks')
        shutil.copyfile(source, output/name)
    # Test current installed code as well as the read-only controller source.
    # The fixed package allowlist excludes repository credentials/user files.
    spec = importlib.util.spec_from_file_location('security_payload_package', ROOT/'scripts/make-deb.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    package = builder.build(output/'packages')
    package.rename(output/'packages/invariant-desktop.deb')
    hashes = {path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(output.rglob('*')) if path.is_file()}
    (output/'source-hashes.json').write_text(json.dumps({'commit': os.environ.get('GITHUB_SHA'), 'files': hashes}, indent=2)+'\n')
    for path in output.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    prepare(parser.parse_args().output)
