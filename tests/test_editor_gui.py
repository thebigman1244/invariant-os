"""Actual Qt editor save, conflict, cancellation and language highlighting."""
import os
from pathlib import Path
import platform
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
HAVE_QT = False
if platform.system() == 'Linux':
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMessageBox
        from editor import Editor
        HAVE_QT = True
    except ImportError:
        pass


@unittest.skipUnless(HAVE_QT, 'Linux Qt required')
class EditorGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['invariant-editor-tests'])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)/'hello.iv'
        self.path.write_text('print("café");\n', encoding='utf-8')
        self.editor = Editor(self.path)
        self.editor.show()
        self.app.processEvents()
        self.addCleanup(self.finish)

    def finish(self):
        self.editor.text.document().setModified(False)
        self.editor.close()
        self.app.processEvents()

    def test_file_menu_save_writes_actual_edited_utf8_and_clears_modified_state(self):
        self.editor.text.selectAll()
        self.editor.text.insertPlainText('print("edited café");\n')
        self.assertTrue(self.editor.text.document().isModified())
        self.assertIn(' •', self.editor.windowTitle())
        self.assertIn(self.editor.save_action, self.editor.file_menu.actions())
        self.editor.save_action.trigger()
        self.assertEqual(self.path.read_text(), 'print("edited café");\n')
        self.assertFalse(self.editor.text.document().isModified())

    def test_external_change_refuses_save_and_keeps_editor_changes(self):
        self.editor.text.insertPlainText('// unsaved edit\n')
        content = self.editor.text.toPlainText()
        self.path.write_text('outside change')
        with patch('editor.QMessageBox.warning') as warning:
            self.assertFalse(self.editor.save())
        self.assertIn('changed outside', warning.call_args.args[2])
        self.assertEqual(self.path.read_text(), 'outside change')
        self.assertEqual(self.editor.text.toPlainText(), content)
        self.assertTrue(self.editor.text.document().isModified())

    def test_close_cancel_preserves_text_and_discard_closes(self):
        self.editor.text.insertPlainText('// unsaved\n')
        content = self.editor.text.toPlainText()
        with patch('editor.QMessageBox.question', return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.editor.close())
        self.assertTrue(self.editor.isVisible())
        self.assertEqual(self.editor.text.toPlainText(), content)
        with patch('editor.QMessageBox.question', return_value=QMessageBox.StandardButton.Discard):
            self.assertTrue(self.editor.close())
        self.assertEqual(self.path.read_text(), 'print("café");\n')

    def test_failed_close_save_keeps_window_open(self):
        self.editor.text.insertPlainText('// unsaved\n')
        self.path.write_text('outside change')
        with patch('editor.QMessageBox.question', return_value=QMessageBox.StandardButton.Save), \
                patch('editor.QMessageBox.warning'):
            self.assertFalse(self.editor.close())
        self.assertTrue(self.editor.isVisible())

    def test_save_as_cancel_and_new_document_save(self):
        target = self.path.with_suffix('.ivl')
        self.editor.text.insertPlainText('// new version\n')
        with patch('editor.QFileDialog.getSaveFileName', return_value=('', '')):
            self.assertFalse(self.editor.save_as())
        self.assertEqual(self.editor.path, self.path)
        self.assertTrue(self.editor.text.document().isModified())
        with patch('editor.QFileDialog.getSaveFileName', return_value=(str(target), '')):
            self.assertTrue(self.editor.save_as())
        self.assertEqual(target.read_text(), self.editor.text.toPlainText())
        self.assertEqual(self.editor.path, target)
        self.assertIn('Invariant Low', self.editor.statusBar().currentMessage())
        self.assertFalse(self.editor.text.document().isModified())

    def test_crlf_document_keeps_its_line_endings_after_editing(self):
        self.path.write_bytes(b'print(1);\r\nprint(2);\r\n')
        self.editor.open_path(self.path)
        self.editor.text.moveCursor(self.editor.text.textCursor().MoveOperation.End)
        self.editor.text.insertPlainText('print(3);\n')
        self.assertTrue(self.editor.save())
        self.assertEqual(self.path.read_bytes(), b'print(1);\r\nprint(2);\r\nprint(3);\r\n')

    def test_keyword_format_offsets_are_correct_after_non_bmp_unicode(self):
        self.editor.text.setPlainText('"😀"; print(42); // comment')
        self.editor.highlighter.rehighlight()
        formats = self.editor.text.document().firstBlock().layout().formats()
        keywords = [item for item in formats if item.format.foreground().color().name() == '#80aaff']
        self.assertEqual([(item.start, item.length) for item in keywords], [(6, 5)])

    def test_find_wraps_in_both_directions_without_changing_the_file(self):
        self.editor.text.setPlainText('first café\nsecond café\n')
        self.editor.find_field.setText('café')
        self.assertTrue(self.editor.find())
        self.assertEqual(self.editor.text.textCursor().selectionStart(), 6)
        self.assertTrue(self.editor.find())
        self.assertEqual(self.editor.text.textCursor().selectionStart(), 18)
        self.assertTrue(self.editor.find())
        self.assertEqual(self.editor.text.textCursor().selectionStart(), 6)
        self.assertTrue(self.editor.find(backward=True))
        self.assertEqual(self.editor.text.textCursor().selectionStart(), 18)
        cursor = self.editor.text.textCursor()
        self.editor.find_field.setText('absent')
        self.assertFalse(self.editor.find())
        after = self.editor.text.textCursor()
        self.assertEqual((after.position(), after.anchor()), (cursor.position(), cursor.anchor()))
        self.assertEqual(self.path.read_text(), 'print("café");\n')
