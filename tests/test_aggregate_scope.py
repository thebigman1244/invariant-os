"""Root-policy authenticity and real sibling-scope resource exhaustion."""
import importlib.util
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
import aggregate_scope
from aggregate_scope import _Policy, _prepare
from flatpak_scope import apply_budget, scope_name
from guard_identity import _open_root_file, _read
from isolation_scope import ScopeBudget, ScopeError, control, manager_environment, populated
from launch_peer import open_launch_listener, receive_peer


def prepare_fixture() -> Path:
    """Root test setup only; never called by a product launch."""
    if os.getuid() != 0:
        raise PermissionError('Root prepares the owned test policy.')
    directory = Path(tempfile.mkdtemp(prefix='invariant-aggregate-',dir='/run'))
    directory.chmod(0o755)
    token = secrets.token_hex(6)
    unit = 'app-invariant'+token+'.slice'
    application = 'org.invariant.AggregateTest'+token
    base = Path('/run/systemd/user')
    base.mkdir(parents=True,exist_ok=True)
    fragment = base/unit
    percentage_unit=unit.removesuffix('.slice')+'p.slice'
    percentage_fragment=base/percentage_unit
    dropin = base/('app-flatpak-'+application+'-.scope.d')/'50-test.conf'
    dropin.parent.mkdir(mode=0o755,exist_ok=False)
    content = aggregate_scope.UNIT_CONTENT.replace(b'MemoryMax=60%',b'MemoryMax=160M').replace(
        b'TasksMax=256',b'TasksMax=32')
    scope_content = ('[Scope]\nSlice='+unit+'\nOOMPolicy=kill\nTimeoutStopSec=2s\n').encode()
    files=((fragment,content),(dropin,scope_content),(percentage_fragment,aggregate_scope.UNIT_CONTENT))
    for path,data in files:
        with path.open('xb') as stream:
            stream.write(data)
        path.chmod(0o644)
    record={'unit':unit,'application':application,'fragment':str(fragment),'tasks':32,
            'percentage_unit':percentage_unit,
            'files':[[str(path),data.decode()] for path,data in files]}
    (directory/'policy.json').write_text(json.dumps(record))
    (directory/'policy.json').chmod(0o644)
    return directory


def read_fixture(directory: Path) -> dict:
    descriptor = _open_root_file(directory/'policy.json',8192,0o644)
    try:
        raw,_ = _read(descriptor,8192)
        record=json.loads(raw)
    finally:
        os.close(descriptor)
    unit=record['unit']
    assert unit.startswith('app-invariant') and unit.endswith('.slice')
    token=unit[len('app-invariant'):-len('.slice')]
    assert len(token)==12 and all(c in '0123456789abcdef' for c in token)
    assert record['application']=='org.invariant.AggregateTest'+token
    base=Path('/run/systemd/user')
    assert record['fragment']==str(base/unit)
    assert record['percentage_unit']==unit.removesuffix('.slice')+'p.slice'
    assert [Path(row[0]) for row in record['files']]==[
        base/unit,base/('app-flatpak-'+record['application']+'-.scope.d')/'50-test.conf',
        base/record['percentage_unit']]
    return record


def cleanup_fixture(directory: Path) -> None:
    if os.getuid()!=0 or directory.parent!=Path('/run') or not directory.name.startswith('invariant-aggregate-'):
        raise ValueError('Unexpected root test fixture.')
    record=read_fixture(directory)
    for name,_ in record['files']:
        Path(name).unlink()
    Path(record['files'][1][0]).parent.rmdir()
    (directory/'policy.json').unlink()
    directory.rmdir()


@unittest.skipUnless(platform.system()=='Linux','Linux cgroup-v2 tests')
class AggregateScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            if os.getuid()==0 or not Path('/usr/bin/cc').is_file():
                raise ScopeError('An ordinary Linux user and native compiler are required.')
            cls.environment=manager_environment()
            path=os.environ.get('INVARIANT_AGGREGATE_TEST_ROOT')
            if not path:
                raise ScopeError('The owned aggregate test fixture is not prepared.')
            cls.record=read_fixture(Path(path))
            cls.policy=_Policy(cls.record['unit'],Path(cls.record['fragment']),
                tuple((Path(path),data.encode()) for path,data in cls.record['files']),tasks=32)
            result=control(cls.environment,'daemon-reload')
            if result.returncode:
                raise ScopeError(result.stderr)
            cls.temporary=tempfile.TemporaryDirectory(prefix='invariant-aggregate-guard-')
            cls.addClassCleanup(cls.temporary.cleanup)
            cls.binary=Path(cls.temporary.name)/'guard'
            spec=importlib.util.spec_from_file_location('aggregate_guard_builder',ROOT/'scripts/build-launch-guard.py')
            builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
            builder.build(cls.binary)
            cls.addClassCleanup(lambda:control(cls.environment,'stop',cls.policy.unit))
            cls.addClassCleanup(lambda:control(cls.environment,'stop',cls.record['percentage_unit']))
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            if os.environ.get('INVARIANT_REQUIRE_AGGREGATE_TESTS')=='1':
                raise
            raise unittest.SkipTest(str(error))

    def setUp(self):
        self.children=[]
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.pending=[]
        self.aggregate=_prepare(self.policy)

    def tearDown(self):
        for process,scope in self.children:
            scope.finish()
            process.communicate(timeout=5)
            self.assertFalse(populated(scope.group))

    def start(self,code,*,aggregate=True,instance=None,approve=True,application=None):
        instance=instance or str(secrets.randbits(32))
        application=application or self.record['application']
        unit=scope_name(application,instance)
        with open_launch_listener() as (listener,endpoint):
            token=secrets.token_hex(32)
            process=subprocess.Popen([str(self.binary),str(endpoint),token,'/usr/bin/python3','-I','-c',code],
                env=self.environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                result=subprocess.run(['/usr/bin/gdbus','call','--session','--dest','org.freedesktop.systemd1',
                    '--object-path','/org/freedesktop/systemd1','--method',
                    'org.freedesktop.systemd1.Manager.StartTransientUnit',unit,'fail',
                    "[('PIDs', <[uint32 "+str(process.pid)+"]>)]",'[]'],
                    env=self.environment,capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,0,result.stderr)
                connection=self.stack.enter_context(listener.accept()[0])
                peer=self.stack.enter_context(receive_peer(connection,token))
                # StartTransientUnit returns a job path before the migration
                # completes. Flatpak waits for JobRemoved before proceeding.
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    status=control(self.environment,'show',unit,'--property=ActiveState','--property=ControlGroup')
                    fields=dict(line.split('=',1) for line in status.stdout.splitlines() if '=' in line)
                    current=(peer.proc/'cgroup').read_text().strip()
                    if fields.get('ActiveState')=='active' and current=='0::'+fields.get('ControlGroup',''):
                        break
                    time.sleep(.01)
                else:
                    self.fail('The fixture scope did not finish moving its blocked guard.')
                scope=apply_budget(peer,application,instance,ScopeBudget(memory=160*1024*1024),
                    aggregate=self.aggregate if aggregate else None)
                self.children.append((process,scope))
                if aggregate:
                    self.aggregate.verify_member(scope.group)
                if approve:
                    connection.send(b'G')
                else:
                    self.pending.append((connection,peer,scope))
            except BaseException:
                control(self.environment,'kill','--signal=KILL','--kill-whom=all',unit)
                control(self.environment,'stop','--no-block',unit)
                if process.poll() is None: process.kill()
                process.communicate(timeout=5)
                raise
        return process,scope

    def approve_pending(self):
        for connection,peer,scope in self.pending:
            scope.verify(peer)
            connection.send(b'G')
        self.pending.clear()

    def test_pinned_root_policy_and_membership_precede_native_execution(self):
        process,scope=self.start('print("aggregate-approved",flush=True)')
        output,error=process.communicate(timeout=5)
        self.assertEqual(process.returncode,0,error)
        self.assertIn(b'aggregate-approved',output)
        self.assertEqual(scope.group.parent,self.aggregate.group)
        self.assertTrue(self.aggregate.evidence()['verified'])
        self.assertEqual(self.aggregate.evidence()['tasks_max'],32)

    def test_user_owned_policy_refuses_before_manager_start(self):
        directory=Path(self.temporary.name)
        path=directory/'unsafe.slice';path.write_bytes(aggregate_scope.UNIT_CONTENT)
        policy=_Policy(self.policy.unit,path,((path,path.read_bytes()),),tasks=32)
        with patch('aggregate_scope.control') as manager:
            with self.assertRaisesRegex(ScopeError,'intact OS file'):
                _prepare(policy)
        manager.assert_not_called()

    def test_symlink_policy_refuses_before_manager_start(self):
        link=Path(self.temporary.name)/'linked.slice'
        link.symlink_to(self.policy.fragment)
        try:
            policy=_Policy(self.policy.unit,self.policy.fragment,((link,self.policy.files[0][1]),),tasks=32)
            with patch('aggregate_scope.control') as manager:
                with self.assertRaises(ScopeError): _prepare(policy)
            manager.assert_not_called()
        finally:
            link.unlink()

    def test_user_shadow_fragment_is_refused_even_with_matching_limits(self):
        override=Path('/run/user')/str(os.getuid())/'systemd/user'/self.policy.unit
        override.parent.mkdir(parents=True,exist_ok=True)
        control(self.environment,'stop',self.policy.unit)
        override.write_bytes(self.policy.files[0][1])
        try:
            control(self.environment,'daemon-reload')
            with self.assertRaisesRegex(ScopeError,'origin'):
                _prepare(self.policy)
        finally:
            control(self.environment,'stop',self.policy.unit)
            override.unlink()
            control(self.environment,'daemon-reload')

    def test_actual_kernel_limit_change_is_detected(self):
        path=self.aggregate.group/'pids.max'
        original=path.read_text()
        try:
            path.write_text('64\n')
            with self.assertRaisesRegex(ScopeError,'pids.max'):
                self.aggregate.verify()
        finally:
            path.write_text(original)
        self.aggregate.verify()

    def test_percentage_policy_matches_the_actual_manager_and_kernel_limit(self):
        path=Path(self.record['files'][2][0])
        policy=_Policy(self.record['percentage_unit'],path,((path,aggregate_scope.UNIT_CONTENT),))
        actual=_prepare(policy)
        self.assertGreater(actual.memory_max,0)
        self.assertLessEqual(actual.memory_max,actual.physical_memory*60//100+4096)
        self.assertEqual(actual.evidence()['tasks_max'],256)
        actual.verify()

    def test_sibling_or_controller_group_is_not_an_aggregate_member(self):
        with self.assertRaisesRegex(ScopeError,'outside'):
            self.aggregate.verify_member(self.aggregate.group.parent)
        current=Path('/proc/self/cgroup').read_text().strip().partition('0::')[2]
        self.assertFalse(current.startswith(self.aggregate.relative+'/'))

    def test_misplaced_blocked_guard_is_refused_before_application_code(self):
        application='org.invariant.AggregateOther'+secrets.token_hex(6)
        dropin=Path('/run/user')/str(os.getuid())/'systemd/user'/('app-flatpak-'+application+'-.scope.d')
        dropin.mkdir(parents=True,exist_ok=False)
        (dropin/'50-test.conf').write_text('[Scope]\nOOMPolicy=kill\nTimeoutStopSec=2s\n')
        marker=Path(self.temporary.name)/'misplaced-code-started'
        try:
            control(self.environment,'daemon-reload')
            with self.assertRaisesRegex(ScopeError,'outside'):
                self.start('from pathlib import Path;Path('+repr(str(marker))+').write_text("wrong")',
                           application=application)
            self.assertFalse(marker.exists())
        finally:
            (dropin/'50-test.conf').unlink()
            dropin.rmdir()
            control(self.environment,'daemon-reload')

    def test_owned_io_worker_lease_uses_the_same_parent_budget(self):
        from scope_lease import ScopeLease
        with ScopeLease(['/usr/bin/python3','-I','-c','print("lease-ready",flush=True)'],
                (),ScopeBudget(memory=64*1024*1024,tasks=16,cpu_percent=100),
                aggregate=self.aggregate) as lease:
            self.aggregate.verify_member(lease.group)
            self.assertEqual(lease.group.parent,self.aggregate.group)
            lease.captured.pump(5)
        self.assertFalse(populated(lease.group))
        self.assertIn(b'lease-ready',lease.output[0])

    def test_changed_parent_before_io_start_leaves_no_pipe_or_process(self):
        from scope_lease import ScopeLease
        lease=ScopeLease(['/usr/bin/true'],(),ScopeBudget(),aggregate=self.aggregate)
        path=self.aggregate.group/'pids.max'
        original=path.read_text()
        before=len(os.listdir('/proc/self/fd'))
        try:
            path.write_text('64\n')
            with self.assertRaisesRegex(ScopeError,'pids.max'):
                lease.start()
            self.assertIsNone(lease.process)
            self.assertEqual(len(os.listdir('/proc/self/fd')),before)
        finally:
            path.write_text(original)
            lease.close()

    def test_combined_memory_pressure_kills_one_scope_and_preserves_sibling(self):
        code='''import os,signal
for _ in range(2):
    if os.fork()==0:
        data=bytearray(48*1024*1024)
        for offset in range(0,len(data),4096): data[offset]=1
        os.write(1,b"allocated\\n")
        signal.pause()
        os._exit(0)
signal.pause()
'''
        events=self.aggregate.group/'memory.events'
        before=int(dict(line.split() for line in events.read_text().splitlines())['oom_kill'])
        first,group1=self.start(code,approve=False)
        second,group2=self.start(code,approve=False)
        self.approve_pending()
        deadline=time.monotonic()+15
        while first.poll() is None and second.poll() is None and time.monotonic()<deadline:
            time.sleep(.02)
        after=int(dict(line.split() for line in events.read_text().splitlines())['oom_kill'])
        self.assertGreater(after,before)
        self.assertEqual(sum(p.poll() is None for p in (first,second)),1)
        dead,live=(group1,group2) if first.poll() is not None else (group2,group1)
        deadline=time.monotonic()+3
        while populated(dead.group) and time.monotonic()<deadline: time.sleep(.01)
        self.assertFalse(populated(dead.group))
        self.assertTrue(populated(live.group))
        self.aggregate.verify()

    def test_combined_tasks_hit_parent_limit_before_either_instance_limit(self):
        code='''import errno,os,signal
for _ in range(64):
    try: pid=os.fork()
    except OSError as error:
        if error.errno!=errno.EAGAIN: raise
        os.write(1,b"blocked\\n")
        break
    if pid==0:
        signal.pause()
        os._exit(0)
signal.pause()
'''
        first,_=self.start(code,approve=False)
        second,_=self.start(code,approve=False)
        self.approve_pending()
        for process in (first,second):
            self.assertTrue(select.select([process.stdout],[],[],8)[0])
            self.assertEqual(process.stdout.readline(),b'blocked\n')
            self.assertIsNone(process.poll())
        self.assertEqual(int((self.aggregate.group/'pids.current').read_text()),32)
        self.aggregate.verify()


if __name__=='__main__' and sys.argv[1:]==['--prepare-fixture']:
    print(prepare_fixture(),flush=True)
