"""Execute imports after immutable-export timestamp normalization."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import py_compile
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from managed_runtime import RUNTIME_BYTECODE_SCRIPT, open_registered_runtime


@unittest.skipUnless(platform.system()=='Linux','native Linux Python libraries required')
class RuntimeBytecodeTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.root=Path(temporary.name)
        def cleanup():
            for path in self.root.rglob('*'):
                path.chmod(0o700 if path.is_dir() else 0o600)
            temporary.cleanup()
        self.addCleanup(cleanup)
        self.standard,self.packages=self.root/'standard',self.root/'packages'
        self.standard.mkdir();self.packages.mkdir()
        self.source=self.standard/'cacheprobe.py'
        self.source.write_text('VALUE=41\n')
        (self.packages/'widgetprobe.py').write_text('VALUE=42\n')

    def prepare(self):
        return subprocess.run([sys.executable,'-I','-c',RUNTIME_BYTECODE_SCRIPT,
            str(self.standard),str(self.packages)],capture_output=True,text=True,timeout=15)

    def imports_without_compilation(self):
        code=('import builtins,sys\n'
            'sys.path[:0]=sys.argv[1:]\n'
            'def refuse(*args,**kwargs): raise RuntimeError("source recompilation required")\n'
            'builtins.compile=refuse\n'
            'import cacheprobe,widgetprobe\n'
            'print(cacheprobe.VALUE,widgetprobe.VALUE)\n')
        return subprocess.run([sys.executable,'-I','-B','-c',code,str(self.standard),str(self.packages)],
            capture_output=True,text=True,timeout=5)

    def test_checked_caches_load_from_readonly_sources_after_epoch_mtimes(self):
        for source in (self.source,self.packages/'widgetprobe.py'):
            py_compile.compile(str(source),doraise=True,
                invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            os.utime(source,(0,0))
        old=self.imports_without_compilation()
        self.assertNotEqual(old.returncode,0)
        self.assertIn('source recompilation required',old.stderr)
        prepared=self.prepare()
        self.assertEqual(prepared.returncode,0,prepared.stdout+prepared.stderr)
        self.assertEqual(json.loads(prepared.stdout)['source_files'],2)
        for source in (self.source,self.packages/'widgetprobe.py'):
            os.utime(source,(0,0))
            cache=Path(importlib.util.cache_from_source(str(source)))
            header=cache.read_bytes()[:16]
            self.assertEqual(struct.unpack_from('<I',header,4)[0],3)
            self.assertEqual(header[8:16],importlib.util.source_hash(source.read_bytes()))
        for path in self.root.rglob('*'):
            path.chmod(0o555 if path.is_dir() else 0o444)
        result=self.imports_without_compilation()
        self.assertEqual((result.returncode,result.stdout),(0,'41 42\n'),result.stderr)

    def test_same_size_same_mtime_source_change_still_invalidates_cache(self):
        self.assertEqual(self.prepare().returncode,0)
        os.utime(self.source,(0,0))
        before=self.source.stat()
        self.source.write_text('VALUE=99\n')
        os.utime(self.source,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertEqual(self.source.stat().st_size,before.st_size)
        result=self.imports_without_compilation()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('source recompilation required',result.stderr)
        self.assertNotIn('41 42',result.stdout)

    def test_compilation_never_executes_sources_and_syntax_failure_has_no_report(self):
        marker=self.root/'must-not-exist'
        self.source.write_text('from pathlib import Path\nPath('+repr(str(marker))+').touch()\n')
        self.assertEqual(self.prepare().returncode,0)
        self.assertFalse(marker.exists())
        self.source.write_text('def broken(:\n')
        result=self.prepare()
        self.assertNotEqual(result.returncode,0)
        with self.assertRaises(ValueError):
            json.loads(result.stdout)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS')=='1',
                         'actual installed managed runtime required')
    def test_installed_export_keeps_source_checked_caches_at_epoch_mtimes(self):
        runtime=open_registered_runtime()
        files=runtime.expected.runtime_files
        provenance=json.loads((files/'share/invariant/runtime-provenance.json').read_text())
        info=provenance['python_bytecode']
        self.assertEqual(info['invalidation_mode'],'checked-hash')
        self.assertEqual(info['magic'],importlib.util.MAGIC_NUMBER.hex())
        self.assertGreater(info['source_files'],0)
        standard=files/('lib/python'+'.'.join(info['python_version'].split('.')[:2]))
        for name in ('argparse.py','json/__init__.py','re/__init__.py'):
            source=standard/name
            self.assertEqual(source.stat().st_mtime_ns,0)
            cache=Path(importlib.util.cache_from_source(str(source)))
            header=cache.read_bytes()[:16]
            self.assertEqual(header[:4],importlib.util.MAGIC_NUMBER)
            self.assertEqual(struct.unpack_from('<I',header,4)[0],3)
            self.assertEqual(header[8:16],importlib.util.source_hash(source.read_bytes()))
