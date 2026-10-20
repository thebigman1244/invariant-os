"""Actual project special files, growth, directory swaps and retained-output attacks."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import ctypes
import io
import os
from pathlib import Path
import platform
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
import ivcompiler
import ivfiles
from ivproject import ProjectError, create_project, load_project


def windows_junction(path,target=None):
    """Controlled NTFS in-place retag; never applies outside the test fixture."""
    from ctypes import wintypes as w
    from ivwinfiles import api,close
    kernel=api().kernel
    kernel.DeviceIoControl.argtypes=[w.HANDLE,w.DWORD,ctypes.c_void_p,w.DWORD,ctypes.c_void_p,
        w.DWORD,ctypes.POINTER(w.DWORD),ctypes.c_void_p]
    kernel.DeviceIoControl.restype=w.BOOL
    handle=kernel.CreateFileW(str(path),0x100,7,None,3,0x02200000,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:
        if target is None:packet=struct.pack('<IHH',0xA0000003,0,0);operation=0x900AC
        else:
            substitute=('\\??\\'+str(target)).encode('utf-16-le');display=str(target).encode('utf-16-le')
            names=substitute+b'\0\0'+display+b'\0\0'
            packet=struct.pack('<IHHHHHH',0xA0000003,8+len(names),0,0,len(substitute),len(substitute)+2,len(display))+names
            operation=0x900A4
        buffer=ctypes.create_string_buffer(packet);returned=w.DWORD()
        if not kernel.DeviceIoControl(handle,operation,buffer,len(packet),None,0,ctypes.byref(returned),None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:close(handle)


class ProjectIOTests(unittest.TestCase):
    def invoke(self,args):
        with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()) as errors:
            status=ivcompiler.main(args)
        return status,errors.getvalue()

    @unittest.skipUnless(os.name=='posix','POSIX named pipe required')
    def test_manifest_and_source_fifo_are_refused_without_waiting_for_a_writer(self):
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'sample')
            for target in (project.root/'invariant.toml',project.source):
                original=target.read_bytes();target.unlink();os.mkfifo(target)
                result=subprocess.run([sys.executable,str(ROOT/'app/ivcompiler.py'),'check',str(project.root)],
                    stdin=subprocess.DEVNULL,capture_output=True,timeout=3)
                self.assertEqual(result.returncode,1,result.stderr)
                self.assertIn(b'regular file',result.stderr)
                self.assertNotIn(b'Traceback',result.stderr)
                target.unlink();target.write_bytes(original)

    def test_actual_reads_stay_bounded_if_manifest_or_source_grows_after_its_size_check(self):
        for selected_name,maximum,limit in (('invariant.toml',16384,'16 KiB'),('main.iv',1024*1024,'1 MiB')):
            with tempfile.TemporaryDirectory() as temporary:
                project=create_project(Path(temporary)/'sample')
                target=project.root/selected_name
                operation=(lambda:load_project(project.root)) if selected_name=='invariant.toml' else project.read_source
                selected=ivfiles.identity(target.stat())
                original_fstat,original_read=os.fstat,os.read
                seen=0;bytes_read=0
                def changed(descriptor):
                    nonlocal seen
                    info=original_fstat(descriptor)
                    if stat.S_ISREG(info.st_mode) and ivfiles.identity(info)==selected:
                        seen+=1
                        if seen==2:
                            with target.open('ab') as writer:writer.write(b'\n#'+b'x'*(maximum+100))
                    return info
                def measured(descriptor,count):
                    nonlocal bytes_read
                    data=original_read(descriptor,count)
                    if ivfiles.identity(original_fstat(descriptor))==selected:bytes_read+=len(data)
                    return data
                with patch('ivfiles.os.fstat',changed),patch('ivfiles.os.read',measured):
                    with self.assertRaisesRegex(ProjectError,limit):
                        operation()
                self.assertEqual(bytes_read,maximum+1)
                self.assertGreater(target.stat().st_size,maximum)

    def test_invalid_utf8_manifest_is_a_normal_project_diagnostic(self):
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'sample')
            (project.root/'invariant.toml').write_bytes(b'format=1\n\xff')
            status,error=self.invoke(['check',str(project.root)])
            self.assertEqual(status,1)
            self.assertIn('manifest must use UTF-8',error)
            self.assertNotIn('Traceback',error)
            self.assertFalse((project.root/'build').exists())

    def test_unicode_project_and_entry_paths_keep_the_normal_build_workflow(self):
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'café 🌍',name='hello')
            destination=project.root/'source 🌍.iv';project.source.rename(destination)
            manifest=project.root/'invariant.toml'
            manifest.write_text(manifest.read_text(encoding='utf-8').replace('"main.iv"','"source 🌍.iv"'),encoding='utf-8')
            project=load_project(project.root)
            self.assertEqual(project.source,destination)
            self.assertEqual(self.invoke(['build',str(project.root)])[0],0)
            self.assertTrue(project.output_path().read_bytes().startswith(b'\x7fELF'))

    def test_replaced_project_root_is_refused_before_read_or_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary);project=create_project(base/'sample')
            project.root.rename(base/'original')
            replacement=create_project(project.root)
            replacement.source.write_text('print(999);')
            with self.assertRaisesRegex(ProjectError,'root was replaced'):project.read_source()
            with self.assertRaisesRegex(ProjectError,'root was replaced'):project.publish(b'new binary')
            self.assertFalse((replacement.root/'build').exists())

    def test_swapped_build_directory_never_overwrites_an_outside_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary);project=create_project(base/'sample')
            build=project.root/'build';build.mkdir()
            outside=base/'outside';outside.mkdir();victim=outside/project.name;victim.write_bytes(b'keep outside')
            replacement=ivcompiler.compile_source('print(42);')
            original_replace=os.replace;attempted=False;windows_refused=False
            def redirect(source,destination,**options):
                nonlocal attempted,windows_refused
                if not attempted:
                    attempted=True
                    try:build.rename(project.root/'original-build')
                    except PermissionError:
                        if os.name!='nt':raise
                        windows_refused=True
                    else:
                        if os.name=='nt':self.fail('The pinned Windows build directory was allowed to move.')
                        build.symlink_to(outside,target_is_directory=True)
                        (outside/Path(source).name).write_bytes(b'attacker-selected replacement')
                return original_replace(source,destination,**options)
            if os.name=='nt':
                import ivwinfiles
                original_rename=ivwinfiles.rename
                def locked(handle,parent,name):
                    nonlocal attempted,windows_refused
                    attempted=True
                    try:build.rename(project.root/'original-build')
                    except PermissionError:windows_refused=True
                    else:self.fail('The pinned Windows build directory was allowed to move.')
                    original_rename(handle,parent,name)
                with patch('ivwinfiles.rename',locked):project.publish(replacement)
            else:
                with patch('ivfiles.os.replace',redirect):
                    with self.assertRaisesRegex(ProjectError,'directory changed'):project.publish(replacement)
            self.assertTrue(attempted)
            self.assertEqual(victim.read_bytes(),b'keep outside')
            if os.name=='nt':
                self.assertTrue(windows_refused)
                self.assertEqual((build/project.name).read_bytes(),replacement)
                attacked=False;stash=project.root/'saved-build-files';stash.mkdir()
                def retagged(handle,parent,name):
                    nonlocal attacked
                    for selected in list(build.iterdir()):selected.rename(stash/selected.name)
                    windows_junction(build,outside);attacked=True
                    original_rename(handle,parent,name)
                try:
                    with patch('ivwinfiles.rename',retagged),self.assertRaises((ProjectError,OSError)):
                        project.publish(replacement)
                finally:
                    if attacked:windows_junction(build)
                self.assertTrue(attacked)
                self.assertEqual(victim.read_bytes(),b'keep outside')
                self.assertEqual((stash/project.name).read_bytes(),replacement)
                self.assertFalse(any(path.name.startswith('.ivc-') for path in stash.iterdir()))
            else:self.assertEqual((project.root/'original-build'/project.name).read_bytes(),replacement)

    def test_source_parent_swap_does_not_read_the_replacement_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary);project=create_project(base/'sample')
            source_dir=project.root/'src';source_dir.mkdir();project.source.rename(source_dir/'main.iv')
            manifest=project.root/'invariant.toml'
            manifest.write_text(manifest.read_text().replace('"main.iv"','"src/main.iv"'))
            project=load_project(project.root)
            outside=base/'outside';outside.mkdir();(outside/'main.iv').write_text('outside secret source')
            original_file=ivfiles.Directory.file;attempted=False
            @contextmanager
            def redirect(directory,name):
                nonlocal attempted
                if name=='main.iv' and not attempted:
                    attempted=True
                    try:source_dir.rename(project.root/'original-src')
                    except PermissionError:
                        if os.name!='nt':raise
                    else:
                        if os.name=='nt':self.fail('The pinned Windows source directory was allowed to move.')
                        source_dir.symlink_to(outside,target_is_directory=True)
                with original_file(directory,name) as descriptor:yield descriptor
            with patch.object(ivfiles.Directory,'file',redirect):
                text=project.read_source()
            self.assertTrue(attempted)
            self.assertIn('Hello from Invariant',text)
            self.assertNotIn('outside secret',text)
            self.assertEqual((outside/'main.iv').read_text(),'outside secret source')
            if os.name=='nt':
                import ivwinfiles
                real_child=ivwinfiles.child;attacked=False
                def retagged(parent,name,**options):
                    nonlocal attacked
                    if name=='main.iv' and not attacked:
                        (source_dir/'main.iv').rename(project.root/'saved-source.iv')
                        windows_junction(source_dir,outside);attacked=True
                    return real_child(parent,name,**options)
                try:
                    with patch('ivwinfiles.child',retagged),self.assertRaises((ProjectError,OSError)):
                        project.read_source()
                finally:
                    if attacked:windows_junction(source_dir)
                self.assertTrue(attacked)
                self.assertEqual((outside/'main.iv').read_text(),'outside secret source')

    @unittest.skipUnless(os.name=='posix','POSIX symlink required')
    def test_internal_source_and_manifest_links_remain_supported(self):
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'sample')
            (project.root/'invariant.toml').rename(project.root/'manifest-data.toml')
            (project.root/'invariant.toml').symlink_to('manifest-data.toml')
            project.source.rename(project.root/'actual.iv');project.source.symlink_to('actual.iv')
            reloaded=load_project(project.root)
            self.assertEqual(reloaded.source,project.root/'actual.iv')
            self.assertIn('Hello from Invariant',reloaded.read_source())
            self.assertEqual(self.invoke(['build',str(project.root)])[0],0)
            manifest=reloaded.manifest;before=manifest.read_bytes()
            self.assertEqual(self.invoke(['build',str(project.root),'-o',str(manifest)])[0],1)
            self.assertEqual(manifest.read_bytes(),before)
            reloaded.source.unlink();reloaded.source.symlink_to(reloaded.source.name)
            status,error=self.invoke(['check',str(project.root)])
            self.assertEqual(status,1)
            self.assertRegex(error,'link loop|symbolic links')
            self.assertNotIn('Traceback',error)

    @unittest.skipUnless(platform.system()=='Linux','native Linux execution required')
    def test_run_executes_its_private_build_after_retained_output_is_replaced(self):
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'sample');project.source.write_text('return 7;')
            original_write=ivcompiler.write_executable
            def poisoned(destination,binary):
                original_write(destination,binary)
                retained=project.output_path();retained.write_text('#!/bin/sh\nexit 93\n');retained.chmod(0o755)
            with patch('ivcompiler.write_executable',poisoned):status,error=self.invoke(['run',str(project.root)])
            self.assertEqual(status,7,error)
            self.assertEqual(subprocess.run([str(project.output_path())],timeout=3).returncode,93)

    def test_failed_input_reads_release_their_kernel_file_handles(self):
        def count():
            if os.name=='nt':
                from ctypes import wintypes as w
                api=ctypes.WinDLL('kernel32',use_last_error=True)
                api.GetCurrentProcess.restype=w.HANDLE
                api.GetProcessHandleCount.argtypes=[w.HANDLE,ctypes.POINTER(w.DWORD)]
                result=w.DWORD()
                if not api.GetProcessHandleCount(api.GetCurrentProcess(),ctypes.byref(result)):raise ctypes.WinError()
                return result.value
            return len(list(Path('/proc/self/fd').iterdir()))
        with tempfile.TemporaryDirectory() as temporary:
            project=create_project(Path(temporary)/'sample')
            (project.root/'invariant.toml').write_bytes(b'\xff')
            with self.assertRaises(ProjectError):load_project(project.root)
            before=count()
            for _ in range(64):
                with self.assertRaises(ProjectError):load_project(project.root)
            self.assertLessEqual(count(),before+2)
            build=project.root/'build';build.mkdir()
            collision=build/('.ivc-'+'a'*32);collision.write_bytes(b'pre-existing file')
            with patch('ivfiles.secrets.token_hex',return_value='a'*32),self.assertRaises(FileExistsError):
                project.publish(b'new build')
            self.assertEqual(collision.read_bytes(),b'pre-existing file')
            self.assertLessEqual(count(),before+2)
