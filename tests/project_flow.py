"""Disposable end-to-end projects for both headless and native installed gates."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def exercise_persistent_projects(*, wayland=None, capture=False):
    from ivproject import create_project
    from managed_launch import run_terminal
    from programming_check import persistent_source
    records = []
    native_high = None
    with tempfile.TemporaryDirectory(prefix='invariant-persistent-projects-') as temporary:
        base = Path(temporary)
        outside = base/'outside-must-stay.txt'
        outside.write_bytes(b'outside project selection')
        for language in ('high', 'low', 'c'):
            selected = base/language
            if language == 'c':
                selected.mkdir()
                source = selected/'main.c'
                source.write_text('#include <stdio.h>\nint main(void) { puts("original"); return 0; }\n')
                subprocess.run(['/usr/bin/git', '-c', 'init.defaultBranch=main', 'init', str(selected)],
                               capture_output=True, check=True, timeout=5)
                subprocess.run(['/usr/bin/git', '-C', str(selected), 'add', 'main.c'], check=True, timeout=5)
            else:
                source = create_project(selected, language).source
            original = source.read_bytes()
            addition = '# New edit while saving\n' if language == 'low' else '// New edit while saving\n'
            expected = (persistent_source(language)+addition).encode('utf-8')
            held, observations = [], []

            def observe(peer, _process):
                args = (peer.proc/'cmdline').read_bytes().split(b'\0')
                workspace = Path(os.fsdecode(args[args.index(b'--directory')+1]))
                private_root = peer.proc/'root'
                home = private_root/workspace.parent.relative_to('/')/'home'
                if (home/'.previous-instance').exists():
                    raise RuntimeError('A fresh instance imported the previous session cache marker.')
                copied = private_root/workspace.relative_to('/')/source.relative_to(selected)
                if copied.read_bytes() != (original if not observations else expected):
                    raise RuntimeError('A fresh app did not reopen the actual acknowledged host source.')
                descriptor = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                held.append(descriptor)  # Keep old filesystem alive so device IDs cannot be reused.
                marker = os.open('.previous-instance', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
                                 0o600, dir_fd=descriptor)
                os.close(marker)
                observations.append({'home_filesystem': os.fstat(descriptor).st_dev,
                                     'source_sha256_at_open': hashlib.sha256(copied.read_bytes()).hexdigest()})

            try:
                for number in range(2):
                    screenshots = capture and language == 'high' and number == 0
                    result = run_terminal(smoke=True, wayland=wayland, hold_seconds=2 if screenshots else 0,
                        smoke_capture=screenshots, project=selected, editable=True, project_test=True,
                        on_started=observe)
                    checks = {'returncode': result.returncode == 0, 'host_source': source.read_bytes() == expected,
                        'two_durable_saves': result.evidence['project']['durable_saves'] == 2,
                        'frontend_approved': bool(result.evidence['project'].get('frontend_approved')),
                        'workspace_granted': bool(result.evidence['profile']['project_workspace_granted']),
                        'app_scope_empty': bool(result.evidence['scope_empty_after_exit']),
                        'worker_scope_empty': bool(result.evidence['project'].get('worker_scope_empty_after_exit')),
                        'editor_workflow': b'Persistent Editor durable save/new-edit/PTY workflow passed: '+language.encode() in result.stdout,
                        'child_authority': b'Project child authority checks passed.' in result.stdout}
                    if not all(checks.values()):
                        raise RuntimeError('Persistent '+language+' project failed: '+json.dumps({
                            'instance': number+1, 'checks': checks, 'returncode': result.returncode,
                            'stdout': result.stdout.decode(errors='replace')[-4000:],
                            'stderr': result.stderr.decode(errors='replace')[-4000:]}))
                    if outside.read_bytes() != b'outside project selection':
                        raise RuntimeError('A programming instance changed a file outside its selected project.')
                    if (selected/'build').exists() or (selected/'c-program').exists():
                        raise RuntimeError('An untrusted app build wrote directly into the host project.')
                    records.append({'language': language, 'instance': number+1,
                        'durable_saves': result.evidence['project']['durable_saves'],
                        'private_home_filesystem': observations[-1]['home_filesystem'],
                        'opened_source_sha256': observations[-1]['source_sha256_at_open'],
                        'saved_source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                        'fresh_cache': True, 'outside_preserved': True, 'builds_private': True,
                        'scope_empty_after_exit': True, 'native_wayland': result.evidence['profile']['native_wayland']})
                    if screenshots:
                        native_high = dict(result.evidence, returncode=result.returncode,
                            stdout=result.stdout.decode(errors='replace'), stderr=result.stderr.decode(errors='replace'))
                if observations[0]['home_filesystem'] == observations[1]['home_filesystem']:
                    raise RuntimeError('Independent app instances shared their retained private home filesystem.')
            finally:
                for descriptor in held:
                    os.close(descriptor)
    return {'sessions': records, 'native_high': native_high, 'passed': len(records) == 6}
