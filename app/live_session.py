"""Explicit live desktop selection; an unsupported choice never selects X11."""
from pathlib import Path

SESSIONS = {'wayland': 'plasma.desktop', 'x11': 'plasmax11.desktop'}


def selected_session(command_line: str) -> str:
    values = [word.partition('=')[2] for word in command_line.split()
              if word.startswith('invariant.session=')]
    if len(values) > 1 or (values and values[0] not in SESSIONS):
        raise ValueError('Choose exactly one supported invariant.session value: wayland or x11')
    return values[0] if values else 'wayland'


def configure(command_line: str, destination: Path) -> str:
    session = selected_session(command_line)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text('[Autologin]\nUser=live\nSession=' + SESSIONS[session]
                           + '\nRelogin=false\n', encoding='utf-8')
    return session


if __name__ == '__main__':
    configure(Path('/proc/cmdline').read_text(), Path('/run/invariant/sddm-live.conf'))
