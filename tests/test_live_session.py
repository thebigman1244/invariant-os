"""Boot session choices produce an explicit, temporary SDDM configuration."""
import configparser
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from live_session import configure, selected_session


class LiveSessionTests(unittest.TestCase):
    def test_default_and_explicit_choices_write_the_requested_session(self):
        for command, expected in (('boot=live', 'plasma.desktop'),
                ('boot=live invariant.session=wayland', 'plasma.desktop'),
                ('boot=live invariant.session=x11 nosmp', 'plasmax11.desktop')):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temporary:
                destination = Path(temporary) / 'run/invariant/sddm-live.conf'
                configure(command, destination)
                config = configparser.ConfigParser()
                config.read(destination)
                self.assertEqual(config['Autologin']['Session'], expected)
                self.assertEqual(config['Autologin']['User'], 'live')
                self.assertFalse(config['Autologin'].getboolean('Relogin'))

    def test_invalid_and_duplicate_choices_do_not_change_configuration(self):
        for value in ('', 'auto', 'xcb', 'Wayland', 'x11 invariant.session=wayland',
                      'wayland invariant.session=wayland'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temporary:
                destination = Path(temporary) / 'session.conf'
                destination.write_text('existing')
                with self.assertRaises(ValueError):
                    configure('boot=live invariant.session=' + value, destination)
                self.assertEqual(destination.read_text(), 'existing')

    def test_partial_option_names_cannot_select_compatibility_mode(self):
        self.assertEqual(selected_session('boot=live other.invariant.session=x11'), 'wayland')
