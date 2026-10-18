"""Actual maintenance-job lifecycle checks in disposable nested namespaces."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHILD = r'''
import json,os,signal,sys,time
from pathlib import Path
signal.signal(signal.SIGTERM,signal.SIG_IGN)
Path(sys.argv[1],'child').write_text(json.dumps({'pid':os.getpid(),'sid':os.getsid(0)}))
time.sleep(60)
'''
JOB = r'''
import json,os,signal,subprocess,sys,time
from pathlib import Path
root=Path(sys.argv[1])
signal.signal(signal.SIGTERM,signal.SIG_IGN)
child=subprocess.Popen([sys.executable,'-I','-c',sys.argv[3],str(root)],
    start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
deadline=time.monotonic()+3
while not (root/'child').exists():
    if time.monotonic()>deadline: raise RuntimeError('Child did not start')
    time.sleep(.01)
(root/'ready').write_text(json.dumps({'pid':os.getpid(),'ppid':os.getppid(),
    'pid_ns':os.stat('/proc/self/ns/pid').st_ino,'child':child.pid}))
if sys.argv[2]=='exit': raise SystemExit(0)
time.sleep(60)
'''
COMMON = r'''
import json,os,select,signal,subprocess,sys,time
from pathlib import Path
from managed_runtime import _run
folder=Path(sys.argv[1])
def wait_ready(process=None):
    deadline=time.monotonic()+5
    while not (folder/'ready').exists():
        if process is not None and process.poll() is not None:
            raise RuntimeError('Caller exited before the job started')
        if time.monotonic()>deadline: raise RuntimeError('Job did not start')
        time.sleep(.01)
    return json.loads((folder/'ready').read_text())
def live_in_namespace(identity):
    if identity==os.stat('/proc/self/ns/pid').st_ino:
        raise RuntimeError('Job did not create its own PID namespace')
    live=[]
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal(): continue
        try:
            if (entry/'ns/pid').stat().st_ino!=identity: continue
            rows=(entry/'status').read_text().splitlines()
        except (FileNotFoundError,ProcessLookupError): continue
        state=next((row.split()[1] for row in rows if row.startswith('State:')),None)
        if state not in ('Z','X'): live.append(int(entry.name))
    return live
def empty(identity):
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        if not live_in_namespace(identity): return True
        time.sleep(.02)
    return False
'''


@unittest.skipUnless(sys.platform=='linux','Actual Linux maintenance namespaces')
class RuntimeJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probe=subprocess.run(['/usr/bin/unshare','--user','--map-root-user',
            '--pid','--fork','--mount-proc','--kill-child=KILL','--','/usr/bin/true'],
            capture_output=True,text=True,timeout=5)
        if probe.returncode:
            if any(os.environ.get(name)=='1' for name in
                    ('INVARIANT_REQUIRE_SANDBOX_TESTS','INVARIANT_REQUIRE_PREPARATION_TESTS')):
                raise RuntimeError('Required maintenance namespace fixture unavailable: '+probe.stderr)
            raise unittest.SkipTest('Unprivileged disposable user/PID/mount namespaces unavailable')

    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='invariant-runtime-job-')
        self.addCleanup(temporary.cleanup)
        self.folder=Path(temporary.name)

    def job(self,mode='hang'):
        return [sys.executable,'-I','-c',JOB,str(self.folder),mode,CHILD]

    def case(self,body,*,drop_admin=False):
        # The outer namespace is a cleanup backstop even when the assertion or
        # implementation fails. Tests must prove the inner job namespace died
        # before this outer namespace exits; the outer layer cannot pass them.
        code='import sys\nsys.path.insert(0,'+repr(str(ROOT/'app'))+')\n'+COMMON+'\n'+body
        args=['/usr/bin/unshare','--user','--map-root-user','--pid','--fork',
            '--mount-proc','--kill-child=KILL','--']
        if drop_admin:
            args+=['/usr/bin/setpriv','--bounding-set=-sys_admin','--']
        args+=[sys.executable,'-I','-c',code,str(self.folder)]
        result=subprocess.run(args,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        return json.loads(result.stdout)

    def test_job_has_private_pid_proc_mounts_and_keeps_its_explicit_environment(self):
        job=('import json,os;from pathlib import Path;print(json.dumps({"pid":os.getpid(),'
            '"ppid":os.getppid(),"proc_pid":int(Path("/proc/self/stat").read_text().split()[0]),'
            '"pid_ns":os.stat("/proc/self/ns/pid").st_ino,"mount_ns":os.stat("/proc/self/ns/mnt").st_ino,'
            '"network_ns":os.stat("/proc/self/ns/net").st_ino,"value":os.environ.get("JOB_VALUE")}))')
        body=('result=_run('+repr([sys.executable,'-I','-c',job])+',capture=True,timeout=5,'
            'environment={"PATH":"/usr/bin:/bin","HOME":"/","LANG":"C.UTF-8","JOB_VALUE":"fixture"})\n'
            'print(json.dumps({"job":json.loads(result.stdout),"parent_pid_ns":os.stat("/proc/self/ns/pid").st_ino,'
            '"parent_mount_ns":os.stat("/proc/self/ns/mnt").st_ino,"parent_net_ns":os.stat("/proc/self/ns/net").st_ino}))')
        result=self.case(body); job=result['job']
        self.assertGreater(job['pid'],1); self.assertEqual(job['ppid'],1)
        self.assertEqual(job['proc_pid'],job['pid'])
        self.assertNotEqual(job['pid_ns'],result['parent_pid_ns'])
        self.assertNotEqual(job['mount_ns'],result['parent_mount_ns'])
        self.assertEqual(job['network_ns'],result['parent_net_ns'])
        self.assertEqual(job['value'],'fixture')

    def test_successful_command_with_a_live_detached_writer_is_refused_and_cleaned(self):
        body=('status=0\ntry: _run('+repr(self.job('exit'))+',capture=True,timeout=8)\n'
            'except subprocess.CalledProcessError as error: status=error.returncode\n'
            'record=wait_ready(); child=json.loads((folder/"child").read_text())\n'
            'print(json.dumps({"status":status,"empty":empty(record["pid_ns"]),'
            '"new_session":child["pid"]==child["sid"]}))')
        result=self.case(body)
        self.assertEqual(result,{'status':125,'empty':True,'new_session':True})

    def test_timeout_kills_a_term_ignoring_child_in_a_new_session(self):
        body=('timed_out=False\ntry: _run('+repr(self.job())+',capture=True,timeout=1.2)\n'
            'except subprocess.TimeoutExpired: timed_out=True\n'
            'record=wait_ready(); print(json.dumps({"timeout":timed_out,"empty":empty(record["pid_ns"])}))')
        self.assertEqual(self.case(body),{'timeout':True,'empty':True})

    def test_killing_the_library_caller_also_kills_its_job_namespace(self):
        caller=('import sys;sys.path.insert(0,'+repr(str(ROOT/'app'))+');'
            'from managed_runtime import _run;_run('+repr(self.job())+',capture=True,timeout=60)')
        body=('caller=subprocess.Popen('+repr([sys.executable,'-I','-c',caller])+',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n'
            'try:\n record=wait_ready(caller); caller.kill(); status=caller.wait(timeout=5)\n'
            ' print(json.dumps({"status":status,"empty":empty(record["pid_ns"])}))\n'
            'finally:\n if caller.poll() is None: caller.kill(); caller.wait(timeout=5)')
        self.assertEqual(self.case(body),{'status':-9,'empty':True})

    def test_namespace_denial_does_not_execute_the_command_without_protection(self):
        marker=self.folder/'must-not-execute'
        command=[sys.executable,'-I','-c','from pathlib import Path;Path('+repr(str(marker))+').write_text("bad")']
        body=('failed=False\ntry: _run('+repr(command)+',capture=True,timeout=5)\n'
            'except subprocess.CalledProcessError: failed=True\n'
            'print(json.dumps({"failed":failed,"executed":(folder/"must-not-execute").exists()}))')
        self.assertEqual(self.case(body,drop_admin=True),{'failed':True,'executed':False})

    def test_public_cli_parent_death_closes_the_client_and_job(self):
        library=self.folder/'fixture-library'; library.mkdir()
        fake=('import sys\nsys.path.insert(0,'+repr(str(ROOT/'app'))+')\n'
            'from managed_runtime import _run\n_run('+repr(self.job())+',capture=True,timeout=60)\n')
        (library/'managed_runtime.py').write_text(fake)
        original=(ROOT/'packaging/root/usr/bin/invariant-runtime').read_text()
        self.assertEqual(original.count('"/usr/lib/invariant"'),1)
        # Only the module root in this test copy changes; the installed wrapper
        # uses its fixed root-owned /usr/lib/invariant path.
        literal=json.dumps(str(library)).replace("'","'\"'\"'")
        entry=self.folder/'client'; entry.write_text(original.replace('"/usr/lib/invariant"',literal))
        launcher=('import subprocess,time;from pathlib import Path;p=subprocess.Popen('+repr(['/bin/sh',str(entry),'refresh'])+');'
            'Path('+repr(str(self.folder/'cli-pid'))+').write_text(str(p.pid));time.sleep(60)')
        body=('parent=subprocess.Popen('+repr([sys.executable,'-I','-c',launcher])+',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n'
            'descriptor=None\ntry:\n record=wait_ready(parent); descriptor=os.pidfd_open(int((folder/"cli-pid").read_text()))\n'
            ' parent.kill(); parent.wait(timeout=5)\n'
            ' exited=bool(select.select([descriptor],[],[],3)[0])\n'
            ' print(json.dumps({"client_exited":exited,"empty":empty(record["pid_ns"])}))\n'
            'finally:\n if descriptor is not None: os.close(descriptor)\n'
            ' if parent.poll() is None: parent.kill(); parent.wait(timeout=5)')
        self.assertEqual(self.case(body),{'client_exited':True,'empty':True})
