#!/usr/bin/env python3
"""Check actual generated boot menus before retaining an ISO candidate."""
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from live_session import selected_session

TITLES = ('Invariant OS (Wayland)', 'Invariant OS (X11 compatibility)',
          'Invariant OS (X11 fail-safe graphics)')


def validate(root: Path) -> dict:
    grub = (root / 'boot/grub/grub.cfg').read_text()
    syslinux = (root / 'isolinux/live.cfg').read_text()
    groups = {'grub': [], 'syslinux': []}
    for match in re.finditer(r'(?m)^menuentry "(Invariant OS [^"]+)"[^\n]*\{\n(.*?)^}',
                             grub, re.DOTALL):
        title, body = match.groups()
        kernel = re.search(r'(?m)^\s*linux\s+(\S+)\s+([^\n]+)$', body)
        initrd = re.search(r'(?m)^\s*initrd\s+(\S+)\s*$', body)
        if not kernel or not initrd:
            raise ValueError('Incomplete GRUB live entry')
        groups['grub'].append((title, kernel[2], kernel[1], initrd[1]))
    for block in re.split(r'(?m)^label ', syslinux)[1:]:
        title = re.search(r'(?m)^\s*menu label \^?(Invariant OS [^\n]+)$', block)
        kernel = re.search(r'(?m)^\s*linux\s+(\S+)\s*$', block)
        initrd = re.search(r'(?m)^\s*initrd\s+(\S+)\s*$', block)
        append = re.search(r'(?m)^\s*append\s+([^\n]+)$', block)
        if not all((title, kernel, initrd, append)):
            raise ValueError('Incomplete Syslinux live entry')
        groups['syslinux'].append((title[1], append[1], kernel[1], initrd[1]))
    report = {}
    for backend, entries in groups.items():
        if tuple(entry[0] for entry in entries) != TITLES:
            raise ValueError(f'{backend}: missing, reordered or unexpected live desktop entries')
        report[backend] = []
        for (title, command, kernel, initrd), session in zip(entries, ('wayland', 'x11', 'x11')):
            if selected_session(command) != session:
                raise ValueError(f'{backend}: wrong session in {title}')
            for option in ('boot=live', 'username=live', 'live-config.nocomponents=sddm,xinit'):
                if option not in command.split():
                    raise ValueError(f'{backend}: missing {option} in {title}')
            if 'fail-safe' in title and not {'noapic', 'nosmp'} <= set(command.split()):
                raise ValueError(f'{backend}: missing fail-safe hardware flags')
            for name in (kernel, initrd):
                path = (root / name.lstrip('/')).resolve()
                if not path.is_relative_to(root.resolve()) or not path.is_file():
                    raise ValueError(f'{backend}: missing kernel/initrd {name}')
            report[backend].append({'title': title, 'session': session, 'command_line': command})
    if not re.search(r'(?m)^set default=0\s*$', (root / 'boot/grub/config.cfg').read_text()):
        raise ValueError('GRUB must start with the normal Wayland entry')
    first = re.split(r'(?m)^label ', syslinux)[1]
    if len(re.findall(r'(?m)^\s*menu default\s*$', syslinux)) != 1 or 'menu default' not in first:
        raise ValueError('Syslinux must start with the normal Wayland entry')
    return report


if __name__ == '__main__':
    print(json.dumps(validate(Path(sys.argv[1])), indent=2))
