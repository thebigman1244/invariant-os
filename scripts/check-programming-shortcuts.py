#!/usr/bin/env python3
"""Check the packaged fresh-profile shortcut with the target KDE config reader.

This checks the real configuration format, not keyboard delivery or confinement.
It never changes an existing user's shortcuts or starts an application.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main() -> None:
    template = Path('/etc/skel/.config/kglobalshortcutsrc')
    with tempfile.TemporaryDirectory(prefix='invariant-shortcut-format-') as temporary:
        home = Path(temporary)
        config = home/'.config'
        config.mkdir(mode=0o700)
        destination = config/'kglobalshortcutsrc'
        shutil.copyfile(template, destination)
        environment = {'PATH':'/usr/bin:/bin', 'HOME':str(home),
                       'XDG_CONFIG_HOME':str(config), 'LANG':'C.UTF-8'}

        def read(entry):
            result = subprocess.run(['/usr/bin/kreadconfig6', '--file', str(destination),
                '--group', 'services', '--group', entry, '--key', '_launch'],
                env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                check=True, timeout=10)
            return result.stdout.strip()

        if read('invariant-terminal.desktop') != 'Ctrl+Alt+T':
            raise ValueError('The fresh-profile shortcut does not select Invariant Terminal.')
        if read('org.kde.konsole.desktop') != 'none':
            raise ValueError('The fresh-profile shortcut still selects the host terminal.')
        # Default shortcut metadata would affect existing users even when the
        # fresh-profile skeleton is not copied into their home directory.
        desktop = Path('/usr/share/applications/invariant-terminal.desktop').read_text()
        if any(line.startswith('X-KDE-Shortcuts=') for line in desktop.splitlines()):
            raise ValueError('Fresh-profile bindings must not become a global application default.')
        if os.environ.get('INVARIANT_REQUIRE_INSTALLED_ENTRY_TESTS') == '1':
            if (Path.home()/'.config/kglobalshortcutsrc').exists():
                raise ValueError('Package installation unexpectedly copied defaults to the existing test user.')
    print('Fresh-profile terminal shortcut parses with target KDE; actual keyboard delivery remains a native desktop test.')


if __name__ == '__main__':
    main()
