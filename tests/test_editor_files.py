"""Real file operations: avoid lost updates, partial files and IPC/symlinks."""
import os
from pathlib import Path
import platform
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
from editor_files import DocumentError, MAX_BYTES, read_document, save_document


@unittest.skipUnless(platform.system() == 'Linux', 'Linux file descriptors required')
class EditorFilesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root/'hello $ example.iv'
        self.path.write_text('print("café");\n', encoding='utf-8')
        self.path.chmod(0o640)

    def test_atomic_utf8_save_preserves_access_and_an_unrelated_hardlink(self):
        alias = self.root/'old-version'
        os.link(self.path, alias)
        path, text, snapshot = read_document(self.path)
        self.assertEqual(text, 'print("café");\n')
        updated = save_document(path, 'print("edited café");\n', snapshot)
        self.assertEqual(read_document(path)[1:], ('print("edited café");\n', updated))
        self.assertEqual(alias.read_text(), text)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.assertEqual(list(self.root.glob('.invariant-save-*')), [])

    def test_external_edits_replacement_and_deletion_are_never_silently_overwritten(self):
        for action in ('edit', 'replace', 'delete'):
            with self.subTest(action=action):
                self.path.write_text('original')
                snapshot = read_document(self.path)[2]
                if action in ('replace', 'delete'):
                    self.path.unlink()
                if action != 'delete':
                    self.path.write_text('outside change')
                with self.assertRaises(DocumentError):
                    save_document(self.path, 'editor change', snapshot)
                if action != 'delete':
                    self.assertEqual(self.path.read_text(), 'outside change')
                self.assertEqual(list(self.root.glob('.invariant-save-*')), [])

    def test_save_as_is_private_and_refuses_an_existing_name(self):
        target = self.root/'new.iv'
        snapshot = save_document(target, 'print(42);\n', None)
        self.assertEqual(snapshot, read_document(target)[2])
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        with self.assertRaises(DocumentError):
            save_document(target, 'replacement', None)
        self.assertEqual(target.read_text(), 'print(42);\n')

    def test_failed_publication_leaves_original_and_removes_temporary_data(self):
        snapshot = read_document(self.path)[2]
        with patch('editor_files.os.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                save_document(self.path, 'new content', snapshot)
        self.assertEqual(self.path.read_text(), 'print("café");\n')
        self.assertEqual(list(self.root.glob('.invariant-save-*')), [])

    def test_fifo_symlink_directory_binary_and_oversize_are_refused(self):
        fifo, link = self.root/'fifo', self.root/'link'
        os.mkfifo(fifo)
        link.symlink_to(self.path)
        for path in (fifo, link, self.root):
            with self.subTest(path=path), self.assertRaises((OSError, DocumentError)):
                read_document(path)
        for data in (b'\xff\xfe', b'a\x00b', b'x'*(MAX_BYTES+1)):
            self.path.write_bytes(data)
            with self.subTest(data_size=len(data)), self.assertRaises(DocumentError):
                read_document(self.path)

    def test_changed_symlink_is_refused_and_target_is_preserved(self):
        snapshot = read_document(self.path)[2]
        target = self.root/'other'
        target.write_text('keep this')
        self.path.unlink()
        self.path.symlink_to(target)
        with self.assertRaises(DocumentError):
            save_document(self.path, 'do not write', snapshot)
        self.assertEqual(target.read_text(), 'keep this')

    def test_new_name_created_during_publication_cannot_be_replaced(self):
        target = self.root/'new.iv'
        real_link = os.link

        def concurrent_creator(*arguments, **options):
            target.write_text('concurrent creator')
            return real_link(*arguments, **options)

        with patch('editor_files.os.link', side_effect=concurrent_creator), self.assertRaises(FileExistsError):
            save_document(target, 'editor content', None)
        self.assertEqual(target.read_text(), 'concurrent creator')
        self.assertEqual(list(self.root.glob('.invariant-save-*')), [])
