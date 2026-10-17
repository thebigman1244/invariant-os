import importlib.util
import math
from pathlib import Path
import subprocess
import sys
import unittest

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
            'reported_controller_max_rss_kib':100,'reported_child_max_rss_kib':200}
        if mode=='managed':
            result.update(instance_id=identity,generation='fixed-generation',scope_empty_after_exit=True,private_state=True)
        return result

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

    def test_real_entry_refuses_the_local_machine_before_launching_a_workflow(self):
        import os,pwd
        if os.getuid()!=0 and pwd.getpwuid(os.getuid()).pw_name=='invariant':
            self.skipTest('reserved disposable VM account')
        result=subprocess.run([sys.executable,str(ROOT/'scripts/programming_benchmark.py'),
            '--worker','native'],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,1)
        self.assertIn('ordinary disposable VM account',result.stdout)
        self.assertNotIn('Qt/PTY smoke test passed',result.stdout)
