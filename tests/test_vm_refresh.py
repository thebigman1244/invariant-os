"""VM refresh cancellation, including an actual session-escaping descendant."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import vm_refresh as refresh


class VMRefreshTests(unittest.TestCase):
    def simulated(self, *, returncode=0, populated=False, group='', timeout=False):
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.object(refresh,'test_vm_context',return_value={'provider':'qemu'}))
        unit = 'invariant-vm-refresh-'+32*'a'+'.service'
        stack.enter_context(patch.object(refresh.secrets,'token_hex',return_value=32*'a'))
        before = {'LoadState':'loaded','ActiveState':'failed' if returncode else 'inactive',
            'SubState':'failed' if returncode else 'dead','Result':'timeout' if returncode else 'success',
            'ControlGroup':''}
        after = dict(before,ControlGroup=group)
        snapshots = stack.enter_context(patch.object(refresh,'_snapshot',
            side_effect=[after] if timeout else [before,after]))
        stack.enter_context(patch.object(refresh,'_empty_cgroup',return_value=not populated))
        calls = []
        def run(arguments, **kwargs):
            calls.append((arguments,kwargs))
            if arguments[0] == '/usr/bin/systemd-run':
                if timeout:
                    raise subprocess.TimeoutExpired(arguments,refresh.DEADLINE+refresh.STOP_SECONDS+20,
                        output=b'partial build output',stderr=b'partial build diagnostic')
                return subprocess.CompletedProcess(arguments,returncode,'build output','build diagnostic')
            return subprocess.CompletedProcess(arguments,0,'','')
        stack.enter_context(patch.object(refresh,'_run',side_effect=run))
        return unit,calls,snapshots

    def test_guest_refusal_precedes_all_privileged_commands(self):
        with patch.object(refresh,'test_vm_context',side_effect=ValueError('not the fixture')), \
                patch.object(refresh,'_run',side_effect=AssertionError('privileged code ran')):
            with self.assertRaisesRegex(ValueError,'not the fixture'):
                refresh.refresh_runtime({'checks':{}})

    def test_fixed_refresh_service_keeps_deadline_and_kills_the_whole_group(self):
        args = refresh.service_arguments('fixture.service',['/usr/bin/invariant-runtime','refresh'])
        self.assertEqual(args[-3:],['--','/usr/bin/invariant-runtime','refresh'])
        for value in ('--wait','--pipe','--property=RuntimeMaxSec=1900s',
                '--property=TimeoutStopSec=20s','--property=KillMode=control-group',
                '--property=SendSIGKILL=yes','--property=Slice=system.slice',
                '--property=UMask=0022','--property=WorkingDirectory=/'):
            self.assertIn(value,args)
        self.assertNotIn('--collect',args)  # Retain failure state until inspected.

    def test_success_requires_verified_empty_cleanup(self):
        unit,calls,_ = self.simulated()
        report = {'checks':{}}
        result = refresh.refresh_runtime(report)
        self.assertEqual(result.returncode,0)
        self.assertTrue(report['checks']['managed_runtime_refresh_cleanup'])
        self.assertEqual(report['runtime_refresh_scope']['unit'],unit)
        self.assertEqual([c[0][:2] for c in calls[1:]],
            [['/usr/bin/systemctl','stop'],['/usr/bin/systemctl','reset-failed']])
        self.assertTrue(all(c[1]['root'] for c in calls))

    def test_runtime_timeout_preserves_output_and_cleanup_evidence(self):
        self.simulated(returncode=1)
        report = {'checks':{},'source_commit':'fixture-source'}
        result = refresh.refresh_runtime(report)
        self.assertEqual((result.returncode,result.stdout,result.stderr),(1,'build output','build diagnostic'))
        self.assertEqual(report['source_commit'],'fixture-source')
        self.assertEqual(report['runtime_refresh_scope']['service_after_wait']['Result'],'timeout')
        self.assertTrue(report['checks']['managed_runtime_refresh_cleanup'])

    def test_outer_client_timeout_still_stops_and_inspects_the_service(self):
        unit,calls,_ = self.simulated(timeout=True)
        report = {'checks':{}}
        result = refresh.refresh_runtime(report)
        self.assertEqual(result.returncode,124)
        self.assertEqual(result.stdout,'partial build output')
        self.assertIn('partial build diagnostic',result.stderr)
        self.assertIn('TimeoutExpired',report['runtime_refresh_scope']['runner_error'])
        self.assertTrue(report['checks']['managed_runtime_refresh_cleanup'])
        self.assertIn((['/usr/bin/systemctl','stop',unit],{'root':True,'timeout':45}),calls)

    def test_populated_or_wrong_group_cannot_turn_a_nominal_success_green(self):
        for populated,group in ((True,''),(False,'/system.slice/unrelated.service')):
            with self.subTest(populated=populated,group=group):
                self.simulated(populated=populated,group=group)
                report = {'checks':{}}
                result = refresh.refresh_runtime(report)
                self.assertEqual(result.returncode,1)
                self.assertFalse(report['checks']['managed_runtime_refresh_cleanup'])

    def test_cleanup_inspection_failure_is_an_explicit_failure(self):
        self.simulated()
        report = {'checks':{}}
        with patch.object(refresh,'_snapshot',side_effect=RuntimeError('cannot read service')):
            result = refresh.refresh_runtime(report)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(report['checks']['managed_runtime_refresh_cleanup'])
        self.assertIn('cannot read service',report['runtime_refresh_scope']['cleanup_error'])

    @unittest.skipUnless(sys.platform=='linux','Actual Linux cgroup cancellation')
    def test_actual_systemd_timeout_kills_a_descendant_that_started_a_new_session(self):
        runtime = Path('/run/user')/str(os.getuid())
        environment = dict(os.environ,XDG_RUNTIME_DIR=str(runtime),
            DBUS_SESSION_BUS_ADDRESS='unix:path='+str(runtime/'bus'))
        try:
            for program in ('/usr/bin/systemctl','/usr/bin/systemd-run'):
                if not Path(program).is_file():
                    raise FileNotFoundError('The systemd test tool is unavailable: '+program)
            probe = subprocess.run(['/usr/bin/systemctl','--user','show-environment'],
                env=environment,capture_output=True,timeout=5)
        except (OSError,subprocess.SubprocessError) as error:
            if os.environ.get('INVARIANT_REQUIRE_PREPARATION_TESTS') == '1':
                self.fail('The required local systemd user/cgroup fixture is unavailable: '+str(error))
            self.skipTest('A systemd user manager and cgroup v2 are required: '+str(error))
        if probe.returncode or not Path('/sys/fs/cgroup/cgroup.controllers').exists():
            if os.environ.get('INVARIANT_REQUIRE_PREPARATION_TESTS') == '1':
                self.fail('The required local systemd user/cgroup fixture is unavailable.')
            self.skipTest('A systemd user manager and cgroup v2 are required')
        unit = 'invariant-refresh-cancel-fixture-'+secrets.token_hex(16)+'.service'
        with tempfile.TemporaryDirectory(prefix='invariant-refresh-cancel-') as directory:
            root = Path(directory)
            child = ('import os,signal,sys,time; from pathlib import Path; '
                'signal.signal(signal.SIGTERM,signal.SIG_IGN); '
                'Path(sys.argv[1]).write_text(str(os.getsid(0))); time.sleep(90)')
            parent = ('import json,os,signal,subprocess,sys,time; from pathlib import Path; '
                'signal.signal(signal.SIGTERM,signal.SIG_IGN); '
                'p=subprocess.Popen([sys.executable,"-I","-c",sys.argv[2],sys.argv[1]+"/session"],start_new_session=True); '
                'Path(sys.argv[1]+"/processes").write_text(json.dumps({"parent":os.getpid(),"child":p.pid,'
                '"cgroup":Path("/proc/self/cgroup").read_text()})); time.sleep(90)')
            args = refresh.service_arguments(unit,[sys.executable,'-I','-c',parent,str(root),child],3,1)
            args.insert(1,'--user')
            args[args.index('--property=Slice=system.slice')] = '--property=Slice=app.slice'
            try:
                completed = subprocess.run(args,env=environment,capture_output=True,text=True,timeout=20)
                self.assertNotEqual(completed.returncode,0)
                record = json.loads((root/'processes').read_text())
                self.assertEqual(int((root/'session').read_text()),record['child'])
                path = record['cgroup'].strip().removeprefix('0::')
                self.assertTrue(path.endswith('/'+unit),path)
                self.assertTrue(refresh._empty_cgroup(Path('/sys/fs/cgroup'+path)))
                for pid in (record['parent'],record['child']):
                    status = Path('/proc',str(pid),'status')
                    if status.exists():
                        self.assertIn('State:\tZ',status.read_text())
            finally:
                for action in ('stop','reset-failed'):
                    subprocess.run(['/usr/bin/systemctl','--user',action,unit],env=environment,
                        capture_output=True,timeout=10)
