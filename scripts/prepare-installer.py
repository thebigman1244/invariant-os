#!/usr/bin/env python3
"""Enable network-mirror setup in the disposable trixie live-build data."""
import argparse
from pathlib import Path


def enable_mirror(data: Path) -> None:
    excluded = data/'udeb_exclude'
    included = data/'amd64_netinst_udeb_include'
    # Read both first: an incompatible/missing template must not be half-edited.
    exclusions = excluded.read_text().splitlines()
    inclusions = included.read_text().splitlines()
    if 'netcfg' not in inclusions:
        raise ValueError('Expected trixie amd64 netinst installer data')
    exclusions = [line for line in exclusions if line.strip() != 'apt-mirror-setup']
    if 'apt-mirror-setup' not in inclusions:
        inclusions.append('apt-mirror-setup')
    excluded.write_text('\n'.join(exclusions)+ ('\n' if exclusions else ''))
    included.write_text('\n'.join(inclusions)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    enable_mirror(parser.parse_args().data)
