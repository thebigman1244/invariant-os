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
    from programming_check import persistent_source, session_binary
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
            fixture = selected/'session-work'
            (fixture/'empty').mkdir(parents=True)
            (fixture/'to-move').write_bytes(b'move this file\n')
            (fixture/'to-remove').write_bytes(b'remove this file\n')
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
                tree = private_root/workspace.relative_to('/')/'session-work'
                tree_reopened = not observations or ((tree/'deep/data.bin').read_bytes() == session_binary()
                    and (tree/'moved.txt').read_bytes() == b'move this file\n'
                    and (tree/'moved.txt').stat().st_mode & 0o777 == 0o750
                    and not (tree/'to-move').exists() and not (tree/'to-remove').exists()
                    and not (tree/'empty').exists()
                    and (tree/'final-counter.txt').read_bytes() == (fixture/'final-counter.txt').read_bytes())
                if not tree_reopened:
                    raise RuntimeError('The fresh app imported an incorrect kept terminal tree.')
                descriptor = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                held.append(descriptor)  # Keep old filesystem alive so device IDs cannot be reused.
                marker = os.open('.previous-instance', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
                                 0o600, dir_fd=descriptor)
                os.close(marker)
                observations.append({'home_filesystem': os.fstat(descriptor).st_dev,
                                     'source_sha256_at_open': hashlib.sha256(copied.read_bytes()).hexdigest(),
                                     'tree_reopened':tree_reopened})

            try:
                for number in range(2):
                    screenshots = capture and language == 'high' and number == 0
                    result = run_terminal(smoke=True, wayland=wayland, hold_seconds=2 if screenshots else 0,
                        smoke_capture=screenshots, project=selected, editable=True, project_test=True,
                        on_started=observe)
                    # A failed app may not have reached the checkpoint at all.
                    # Preserve its output before inspecting files it should save.
                    failure = {'instance': number+1, 'returncode': result.returncode,
                        'stdout': result.stdout.decode(errors='replace')[-4000:],
                        'stderr': result.stderr.decode(errors='replace')[-4000:]}
                    if result.returncode != 0:
                        failure['project'] = result.evidence.get('project', {})
                        raise RuntimeError('Persistent '+language+' project failed: '+json.dumps(failure))
                    tree_error = None
                    try:
                        kept_tree = ((fixture/'deep/data.bin').read_bytes() == session_binary()
                            and (fixture/'moved.txt').read_bytes() == b'move this file\n'
                            and (fixture/'moved.txt').stat().st_mode & 0o777 == 0o750
                            and not (fixture/'to-move').exists() and not (fixture/'to-remove').exists()
                            and not (fixture/'empty').exists()
                            and (fixture/'final-counter.txt').read_bytes().strip().isdigit())
                    except OSError as error:
                        kept_tree = False
                        tree_error = type(error).__name__+': '+str(error)
                    checks = {'returncode': result.returncode == 0, 'host_source': source.read_bytes() == expected,
                        'durable_saves': result.evidence['project']['durable_saves'] == (5 if number == 0 else 2),
                        'final_checkpoint': result.evidence['project']['final_checkpoints'] == (1 if number == 0 else 0)
                            and (number != 0 or result.evidence['project'].get('commands_stopped',0) > 0),
                        'durable_tree_operations':result.evidence['project']['durable_mutations'] == (4 if number == 0 else 0),
                        'frontend_approved': bool(result.evidence['project'].get('frontend_approved')),
                        'workspace_granted': bool(result.evidence['profile']['project_workspace_granted']),
                        'app_scope_empty': bool(result.evidence['scope_empty_after_exit']),
                        'worker_scope_empty': bool(result.evidence['project'].get('worker_scope_empty_after_exit')),
                        'editor_workflow': b'Persistent Editor durable save/new-edit/PTY workflow passed: '+language.encode() in result.stdout,
                        'child_authority': b'Project child authority checks passed.' in result.stdout,
                        'review_workflow': (b'Persistent Terminal review/keep workflow passed.' if number == 0
                            else b'Persistent Terminal kept tree reopened.') in result.stdout,
                        'final_review_workflow': number != 0 or
                            b'Persistent Terminal stopped-writer final review/keep/close passed.' in result.stdout,
                        'kept_tree': kept_tree}
                    if not all(checks.values()):
                        failure.update(checks=checks, tree_error=tree_error)
                        raise RuntimeError('Persistent '+language+' project failed: '+json.dumps(failure))
                    if outside.read_bytes() != b'outside project selection':
                        raise RuntimeError('A programming instance changed a file outside its selected project.')
                    if (selected/'build').exists() or (selected/'c-program').exists():
                        raise RuntimeError('An untrusted app build wrote directly into the host project.')
                    records.append({'language': language, 'instance': number+1,
                        'durable_saves': result.evidence['project']['durable_saves'],
                        'durable_mutations':result.evidence['project']['durable_mutations'],
                        'final_checkpoints':result.evidence['project']['final_checkpoints'],
                        'commands_stopped':result.evidence['project'].get('commands_stopped',0),
                        'final_counter_sha256':hashlib.sha256((fixture/'final-counter.txt').read_bytes()).hexdigest(),
                        'kept_tree':checks['kept_tree'],'tree_reopened':observations[-1]['tree_reopened'],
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
