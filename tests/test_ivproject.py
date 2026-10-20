"""Real project creation, discovery, native compilation and failure preservation."""
import contextlib
import io
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from ivcompiler import compile_source, main
from ivproject import MANIFEST, ProjectError, create_project, find_project, load_project

NATIVE = platform.system() == 'Linux' and platform.machine().lower() in ('x86_64', 'amd64')


@contextlib.contextmanager
def working_directory(path):
    previous = Path.cwd()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(previous)


class InvariantProjectTests(unittest.TestCase):
    def invoke(self, arguments):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            result = main(arguments)
        return result, output.getvalue(), error.getvalue()

    def test_both_scaffolds_compile_and_have_build_instructions(self):
        with tempfile.TemporaryDirectory() as temporary:
            for language in ('high', 'low'):
                project = create_project(Path(temporary) / f'{language} hello', language)
                self.assertEqual(project.name, language + '-hello')
                self.assertEqual(load_project(project.root), project)
                self.assertTrue(compile_source(project.source.read_text(), language).startswith(b'\x7fELF'))
                self.assertIn('ivc run', (project.root / 'README.md').read_text())
                self.assertFalse((project.root / 'build').exists())

    def test_existing_folders_and_invalid_names_are_not_changed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / 'keep.iv'
            marker.write_text('unchanged')
            with self.assertRaises(FileExistsError):
                create_project(root)
            self.assertEqual(list(root.iterdir()), [marker])
            self.assertEqual(marker.read_text(), 'unchanged')
            for name in ('../escape', '123name', '', 'a' * 65):
                destination = root / 'new'
                with self.assertRaises(ProjectError):
                    create_project(destination, name=name)
                self.assertFalse(destination.exists())

    def test_cli_new_and_parent_discovery_from_subfolder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'project with spaces'
            self.assertEqual(self.invoke(['new', str(root), '--name', 'hello'])[0], 0)
            sub = root / 'src' / 'nested'
            sub.mkdir(parents=True)
            self.assertEqual(find_project(sub).root, root)
            with working_directory(sub):
                self.assertEqual(self.invoke(['check'])[0], 0)
                self.assertEqual(self.invoke(['build'])[0], 0)
            self.assertTrue((root / 'build' / 'hello').read_bytes().startswith(b'\x7fELF'))
            self.assertFalse((sub / 'build').exists())

    def test_explicit_directory_build_never_treats_paths_as_shell_commands(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'hello ; touch injected $HOME'
            project = create_project(root, name='hello')
            self.assertEqual(self.invoke(['build', str(root)])[0], 0)
            self.assertTrue(project.output_path().is_file())
            self.assertFalse((Path(temporary) / 'injected').exists())

    def test_invalid_nearest_manifest_is_not_skipped(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = create_project(Path(temporary) / 'parent')
            child = parent.root / 'child'
            child.mkdir()
            (child / MANIFEST).write_text('format = true\n[project]\nname = "child"\n')
            with self.assertRaisesRegex(ProjectError, 'format = 1'):
                find_project(child)
            with working_directory(child):
                self.assertEqual(self.invoke(['build'])[0], 1)
            self.assertFalse((parent.root / 'build').exists())

    def test_manifest_typos_hooks_and_invalid_types_are_rejected(self):
        changes = ('format = true\n[project]\nname="a"\nlanguage="high"\nentry="main.iv"\n',
                   'format = 2\n[project]\nname="a"\nlanguage="high"\nentry="main.iv"\n',
                   'format=1\n[project]\nname="a"\nlanguage="high"\nentry="main.iv"\n[hooks]\nbuild="touch injected"\n',
                   'format=1\n[project]\nname="a"\nlanguage="high"\nentry="main.iv"\noutput="other"\n',
                   'format=1\n[project]\nname=true\nlanguage="high"\nentry="main.iv"\n',
                   'format=1\n[project]\nname="a"\nlanguage=["high"]\nentry="main.iv"\n',
                   'not valid toml', 'x' * 16385)
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            for content in changes:
                with self.subTest(content=content[:80]):
                    (project.root / MANIFEST).write_text(content)
                    self.assertEqual(self.invoke(['build', str(project.root)])[0], 1)
                    self.assertFalse((project.root / 'build').exists())
                    self.assertFalse((project.root / 'injected').exists())

    def test_entry_paths_cannot_escape_and_extension_matches_language(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            manifest = project.root / MANIFEST
            original = manifest.read_text()
            for entry in ('../outside.iv', '/tmp/outside.iv', 'C:/outside.iv', 'src\\main.iv', 'main.ivl'):
                import json
                manifest.write_text(original.replace('"main.iv"', json.dumps(entry)))
                with self.subTest(entry=entry), self.assertRaises(ProjectError):
                    load_project(project.root)
            manifest.write_text(original.replace('"main.iv"', '"src/main.iv"'))
            (project.root / 'src').mkdir()
            project.source.rename(project.root / 'src' / 'main.iv')
            self.assertEqual(load_project(project.root).source, project.root / 'src' / 'main.iv')

    @unittest.skipUnless(platform.system() == 'Linux', 'POSIX symlinks required')
    def test_source_and_output_symlinks_cannot_escape_or_overwrite_project_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            outside = Path(temporary) / 'outside.iv'
            outside.write_text('print(7);')
            project.source.unlink()
            project.source.symlink_to(outside)
            self.assertEqual(self.invoke(['build', str(project.root)])[0], 1)
            project.source.unlink()
            project.source.write_text('print(42);')
            for destination in (Path(temporary), project.root):
                build = project.root / 'build'
                build.symlink_to(destination, target_is_directory=True)
                self.assertEqual(self.invoke(['build', str(project.root)])[0], 1)
                self.assertEqual(outside.read_text(), 'print(7);')
                self.assertFalse((destination / 'hello').is_file())
                build.unlink()

    def test_manifest_and_entry_cannot_be_overwritten_by_explicit_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            for output in (project.source, project.root / MANIFEST):
                before = output.read_bytes()
                self.assertEqual(self.invoke(['build', str(project.root), '-o', str(output)])[0], 1)
                self.assertEqual(output.read_bytes(), before)

    def test_conflicting_language_and_failed_build_preserve_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            self.assertEqual(self.invoke(['build', str(project.root)])[0], 0)
            previous = project.output_path().read_bytes()
            self.assertEqual(self.invoke(['check', str(project.root), '--language', 'low'])[0], 1)
            project.source.write_text('print(missing);')
            result, _, error = self.invoke(['build', str(project.root)])
            self.assertEqual(result, 1)
            self.assertIn('unknown variable', error)
            self.assertEqual(project.output_path().read_bytes(), previous)

    def test_file_build_still_requires_an_explicit_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / 'main.iv'
            source.write_text('print(42);')
            result, _, error = self.invoke(['build', str(source)])
            self.assertEqual(result, 1)
            self.assertIn('-o OUTPUT', error)
            self.assertEqual(self.invoke(['check', str(source)])[0], 0)
            self.assertEqual(list(Path(temporary).iterdir()), [source])

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 required')
    def test_both_projects_build_and_run_as_real_native_executables(self):
        with tempfile.TemporaryDirectory() as temporary:
            for language in ('high', 'low'):
                project = create_project(Path(temporary) / language, language)
                with working_directory(project.root):
                    run = subprocess.run([sys.executable, str(ROOT / 'app/ivcompiler.py'), 'run'], capture_output=True, timeout=5)
                greeting = b'Hello from Invariant Low\n42\n' if language == 'low' else b'Hello from Invariant\n42\n'
                self.assertEqual((run.returncode, run.stdout), (0, greeting), run.stderr)
                binary = subprocess.run([str(project.output_path())], capture_output=True, timeout=3)
                self.assertEqual((binary.returncode, binary.stdout), (0, greeting))

    @unittest.skipUnless(NATIVE, 'native Linux x86-64 required')
    def test_project_exit_status_and_execution_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = create_project(Path(temporary) / 'hello')
            project.source.write_text('return 7;')
            self.assertEqual(self.invoke(['run', str(project.root)])[0], 7)
            project.source.write_text('while 1 {}')
            self.assertEqual(self.invoke(['run', str(project.root), '--timeout', '0.05'])[0], 124)
