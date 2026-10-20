"""Root-maintained Debian runtime generations for Invariant programming apps.

Refresh is an administrator operation. Launch preflight only reads fixed,
root-owned state; it never accepts a user runtime, repository or command.
Existing generations remain in place while apps may still be using them.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

from instance_profile import ExpectedDeployment

STORE = Path('/var/lib/invariant/managed')
REGISTRY = STORE/'current.json'
IMAGE_MANIFEST = Path('/usr/share/invariant/managed-image.json')
STATUS = Path('/var/lib/dpkg/status')
REGISTRY_MAX = 2 * 1024 * 1024
HOST_PACKAGE_POLICY = 'registered-host-packages-v1'
LIVE_ONLY_PACKAGES = frozenset(('live-boot', 'live-boot-initramfs-tools', 'live-config', 'live-config-systemd'))
LIVE_ONLY_PACKAGE_IDS = frozenset(name+':all' for name in LIVE_ONLY_PACKAGES)
MAX_HOST_PACKAGES = 10000
LIBRARY = Path('/usr/lib/invariant')
APPLICATION = 'org.invariant.Terminal'
RUNTIME = 'org.invariant.Debian13'
BRANCH = 'debian13'
MODULES = ('terminal.py', 'terminal_pty.py', 'terminal_child.py', 'terminal_stream.py',
           'ivcompiler.py', 'ivproject.py', 'ivsyntax.py', 'ivnative.py', 'ivfiles.py', 'ivwinfiles.py',
           'sandbox.py', 'isolation_scope.py', 'programming_check.py', 'programming_style.py', 'editor.py', 'editor_files.py',
           'frontend_guard.py', 'project_client.py', 'workspace_changes.py', 'project_review.py', 'release.json')
PACKAGES = ('bash', 'coreutils', 'findutils', 'grep', 'sed', 'python3',
            'python3-pyside6.qtwidgets', 'python3-pyte', 'qt6-wayland',
            'fonts-dejavu-core', 'fontconfig', 'ca-certificates', 'debian-archive-keyring',
            'kate', 'gcc', 'g++', 'make', 'git', 'ripgrep')
SOURCES = ('deb https://deb.debian.org/debian trixie main',
           'deb https://deb.debian.org/debian trixie-updates main',
           'deb https://security.debian.org/debian-security trixie-security main')
ROOT_ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/root',
            'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'DEBIAN_FRONTEND': 'noninteractive'}
MOUNTINFO = Path('/proc/self/mountinfo')

# Keep PID 1 separate from the command: a package tool may change credentials,
# which can clear its own parent-death signal. This supervisor never does.
RUNTIME_JOB_INIT = r'''
import os,signal,subprocess,sys,time
from pathlib import Path
if os.getpid()!=1:
    raise SystemExit(125)
def interrupted(signum,frame):
    raise SystemExit(128+signum)
signal.signal(signal.SIGINT,interrupted)
signal.signal(signal.SIGTERM,interrupted)
process=subprocess.Popen(sys.argv[1:])
status=process.wait()
if status==0:
    deadline=time.monotonic()+2
    while True:
        live=False
        for entry in Path('/proc').iterdir():
            if not entry.name.isdecimal() or entry.name=='1': continue
            try: rows=(entry/'status').read_text().splitlines()
            # procfs may report either error when the task exits during read.
            except (FileNotFoundError,ProcessLookupError): continue
            state=next((row.split()[1] for row in rows if row.startswith('State:')),None)
            if state not in ('Z','X'): live=True
        if not live: break
        if time.monotonic()>=deadline:
            print('runtime command left a live descendant; generation not completed',file=sys.stderr)
            status=125
            break
        time.sleep(.02)
raise SystemExit(status if status>=0 else 128-status)
'''

# setpriv installs the parent-death signal before this bootstrap runs. Check
# the expected parent too, covering death before setpriv could install it.
RUNTIME_JOB_BOOTSTRAP = r'''
import os,sys
if os.getppid()!=int(sys.argv[1]):
    raise SystemExit(125)
os.execv('/usr/bin/unshare',['/usr/bin/unshare','--pid','--fork','--mount-proc',
    '--kill-child=KILL','--','/usr/bin/python3','-I','-c',sys.argv[2],*sys.argv[3:]])
'''

# Run with the clean target's own interpreter, before its /usr is exported.
# OSTree normalizes source mtimes, so Debian's timestamp pycs become stale.
# Checked hashes retain source validation without creating writable user caches.
RUNTIME_BYTECODE_SCRIPT = r'''
import compileall,importlib.util,json,pathlib,py_compile,struct,sys,sysconfig
roots=sys.argv[1:] or [sysconfig.get_path('stdlib'),'/usr/lib/python3/dist-packages']
count=skipped=0
for name in roots:
    root=pathlib.Path(name)
    if not root.is_dir():
        raise RuntimeError('A target Python library directory is missing')
    if not compileall.compile_dir(str(root),force=True,quiet=1,
            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,limit_sl_dest=str(root)):
        raise RuntimeError('Target Python bytecode compilation failed')
    for source in root.rglob('*.py'):
        if not source.resolve().is_relative_to(root.resolve()):
            skipped+=1
            continue
        cache=pathlib.Path(importlib.util.cache_from_source(str(source)))
        header=cache.read_bytes()[:16]
        if (len(header)!=16 or header[:4]!=importlib.util.MAGIC_NUMBER
                or struct.unpack_from('<I',header,4)[0]!=3
                or header[8:16]!=importlib.util.source_hash(source.read_bytes())):
            raise RuntimeError('A target Python cache did not verify its source')
        count+=1
if not count:
    raise RuntimeError('The target Python library inventory is empty')
print(json.dumps({'format':1,'python_version':sys.version.split()[0],
    'cache_tag':sys.implementation.cache_tag,'magic':importlib.util.MAGIC_NUMBER.hex(),
    'invalidation_mode':'checked-hash','roots':roots,'source_files':count,
    'external_sources_skipped':skipped}))
'''


class ManagedRuntimeError(ValueError):
    pass


def _root_directory(path: Path) -> None:
    """Walk absolute directory names without symlink traversal."""
    if not path.is_absolute() or '..' in path.parts:
        raise ManagedRuntimeError('invalid managed runtime path')
    descriptor = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ManagedRuntimeError('the managed runtime has an untrusted filesystem root')
        for name in path.parts[1:]:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            info = os.fstat(descriptor)
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ManagedRuntimeError('the managed runtime has a writable or untrusted directory')
    except OSError as error:
        raise ManagedRuntimeError('the managed runtime directory is unavailable') from error
    finally:
        os.close(descriptor)


def _read_root(path: Path, maximum: int) -> bytes:
    _root_directory(path.parent)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                or not 0 < info.st_size <= maximum):
            raise ManagedRuntimeError('the managed runtime has an unsafe registration or input file')
        data = os.read(descriptor, maximum+1)
        after = os.fstat(descriptor)
        if (len(data) != info.st_size or len(data) > maximum
                or (info.st_size, info.st_mtime_ns, info.st_ctime_ns) !=
                   (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ManagedRuntimeError('the managed runtime input changed during inspection')
        return data
    finally:
        os.close(descriptor)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ManagedRuntimeError('duplicate managed runtime registration field')
        result[name] = value
    return result


def _package_digests(raw: bytes) -> dict[str,str]:
    """Pin every original host package record; ignore four live-session records.

    New unrelated host packages do not change the already-pinned runtime or its
    host inputs. An existing registered package changing/disappearing still
    refuses launch. All program sources, deployments and backend checks remain.
    """
    try:
        text=raw.decode('utf-8')
        result={}
        seen=set()
        for paragraph in text.split('\n\n'):
            if not paragraph.strip():
                continue
            fields={}
            field=None
            for line in paragraph.splitlines():
                if line.startswith((' ','\t')):
                    if field is None:
                        raise ValueError('orphan package field continuation')
                    fields[field]+='\n'+line
                elif line:
                    name,separator,value=line.partition(':')
                    field=name.lower()
                    if not separator or not re.fullmatch('[a-z][a-z0-9-]{0,63}',field) or field in fields:
                        raise ValueError('invalid or duplicate package field')
                    fields[field]=value.removeprefix(' ')
            name=fields.get('package','')
            architecture=fields.get('architecture','')
            if (not re.fullmatch('[a-z0-9][a-z0-9+.-]{0,255}',name)
                    or not re.fullmatch('[a-z0-9][a-z0-9-]{0,31}',architecture)
                    or not re.fullmatch('[0-9][A-Za-z0-9.+:~-]{0,255}',fields.get('version',''))
                    or not re.fullmatch('[a-z-]+ [a-z-]+ [a-z-]+',fields.get('status',''))):
                raise ValueError('incomplete package record')
            identity=name+':'+architecture
            if identity in seen or len(seen)>=MAX_HOST_PACKAGES:
                raise ValueError('duplicate or excessive package records')
            seen.add(identity)
            if identity in LIVE_ONLY_PACKAGE_IDS:
                continue
            result[identity]=_digest(json.dumps(fields,sort_keys=True,separators=(',',':')).encode())
        if not result:
            raise ValueError('no registered host packages')
        return result
    except (ValueError,UnicodeError) as error:
        raise ManagedRuntimeError('the system package record is invalid') from error


def _generation_environment(generation: Path) -> dict[str, str]:
    # The runtime search must see neither ~/.local/share/flatpak nor other
    # installations. This store is deliberately NOT registered with the host
    # system helper: ordinary Flatpak install permissions cannot modify it.
    return dict(ROOT_ENV, FLATPAK_SYSTEM_DIR=str(generation/'installation'),
                FLATPAK_USER_DIR=str(generation/'empty-user'),
                FLATPAK_CONFIG_DIR=str(generation/'config'), FLATPAK_TTY_PROGRESS='0')


def launch_environment(runtime: RegisteredRuntime, scratch: Path, *, wayland: str | None = None) -> dict[str, str]:
    """Construct a fresh whitelist; never start Flatpak with the host environment."""
    import pwd
    from isolation_scope import manager_environment
    if os.getuid() == 0 or type(runtime) is not RegisteredRuntime:
        raise ManagedRuntimeError('an ordinary user and registered runtime are required')
    session = manager_environment()
    directory = Path(session['XDG_RUNTIME_DIR'])
    info = scratch.lstat()
    if (scratch.parent != directory or scratch.is_symlink() or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise ManagedRuntimeError('a fresh private launch directory is required')
    environment = _generation_environment(runtime.generation)
    environment.update(session)
    user = pwd.getpwuid(os.getuid())
    home = scratch/'home'
    home.mkdir(mode=0o700)
    # Flatpak also imports ~/.fonts implicitly. A fresh preparatory HOME keeps
    # those paths away from the real home before its private home is mounted.
    environment.update(HOME=str(home), USER=user.pw_name, LOGNAME=user.pw_name, SHELL='/bin/bash')
    environment.pop('DEBIAN_FRONTEND', None)
    for name, key in (('config', 'XDG_CONFIG_HOME'), ('data', 'XDG_DATA_HOME'), ('cache', 'XDG_CACHE_HOME')):
        path = scratch/name
        path.mkdir(mode=0o700)
        environment[key] = str(path)
    if wayland is not None:
        if not re.fullmatch(r'wayland-[0-9]{1,5}', wayland):
            raise ManagedRuntimeError('a local native Wayland display is required')
        display = (directory/wayland).lstat()
        if not stat.S_ISSOCK(display.st_mode) or display.st_uid != os.getuid():
            raise ManagedRuntimeError('the native Wayland display is unavailable')
        environment.update(WAYLAND_DISPLAY=wayland, QT_QPA_PLATFORM='wayland',
                           QT_QUICK_BACKEND='software', LIBGL_ALWAYS_SOFTWARE='1')
    return environment


@dataclass(frozen=True)
class RegisteredRuntime:
    expected: ExpectedDeployment
    generation: Path
    registration_sha256: str

    def assert_current(self) -> None:
        current = open_registered_runtime()
        if current != self:
            raise ManagedRuntimeError('the managed runtime changed; start a new app instance')


def open_registered_runtime() -> RegisteredRuntime:
    """Preflight BEFORE invoking Flatpak, which can execute runtime helpers."""
    if sys.platform != 'linux':
        raise ManagedRuntimeError('managed programming apps require Linux')
    try:
        raw = _read_root(REGISTRY, REGISTRY_MAX)
        record = json.loads(raw, object_pairs_hook=_unique)
        fields = {'format', 'generation', 'host_status_sha256', 'inputs', 'application',
                  'runtime', 'branch', 'app_commit', 'runtime_commit'}
        if type(record) is not dict or type(record.get('format')) is not int or record['format'] not in (1,2):
            raise ManagedRuntimeError('the managed runtime registration is invalid')
        if record['format']==2:
            fields |= {'host_package_policy','host_package_digests'}
            packages=record.get('host_package_digests')
            if (record.get('host_package_policy')!=HOST_PACKAGE_POLICY or type(packages) is not dict
                    or not 0<len(packages)<=MAX_HOST_PACKAGES
                    or any(not isinstance(name,str) or not re.fullmatch('[a-z0-9][a-z0-9+.-]{0,255}:[a-z0-9][a-z0-9-]{0,31}',name)
                        or name in LIVE_ONLY_PACKAGE_IDS
                        or not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value)
                        for name,value in packages.items())):
                raise ManagedRuntimeError('the managed runtime registration is invalid')
        if (set(record) != fields or not isinstance(record['generation'], str)
                or not re.fullmatch('[0-9a-f]{32}', record['generation'])
                or record['application'] != APPLICATION or record['runtime'] != RUNTIME
                or record['branch'] != BRANCH or type(record['inputs']) is not dict
                or set(record['inputs']) != set(MODULES)
                or any(not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value)
                       for value in [record['host_status_sha256'], record['app_commit'],
                                     record['runtime_commit'], *record['inputs'].values()])):
            raise ManagedRuntimeError('the managed runtime registration is invalid')
        status=_read_root(STATUS,32*1024*1024)
        if record['format']==1:
            changed=_digest(status)!=record['host_status_sha256']
        else:
            try:
                current=_package_digests(status)
            except ManagedRuntimeError as error:
                raise ManagedRuntimeError('system packages changed; the managed runtime needs a refresh') from error
            changed=any(current.get(name)!=value for name,value in record['host_package_digests'].items())
        if changed:
            raise ManagedRuntimeError('system packages changed; the managed runtime needs a refresh')
        for name, digest in record['inputs'].items():
            if _digest(_read_root(LIBRARY/name, 2*1024*1024)) != digest:
                raise ManagedRuntimeError('programming tools changed; the managed runtime needs a refresh')
        generation = STORE/'generations'/record['generation']
        for relative in ('installation', 'empty-user', 'config'):
            _root_directory(generation/relative)
        # No extra installation configuration or overrides can change what
        # Flatpak prepares before the entry guard. Refresh creates these empty.
        for relative in ('empty-user', 'config'):
            with os.scandir(generation/relative) as entries:
                if next(entries, None) is not None:
                    raise ManagedRuntimeError('the managed runtime search configuration changed')
        app_files = generation/'installation/app'/APPLICATION/'x86_64'/BRANCH/record['app_commit']/'files'
        runtime_files = generation/'installation/runtime'/RUNTIME/'x86_64'/BRANCH/record['runtime_commit']/'files'
        for path in (app_files, runtime_files):
            _root_directory(path)
        return RegisteredRuntime(ExpectedDeployment(APPLICATION,
            'runtime/'+RUNTIME+'/x86_64/'+BRANCH, BRANCH, record['app_commit'], record['runtime_commit'],
            app_files, runtime_files), generation, _digest(raw))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError) as error:
        raise ManagedRuntimeError('the managed runtime is unavailable; an administrator must refresh it') from error


def open_image_runtime() -> RegisteredRuntime:
    """Require the exact root-owned generation bundled by the image builder."""
    runtime = open_registered_runtime()
    try:
        record=json.loads(_read_root(IMAGE_MANIFEST,32768),object_pairs_hook=_unique)
    except (OSError,ValueError,UnicodeError) as error:
        raise ManagedRuntimeError('the bundled runtime image record is unavailable or invalid') from error
    expected={'format':1,'generation':runtime.generation.name,
        'app_commit':runtime.expected.app_commit,'runtime_commit':runtime.expected.runtime_commit,
        'registry_sha256':runtime.registration_sha256}
    if not isinstance(record,dict) or type(record.get('format')) is not int or record!=expected:
        raise ManagedRuntimeError('the current runtime does not match the bundled image generation')
    runtime.assert_current()
    return runtime


def _run(arguments: list[str], *, environment=None, capture=False, timeout=1800):
    if not arguments or not os.path.isabs(arguments[0]):
        raise ManagedRuntimeError('runtime commands require an absolute executable')
    # The namespace init owns every descendant, including new process sessions.
    # Killing this wrapper on timeout/cancellation also kills that init. Normal
    # init exit removes any leftover descendants before unshare returns.
    command = ['/usr/bin/setpriv','--pdeathsig','KILL','/usr/bin/python3','-I','-c',
               RUNTIME_JOB_BOOTSTRAP,str(os.getpid()),RUNTIME_JOB_INIT,*arguments]
    return subprocess.run(command, env=environment or ROOT_ENV, check=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None)


def _secure_tree(root: Path) -> None:
    """Only manager-created trees: remove writable ownership and elevated bits."""
    for base, directories, files in os.walk(root, followlinks=False):
        for path in [Path(base), *(Path(base)/name for name in directories+files)]:
            info = path.lstat()
            os.chown(path, 0, 0, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                continue
            if not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
                raise ManagedRuntimeError('unexpected special file in the managed runtime')
            path.chmod(stat.S_IMODE(info.st_mode) & ~0o6022)
            if 'security.capability' in os.listxattr(path):
                os.removexattr(path, 'security.capability')


def _discard_build_inputs(generation: Path) -> None:
    """Reclaim only manager-created scratch trees, before registration.

    Deployed files and the export repository remain intact. Never collect an
    older generation here: an existing application may still use its mounts.
    """
    _root_directory(generation)
    # Never recurse into a leftover bind/proc/device mount. Read the complete
    # kernel table; a large table must not hide a late mount entry.
    with MOUNTINFO.open(encoding='utf-8') as mounts:
        for line in mounts:
            fields = line.partition(' - ')[0].split()
            if len(fields) < 6:
                raise ManagedRuntimeError('cannot verify runtime build mount cleanup')
            target = Path(re.sub(r'\\(040|011|012|134)', lambda match: chr(int(match[1], 8)), fields[4]))
            if any(target.is_relative_to(generation/name) for name in ('sysroot', 'runtime-build', 'app-build')):
                raise ManagedRuntimeError('a runtime build mount is still present; no scratch data was removed')
    for name in ('sysroot', 'runtime-build', 'app-build'):
        scratch = generation/name
        try:
            scratch.lstat()
        except FileNotFoundError:
            continue
        _root_directory(scratch)  # Reject symlinks, unsafe ownership and modes.
        shutil.rmtree(scratch)


def _prepare_runtime_bytecode(sysroot: Path) -> dict:
    _root_directory(sysroot)
    output=_run(['/usr/sbin/chroot',str(sysroot),'/usr/bin/python3','-I','-c',
                 RUNTIME_BYTECODE_SCRIPT],capture=True).stdout
    if len(output)>32768:
        raise ManagedRuntimeError('the target Python cache report is too large')
    record=json.loads(output,object_pairs_hook=_unique)
    fields={'format','python_version','cache_tag','magic','invalidation_mode',
            'roots','source_files','external_sources_skipped'}
    if (not isinstance(record,dict) or set(record)!=fields
            or type(record['format']) is not int or record['format']!=1
            or record['invalidation_mode']!='checked-hash'
            or not isinstance(record['python_version'],str)
            or not re.fullmatch(r'3\.[0-9]{1,2}\.[0-9]{1,3}',record['python_version'])
            or record['cache_tag']!='cpython-'+''.join(record['python_version'].split('.')[:2])
            or not isinstance(record['magic'],str) or not re.fullmatch('[0-9a-f]{8}',record['magic'])
            or record['roots']!=['/usr/lib/python'+'.'.join(record['python_version'].split('.')[:2]),
                                '/usr/lib/python3/dist-packages']
            or type(record['source_files']) is not int or record['source_files']<=0
            or type(record['external_sources_skipped']) is not int or record['external_sources_skipped']<0):
        raise ManagedRuntimeError('the target Python cache report is invalid')
    return record


def _make_runtime(generation: Path, inputs: dict[str, str]) -> tuple[str, str]:
    sysroot = generation/'sysroot'
    _run(['/usr/bin/mmdebstrap', '--variant=apt', '--mode=root', '--format=directory',
          '--architectures=amd64', '--skip=cleanup/apt/lists',
          '--aptopt=Acquire::Retries "3"',
          '--keyring=/usr/share/keyrings/debian-archive-keyring.gpg',
          '--include='+','.join(PACKAGES), 'trixie', str(sysroot), *SOURCES])
    # This is a clean APT-created root. Never copy the host's /usr or /etc.
    packages = _run(['/usr/sbin/chroot', str(sysroot), '/usr/bin/dpkg-query', '-W',
                     '-f=${binary:Package}\t${Version}\t${Architecture}\n'], capture=True).stdout
    releases = {path.name: _digest(path.read_bytes())
                for path in sorted((sysroot/'var/lib/apt/lists').glob('*InRelease'))}
    if len(releases) != 3:
        raise ManagedRuntimeError('all three signed Debian release records are required')
    bytecode=_prepare_runtime_bytecode(sysroot)
    runtime = generation/'runtime-build'
    runtime.mkdir()
    shutil.move(str(sysroot/'usr'), runtime/'usr')
    # Debian alternatives/configuration are private runtime data. Host accounts,
    # machine identity, network credentials and administrator configuration are
    # never imported into this snapshot.
    (runtime/'usr/etc').mkdir(exist_ok=True)
    for name in ('alternatives', 'fonts', 'ssl', 'bash.bashrc', 'inputrc'):
        source = sysroot/'etc'/name
        if source.is_dir():
            shutil.copytree(source, runtime/'usr/etc'/name, symlinks=True)
        elif source.is_file():
            shutil.copyfile(source, runtime/'usr/etc'/name)
    local = runtime/'usr/local'
    if local.exists():
        shutil.rmtree(local)
    provenance = runtime/'usr/share/invariant'
    provenance.mkdir(parents=True, exist_ok=True)
    (provenance/'runtime-provenance.json').write_text(json.dumps({
        'format': 1, 'suite': 'trixie', 'sources': SOURCES,
        'signed_release_sha256': releases, 'packages_tsv': packages,
        'python_bytecode':bytecode,
    }, indent=2)+'\n', encoding='utf-8')
    (runtime/'files').mkdir()
    (runtime/'metadata').write_text('[Runtime]\nname='+RUNTIME+'\n', encoding='utf-8')
    app = generation/'app-build'
    library = app/'files/lib/invariant'
    library.mkdir(parents=True)
    (app/'export').mkdir()
    (app/'files/bin').mkdir()
    licenses = app/'files/share/licenses/invariant'
    licenses.mkdir(parents=True)
    (licenses/'copyright').write_bytes(_read_root(Path('/usr/share/doc/invariant-desktop/copyright'), 2*1024*1024))
    for command, module in (('invariant-terminal', 'terminal.py'), ('ivc', 'ivcompiler.py')):
        wrapper = app/'files/bin'/command
        wrapper.write_text('#!/bin/sh\nexec /usr/bin/python3 /app/lib/invariant/'+module+' "$@"\n', encoding='utf-8')
        wrapper.chmod(0o755)
    for name, digest in inputs.items():
        data = _read_root(LIBRARY/name, 2*1024*1024)
        if _digest(data) != digest:
            raise ManagedRuntimeError('programming tools changed while building the runtime')
        (library/name).write_bytes(data)
    (app/'metadata').write_text('[Application]\nname='+APPLICATION+'\nruntime='+RUNTIME+
                               '/x86_64/'+BRANCH+'\ncommand=invariant-terminal\n', encoding='utf-8')
    for path in (runtime, app):
        _secure_tree(path)
    environment = _generation_environment(generation)
    for relative in ('installation', 'empty-user', 'config'):
        (generation/relative).mkdir(mode=0o755)
    repo = generation/'repo'
    _run(['/usr/bin/flatpak', 'build-export', '--runtime', str(repo), str(runtime), BRANCH], environment=environment)
    _run(['/usr/bin/flatpak', 'build-export', str(repo), str(app), BRANCH], environment=environment)
    _run(['/usr/bin/flatpak', '--system', 'remote-add', '--no-gpg-verify', 'os-generated', repo.as_uri()], environment=environment)
    refs = ('runtime/'+RUNTIME+'/x86_64/'+BRANCH, 'app/'+APPLICATION+'/x86_64/'+BRANCH)
    _run(['/usr/bin/flatpak', '--system', 'install', '-y', '--noninteractive', '--no-related',
          'os-generated', *refs], environment=environment)
    commits = tuple(_run(['/usr/bin/flatpak', '--system', 'info', '--show-commit', ref],
                         environment=environment, capture=True).stdout.strip() for ref in refs)
    _secure_tree(generation/'installation')
    return commits[1], commits[0]


def refresh() -> RegisteredRuntime:
    if (sys.platform != 'linux' or os.geteuid() != 0
            or platform.machine().lower() not in ('x86_64', 'amd64')):
        raise ManagedRuntimeError('only an administrator can refresh the managed Debian runtime')
    import fcntl
    STORE.mkdir(parents=True, exist_ok=True, mode=0o755)
    _root_directory(STORE)
    lock = os.open(STORE/'refresh.lock', os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(lock)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
            raise ManagedRuntimeError('the managed runtime refresh lock is unsafe')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status_data = _read_root(STATUS,32*1024*1024)
        status_digest = _digest(status_data)
        host_packages = _package_digests(status_data)
        inputs = {name: _digest(_read_root(LIBRARY/name, 2*1024*1024)) for name in MODULES}
        generations = STORE/'generations'
        generations.mkdir(mode=0o755, exist_ok=True)
        _root_directory(generations)
        identity = uuid.uuid4().hex
        generation = generations/identity
        generation.mkdir(mode=0o755)
        app_commit, runtime_commit = _make_runtime(generation, inputs)
        if any(not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value)
               for value in (app_commit, runtime_commit)):
            raise ManagedRuntimeError('the runtime builder did not return valid deployment commits')
        for kind, name, commit in (('app', APPLICATION, app_commit), ('runtime', RUNTIME, runtime_commit)):
            _root_directory(generation/'installation'/kind/name/'x86_64'/BRANCH/commit/'files')
        for relative in ('empty-user', 'config'):
            _root_directory(generation/relative)
            with os.scandir(generation/relative) as entries:
                if next(entries, None) is not None:
                    raise ManagedRuntimeError('the runtime builder left unexpected search configuration')
        if _digest(_read_root(STATUS, 32*1024*1024)) != status_digest:
            raise ManagedRuntimeError('system packages changed during refresh; no new generation was registered')
        for name, digest in inputs.items():
            if _digest(_read_root(LIBRARY/name, 2*1024*1024)) != digest:
                raise ManagedRuntimeError('programming tools changed during refresh; no new generation was registered')
        _discard_build_inputs(generation)
        record = {'format': 2, 'generation': identity, 'host_status_sha256': status_digest,
                  'host_package_policy':HOST_PACKAGE_POLICY,'host_package_digests':host_packages,
                  'inputs': inputs, 'application': APPLICATION, 'runtime': RUNTIME, 'branch': BRANCH,
                  'app_commit': app_commit, 'runtime_commit': runtime_commit}
        data = (json.dumps(record, indent=2)+'\n').encode()
        if len(data)>REGISTRY_MAX:
            raise ManagedRuntimeError('the host package registration exceeds its bound')
        descriptor, temporary = tempfile.mkstemp(prefix='.current-', dir=STORE)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o644)
            os.replace(temporary, REGISTRY)
            directory = os.open(STORE, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return open_registered_runtime()
    except (OSError, subprocess.SubprocessError) as error:
        raise ManagedRuntimeError('managed runtime refresh did not complete; inspect runtime status before launching') from error
    finally:
        os.close(lock)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('refresh', 'status', 'check'))
    parser.add_argument('--image',action='store_true',help='Require the exact runtime bundled with the image')
    args = parser.parse_args()
    if args.image and args.command=='refresh':
        parser.error('--image verifies a bundled generation; choose status or check')
    try:
        image_runtime=open_image_runtime() if args.image else None
        if args.command == 'check':
            # This is an ordinary-user local check, not a refresh/install path.
            # It uses the registered pinned deployments and the normal launcher.
            from managed_launch import run_terminal
            display=os.environ.get('WAYLAND_DISPLAY') if os.environ.get('XDG_SESSION_TYPE')=='wayland' else None
            try:
                result=run_terminal(smoke=True,wayland=display)
            except ValueError as error:
                # The installed entry point uses runpy(__main__); the launcher
                # imports the named module. Normalize its separate exception
                # type into this entry point's diagnostic path.
                raise ManagedRuntimeError(str(error)) from error
            passed=(result.returncode==0 and result.evidence.get('scope_empty_after_exit') is True
                    and b'Invariant Terminal Qt/PTY smoke test passed.' in result.stdout
                    and (image_runtime is None or result.evidence['generation']==image_runtime.generation.name))
            report={'passed':passed,'generation':result.evidence['generation'],
                    'image_verified':image_runtime is not None,
                    'returncode':result.returncode,'scope_empty_after_exit':result.evidence.get('scope_empty_after_exit'),
                    'native_wayland':result.evidence['profile']['native_wayland'],
                    'kernel_limits':result.evidence['kernel_limits']}
            if not passed:
                report['stdout']=result.stdout.decode(errors='replace')[-4000:]
                report['stderr']=result.stderr.decode(errors='replace')[-4000:]
            print(json.dumps(report,indent=2))
            return 0 if passed else 1
        runtime = image_runtime or (refresh() if args.command == 'refresh' else open_registered_runtime())
        print(json.dumps({'application': runtime.expected.application,
                          'runtime': runtime.expected.runtime, 'generation': runtime.generation.name,
                          'image_verified':image_runtime is not None,
                          'app_commit': runtime.expected.app_commit,
                          'runtime_commit': runtime.expected.runtime_commit}, indent=2))
        return 0
    except KeyboardInterrupt:
        print('Invariant managed runtime: interrupted; inspect runtime status before launching',file=sys.stderr)
        return 130
    except ManagedRuntimeError as error:
        print('Invariant managed runtime: '+str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
