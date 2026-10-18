import importlib.util
import math
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
benchmark=None
if sys.platform=='linux':
    spec=importlib.util.spec_from_file_location('programming_benchmark',ROOT/'scripts/programming_benchmark.py')
    benchmark=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)


@unittest.skipUnless(sys.platform=='linux','Linux VM resource collection')
class ProgrammingMeasurementsTests(unittest.TestCase):
    @staticmethod
    def row(mode,value=10,identity='fresh'):
        result={'mode':mode,'passed':True,'wall_ms':value,'controller_and_child_cpu_ms':4,
            'reported_controller_max_rss_kib':100,'reported_child_max_rss_kib':200,
            'application_resources':{'format':1,'self_cpu_ms':2,'waited_child_cpu_ms':3,
                'self_max_rss_kib':120,'waited_child_max_rss_kib':200}}
        if mode=='managed':
            result.update(instance_id=identity,generation='fixed-generation',scope_empty_after_exit=True,private_state=True)
            parent='/user.slice/user-1000.slice/user@1000.service/app.slice/app-invariant.slice'
            result.update(aggregate={'verified':True,'group':parent},preparation_scope_empty_after_exit=True,
                preparation_resources={'verified':True,'scope':parent+'/invariant-app-'+identity+'.scope',
                    'aggregate_group':parent,'memory_max':512*1024*1024,'memory_swap_max':0,
                    'tasks_max':32,'cpu_percent':100,'memory_oom_group':1})
        return result

    def test_missing_changed_or_unclean_preparation_proof_is_refused(self):
        for field,value in (('verified',False),('memory_max',1024*1024*1024),('tasks_max',64),
                            ('scope','/outside/app.scope'),('aggregate_group','/outside')):
            with self.subTest(field=field):
                row=self.row('managed')
                row['preparation_resources'][field]=value
                with self.assertRaisesRegex(ValueError,'preparation'):
                    benchmark.validate_row(row,'managed')
        for field,value in (('preparation_resources',None),('preparation_scope_empty_after_exit',False)):
            row=self.row('managed')
            row[field]=value
            with self.assertRaisesRegex(ValueError,'preparation'):
                benchmark.validate_row(row,'managed')

    def test_representative_samples_exclude_first_observations_and_preserve_order(self):
        calls=[]
        def sample(mode):
            calls.append(mode)
            # First observations are deliberately slow and must not affect warm statistics.
            value=1000 if len(calls)<=2 else (10 if mode=='native' else 20)
            return self.row(mode,value,str(len(calls)))
        report=benchmark.run_batch(sample,samples=5)
        self.assertEqual(calls,['native','managed','native','managed','managed','native',
            'native','managed','managed','native','native','managed'])
        self.assertEqual([row['wall_ms'] for row in report['warmups']],[1000,1000])
        self.assertEqual(len(report['samples']),10)
        self.assertEqual(report['summary']['native']['median_wall_ms'],10)
        self.assertEqual(report['summary']['managed']['p95_wall_ms'],20)
        self.assertEqual(report['managed_to_native_median_wall_ratio'],2)
        self.assertIn('complete_programming_workflow',report['kind'])

    def test_invalid_or_partial_measurements_cannot_be_reported_as_complete(self):
        original=self.row('native')
        for field,value in (('passed',False),('mode','managed'),('wall_ms',0),('wall_ms',True),
                            ('wall_ms',math.nan),('controller_and_child_cpu_ms',-1),
                            ('reported_child_max_rss_kib',None)):
            with self.assertRaises(ValueError):
                benchmark.validate_row(original|{field:value},'native')
        for field,value in (('instance_id',''),('generation',''),('scope_empty_after_exit',False),('private_state',False)):
            with self.assertRaises(ValueError):
                benchmark.validate_row(self.row('managed')|{field:value},'managed')
        with self.assertRaisesRegex(ValueError,'identity was reused'):
            benchmark.run_batch(lambda mode:self.row(mode),samples=5)
        serial=iter(range(20))
        def changed_runtime(mode):
            index=next(serial)
            return self.row(mode,identity=str(index))|({'generation':str(index)} if mode=='managed' else {})
        with self.assertRaisesRegex(ValueError,'generation changed'):
            benchmark.run_batch(changed_runtime,samples=5)
        for count in (True,0,4,26,5.5):
            with self.assertRaises(ValueError):
                benchmark.run_batch(lambda mode:self.row(mode),samples=count)

    def test_a_failed_workflow_stops_collection_without_complete_statistics(self):
        calls=[]
        def sample(mode):
            calls.append(mode)
            if len(calls)==4:
                raise RuntimeError('actual worker failed')
            return self.row(mode,identity=str(len(calls)))
        with self.assertRaisesRegex(RuntimeError,'actual worker failed'):
            benchmark.run_batch(sample,samples=5)
        self.assertEqual(len(calls),4)

    def test_application_report_is_required_and_never_substituted_with_wrapper_usage(self):
        import json
        original=self.row('native')['application_resources']
        line=b'INVARIANT_TERMINAL_RESOURCES '+json.dumps(original).encode()
        self.assertEqual(benchmark.application_resources(line),original)
        for invalid in (b'',line+b'\n'+line,b'noise '+line,
                b'INVARIANT_TERMINAL_RESOURCES '+json.dumps(original|{'self_cpu_ms':True}).encode(),
                b'INVARIANT_TERMINAL_RESOURCES '+json.dumps(original|{'waited_child_cpu_ms':-1}).encode()):
            with self.assertRaises(ValueError):
                benchmark.application_resources(invalid)
        row=self.row('native')
        row.pop('application_resources')
        with self.assertRaises(ValueError):
            benchmark.validate_row(row,'native')

    def test_package_metadata_must_cover_installed_tools_without_duplicates(self):
        lines=[name+'\t1.0\tinstalled' for name in benchmark.NATIVE_PACKAGES]
        data='\n'.join(lines)+'\n'
        self.assertEqual(set(benchmark.package_versions(data)),set(benchmark.NATIVE_PACKAGES))
        for invalid in ('\n'.join(lines[1:]),data+lines[0]+'\n',data.replace('installed','unpacked'),
                        data+'unknown\t1.0\tinstalled\n',data.replace('1.0','')):
            with self.assertRaises(ValueError):
                benchmark.package_versions(invalid)

    def test_changed_tool_metadata_or_generation_refuses_otherwise_successful_measurements(self):
        before={'managed_generation':'fixed-generation','native_tool_packages':{'gcc':{'version':'1'}}}
        report={'passed':True,'generation':'fixed-generation','samples':[]}
        with patch.object(benchmark,'require_test_vm'),patch.object(benchmark,'run_batch',return_value=report):
            with patch.object(benchmark,'environment_snapshot',side_effect=[before,before]):
                self.assertEqual(benchmark.collect('wayland-0',samples=5)['environment'],before)
            for after in (dict(before,native_tool_packages={'gcc':{'version':'2'}}),
                          dict(before,managed_generation='another-generation')):
                with patch.object(benchmark,'environment_snapshot',side_effect=[before,after]):
                    with self.assertRaisesRegex(ValueError,'environment or tools changed'):
                        benchmark.collect('wayland-0',samples=5)
            with patch.object(benchmark,'environment_snapshot',return_value=before):
                report['generation']='different-actual-runtime'
                with self.assertRaisesRegex(ValueError,'environment or tools changed'):
                    benchmark.collect('wayland-0',samples=5)

    def test_real_entry_refuses_the_local_machine_before_launching_a_workflow(self):
        import os,pwd
        if os.getuid()!=0 and pwd.getpwuid(os.getuid()).pw_name=='invariant':
            self.skipTest('reserved disposable VM account')
        for isolation in ([],['-I']):
            with self.subTest(isolated=bool(isolation)):
                result=subprocess.run([sys.executable,*isolation,str(ROOT/'scripts/programming_benchmark.py'),
                    '--worker','native'],capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,1)
                self.assertIn('ordinary disposable VM account',result.stdout)
                self.assertNotIn('ModuleNotFoundError',result.stderr)
        self.assertNotIn('Qt/PTY smoke test passed',result.stdout)
