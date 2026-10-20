"""Actual image-hook namespace setup in a chroot without a root mount."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r"""
import json,os,re,shutil,subprocess,sys
from pathlib import Path
source=Path(sys.argv[1]);root=Path(sys.argv[2])/'chroot';root.mkdir()

def command(args):
    return subprocess.run(args,capture_output=True,text=True,timeout=8)

def checked(args):
    result=command(args)
    if result.returncode: raise RuntimeError(result.stdout+result.stderr)
    return result.stdout

def copy(path):
    target=root/path.lstrip('/')
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        shutil.copyfile(path,target);target.chmod(0o755)

version='python'+str(sys.version_info.major)+'.'+str(sys.version_info.minor)
executables=('/bin/sh','/usr/bin/mount','/usr/bin/umount','/usr/bin/unshare',
    '/usr/bin/setpriv','/usr/bin/mktemp','/usr/bin/rmdir','/usr/sbin/chroot','/usr/bin/'+version)
for executable in executables:
    copy(executable)
    dependencies=checked(['/usr/bin/ldd',executable])
    for line in dependencies.splitlines():
        match=re.search(r'(?:=>\s+)?(/[^\s]+)\s+\(',line)
        if match:copy(match[1])
(root/'usr/bin/python3').symlink_to(version)
for name in ('proc','dev','tmp','run','usr/lib/'+version):
    (root/name).mkdir(parents=True,exist_ok=True)
(root/'dev/null').touch()
checked(['/usr/bin/mount','--bind','/dev/null',str(root/'dev/null')])
checked(['/usr/bin/mount','--bind','/usr/lib/'+version,str(root/'usr/lib'/version)])
checked(['/usr/bin/mount','-o','remount,bind,ro',str(root/'usr/lib'/version)])
checked(['/usr/bin/mount','-t','proc','proc',str(root/'proc')])
library=root/'usr/lib/invariant';library.mkdir()
for path in (source/'app').glob('*.py'):
    shutil.copyfile(path,library/path.name)

# Only the refresh operation is replaced by an observational probe. The hook
# wrapper, installed module's _run and real Linux namespaces remain actual.
probe='''import json,os,subprocess,sys
from pathlib import Path
sys.path.insert(0,'/usr/lib/invariant')
from managed_runtime import _run
command="import json,os;from pathlib import Path;print(json.dumps({'pid':os.getpid(),'ppid':os.getppid(),'proc_pid':int(Path('/proc/self/stat').read_text().split()[0]),'mount_ns':os.stat('/proc/self/ns/mnt').st_ino,'pid_ns':os.stat('/proc/self/ns/pid').st_ino,'net_ns':os.stat('/proc/self/ns/net').st_ino}))"
try:
    job=_run(['/usr/bin/python3','-I','-c',command],capture=True,timeout=5)
except subprocess.CalledProcessError as error:
    sys.stderr.write(error.stderr or '')
    raise
print(json.dumps({'job':json.loads(job.stdout),'hook_mount_ns':os.stat('/proc/self/ns/mnt').st_ino,'hook_pid_ns':os.stat('/proc/self/ns/pid').st_ino,'hook_net_ns':os.stat('/proc/self/ns/net').st_ino}),flush=True)
raise SystemExit(17 if Path('/fail-refresh').exists() else 0)
'''
(root/'probe.py').write_text(probe,encoding='utf-8')
entry=root/'usr/bin/invariant-runtime'
entry.write_text('#!/bin/sh\nexec /usr/bin/python3 -I /probe.py\n',encoding='utf-8');entry.chmod(0o755)
prefix=['/usr/sbin/chroot',str(root)]
before=Path('/proc/self/mountinfo').read_bytes()
outer_mount=os.stat('/proc/self/ns/mnt').st_ino
baseline=command(prefix+['/usr/bin/invariant-runtime','refresh'])
assert baseline.returncode!=0 and 'cannot change root filesystem propagation' in baseline.stderr,baseline.stderr
hook=json.loads(sys.argv[3])
normal=command(prefix+hook)
assert normal.returncode==0,normal.stdout+normal.stderr
value=json.loads(normal.stdout);job=value['job']
assert job['pid']>1 and job['ppid']==1 and job['pid']==job['proc_pid']
assert job['pid_ns']!=value['hook_pid_ns']
assert job['mount_ns']!=value['hook_mount_ns'] and value['hook_mount_ns']!=outer_mount
assert job['net_ns']==value['hook_net_ns']
assert Path('/proc/self/mountinfo').read_bytes()==before
assert not list((root/'run').glob('invariant-image-root.*'))
(root/'fail-refresh').touch()
failed=command(prefix+hook)
assert failed.returncode==17,failed.stdout+failed.stderr
assert Path('/proc/self/mountinfo').read_bytes()==before
assert not list((root/'run').glob('invariant-image-root.*'))
print(json.dumps({'baseline_refused':True,'private_pid_and_mounts':True,
    'same_network_view':True,'success_and_failure_mount_cleanup':True,'probe':value}))
"""


@unittest.skipUnless(sys.platform == 'linux', 'Actual Linux image-builder namespaces')
class ImageBuildNamespaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probe = subprocess.run(['/usr/bin/unshare', '--user', '--map-root-user',
            '--pid', '--fork', '--mount-proc', '--kill-child=KILL',
            '--propagation', 'private', '--', '/usr/bin/true'],
            capture_output=True, text=True, timeout=5)
        if probe.returncode:
            if os.environ.get('INVARIANT_REQUIRE_PREPARATION_TESTS') == '1':
                raise RuntimeError('Required image mount namespace fixture unavailable: '+probe.stderr)
            raise unittest.SkipTest('Disposable user/mount namespaces unavailable')

    def test_chroot_refresh_preserves_job_supervision_and_removes_temporary_mounts(self):
        source = (ROOT/'live/config/hooks/live/060-managed-runtime.hook.chroot').read_text(encoding='utf-8')
        start = source.index('/usr/bin/unshare ')
        end = source.index('/usr/bin/python3 -I -', start)
        arguments = shlex.split(source[start:end])
        self.assertEqual(arguments[:7], ['/usr/bin/unshare', '--mount', '--propagation',
            'unchanged', '--', '/bin/sh', '-eu'])
        with tempfile.TemporaryDirectory(prefix='invariant-image-namespace-') as folder:
            original_mounts = Path('/proc/self/mountinfo').read_bytes()
            result = subprocess.run(['/usr/bin/unshare', '--user', '--map-root-user',
                '--pid', '--fork', '--mount-proc', '--kill-child=KILL',
                '--propagation', 'private', '--', sys.executable, '-I', '-c',
                FIXTURE, str(ROOT), folder, json.dumps(arguments)],
                capture_output=True, text=True, timeout=25)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(all(report[key] is True for key in ('baseline_refused',
                'private_pid_and_mounts', 'same_network_view', 'success_and_failure_mount_cleanup')))
            self.assertEqual(Path('/proc/self/mountinfo').read_bytes(), original_mounts)
