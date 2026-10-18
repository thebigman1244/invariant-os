"""Exercise installed desktop entries with the actual registered private runtime."""
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile


def exercise_default_entries(*, wayland=None):
    from ivproject import create_project
    from managed_runtime import open_registered_runtime
    registration = open_registered_runtime()
    sessions = []
    with tempfile.TemporaryDirectory(prefix='invariant-default-entries-') as temporary:
        root = Path(temporary)
        project = create_project(root/'chosen project', name='entry')
        notes = project.root/'notes.txt'
        notes.write_text('Keep this chosen project unchanged.\n')
        outside = root/'outside.txt'
        outside.write_text('This file is outside the chosen folder.\n')
        files = (project.source, project.root/'invariant.toml', notes, outside)
        before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
        environment = dict(os.environ)
        environment.pop('DISPLAY', None)
        environment.pop('WAYLAND_DISPLAY', None)
        environment.pop('QT_QPA_PLATFORM', None)
        if wayland is not None:
            environment['WAYLAND_DISPLAY'] = wayland
        for name, editor in (('invariant-terminal', False), ('invariant-editor', True)):
            entry = configparser.ConfigParser(interpolation=None)
            entry.read('/usr/share/applications/'+name+'.desktop')
            desktop = entry['Desktop Entry']
            assert not desktop.getboolean('DBusActivatable', fallback=False)
            assert not desktop.getboolean('Terminal', fallback=False)
            command = shlex.split(desktop['Exec'])
            assert all('%' not in argument for argument in command), command
            result = subprocess.run([*command, '--project', str(project.root), '--edit', '--smoke-test'],
                env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            assert result.returncode == 0, (name, result.stdout[-8000:], result.stderr[-8000:])
            matches = re.findall(rb'(?m)^INVARIANT_SESSION_RESULT (\{[^\r\n]{1,16384}\})$', result.stdout)
            assert len(matches) == 1, result.stdout[-8000:]
            proof = json.loads(matches[0])
            assert proof['passed'] is True and proof['generation'] == registration.generation.name
            assert proof['private_state'] is True and proof['scope_empty_after_exit'] is True
            assert type(proof['private_state_filesystem']) is int and proof['private_state_filesystem'] > 0
            assert proof['native_wayland'] is (wayland is not None)
            assert proof['startup_editor_opened'] is editor
            assert proof['kernel_limits']['memory.max'] == '1073741824'
            assert proof['kernel_limits']['pids.max'] == '64'
            assert proof['kernel_limits']['memory.oom.group'] == '1'
            assert proof['aggregate']['verified'] is True
            assert proof['aggregate']['tasks_max'] == 256
            assert proof['aggregate']['cpu_weight'] == 80
            assert Path(proof['aggregate']['app_scope']).parent.as_posix() == proof['aggregate']['group']
            preparation = proof['preparation_resources']
            assert preparation['verified'] is True and preparation['tasks_max'] == 32
            assert preparation['memory_max'] == 512*1024*1024
            assert preparation['aggregate_group'] == proof['aggregate']['group']
            assert Path(preparation['scope']).parent.as_posix() == proof['aggregate']['group']
            assert proof['preparation_scope_empty_after_exit'] is True
            access = proof['project']
            assert access['editable'] is True and access['frontend_approved'] is True
            assert access['worker_scope_empty_after_exit'] is True
            assert Path(access['aggregate_group']).parent.as_posix() == proof['aggregate']['group']
            assert access['durable_saves'] == access['durable_mutations'] == 0
            assert before == {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
            sessions.append({'desktop_entry': name, **proof})
        assert sessions[0]['instance_id'] != sessions[1]['instance_id']
        # private_state confirms the pinned preparation verifier checked empty
        # home/config/data/cache before approval. A released tmpfs device number
        # can be reused immediately; the separate process test deliberately
        # holds old directories open when comparing filesystem identities.
    return {'passed': True, 'generation': registration.generation.name, 'sessions': sessions}
