"""Real parser/state regressions for output crossing into the host terminal."""
from pathlib import Path
import sys
import tracemalloc
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
try:
    import pyte
    from terminal_stream import CELL_CHARS, CONTROL_CHARS, SAVED_CURSORS, TerminalScreen, TerminalStream
except ImportError:
    pyte = None


@unittest.skipUnless(pyte is not None, 'pyte required')
class TerminalStreamTests(unittest.TestCase):
    def setUp(self):
        self.screen = TerminalScreen(80, 24, history=20)
        self.stream = TerminalStream(self.screen)

    def test_normal_utf8_colors_cursor_reports_and_split_controls(self):
        expected = pyte.HistoryScreen(80, 24, history=20)
        reference = pyte.ByteStream(expected)
        replies, expected_replies = [], []
        self.screen.write_process_input = replies.append
        expected.write_process_input = expected_replies.append
        output = ('café 界 e\u0301\r\n\x1b[31mred\x1b[0m\x1b[2;4Hhere'
                  '\x1b7\x1b[5;8Hthere\x1b8!\x1b[6n\x1b]2;Project\x1b\\').encode()
        reference.feed(output)
        for value in output:
            self.stream.feed(bytes([value]))
        self.assertEqual(self.screen.display, expected.display)
        self.assertEqual(self.screen.buffer, expected.buffer)
        self.assertEqual(self.screen.title, 'Project')
        self.assertEqual(replies, expected_replies)

    def test_oversized_csi_and_osc_stay_bounded_across_reads_and_recover(self):
        for prefix, terminator, payload in ((b'\x1b[', b'm', b'1'),
                                           (b'\x1b[', b'm', b';'),
                                           (b'\x1b]2;', b'\x1b\\', b'x'),
                                           ('\x9b'.encode(), b'm', b'1'),
                                           ('\x9d2;'.encode(), b'\x07', b'x')):
            with self.subTest(prefix=prefix):
                self.stream.feed(prefix)
                tracemalloc.start()
                try:
                    for _ in range(1024):
                        self.stream.feed(payload * 1024)
                        self.assertLessEqual(len(self.stream._control), CONTROL_CHARS)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertLess(peak, 256 * 1024)
                self.stream.feed(terminator + b'RECOVERED\r\n')
                self.assertTrue(any('RECOVERED' in row for row in self.screen.display))
                self.assertEqual(self.screen.title, '')

    def test_malformed_complete_controls_do_not_kill_the_parser(self):
        for control in (b'\x1b[4J', b'\x1b[4K', b'\x1b[1;2;3H',
                        '\x1b[²A'.encode(), b'\x1b[' + b'9' * CONTROL_CHARS + b'A'):
            self.stream.feed(control + b'VISIBLE\r\n')
        self.assertEqual(sum('VISIBLE' in row for row in self.screen.display), 5)
        self.stream.feed(b'\x1b[32mOK')
        self.assertEqual(self.screen.buffer[self.screen.cursor.y][0].fg, 'green')

    def test_combining_marks_cannot_expand_cells_even_after_cursor_controls(self):
        self.stream.feed(b'x')
        for _ in range(128):
            self.stream.feed(('\u0301' * 128 + '\x1b[1;2H').encode())
        self.assertLessEqual(len(self.screen.buffer[0][0].data), CELL_CHARS)
        self.stream.feed(b'\x1b[2;1H' + ('z' + '\u0301' * 1000).encode())
        self.assertLessEqual(len(self.screen.buffer[1][0].data), CELL_CHARS)
        self.stream.feed(b'\r\nSTILL WORKS')
        self.assertTrue(any('STILL WORKS' in row for row in self.screen.display))

    def test_saved_cursor_stack_is_bounded(self):
        self.stream.feed(b'\x1b7' * 10000)
        self.assertEqual(len(self.screen.savepoints), SAVED_CURSORS)
        self.stream.feed(b'\x1b8' * (SAVED_CURSORS + 1) + b'RESTORED')
        self.assertIn('RESTORED', self.screen.display[0])

    def test_ambiguous_osc_terminators_cannot_leave_an_unbounded_inner_parser(self):
        for control in (b'\x1b]2;bad\x1b\x07', b'\x1b]2;bad\x1b\x1b\\'):
            self.stream.feed(control)
            self.assertTrue(self.stream._taking_plain_text)
            self.stream.feed(b'VISIBLE\r\n')
        self.assertEqual(sum('VISIBLE' in row for row in self.screen.display), 2)

    def test_end_of_output_discards_partial_control_before_trusted_status(self):
        self.stream.feed(b'\x1b]2;unfinished')
        self.stream.finish()
        self.stream.feed(b'[process exited: 7]')
        self.assertIn('[process exited: 7]', self.screen.display[0])
        self.assertEqual(self.screen.title, '')

    def test_discarded_control_strings_and_cancelled_sequences_do_not_render_payload(self):
        for prefix in (b'\x1bP', b'\x1bX', b'\x1b^', b'\x1b_'):
            self.stream.feed(prefix + b'PRIVATE' * 1000)
            self.stream.feed(b'\x1b')
            self.stream.feed(b'\\OK\r\n')
        self.stream.feed(b'\x1b[123\x18CANCELLED')
        self.assertNotIn('PRIVATE', '\n'.join(self.screen.display))
        self.assertEqual(sum('OK' in row for row in self.screen.display), 4)
        self.assertTrue(any('CANCELLED' in row for row in self.screen.display))

    def test_legacy_charset_switch_and_utf8_resume(self):
        self.stream.feed(b'\x1b%@')
        self.stream.feed(b'caf\xe9')
        self.stream.feed(b'\x1b%G')
        self.stream.feed(' 界'.encode())
        self.assertTrue(self.screen.display[0].startswith('café 界'))

    def test_origin_mode_cursor_report_with_default_and_explicit_margins(self):
        replies = []
        self.screen.write_process_input = replies.append
        self.stream.feed(b'\x1b[?6h\x1b[2;3H\x1b[6n')
        self.assertEqual(replies[-1], '\x1b[2;3R')
        self.stream.feed(b'\x1b[4;12r\x1b[2;3H\x1b[6n')
        self.assertEqual(replies[-1], '\x1b[2;3R')
        self.stream.feed(b'\x1b[?6l\r\nWORKS')
        self.assertTrue(any('WORKS' in row for row in self.screen.display))
