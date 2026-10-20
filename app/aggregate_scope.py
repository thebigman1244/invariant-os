"""Verify the shared programming budget without moving desktop/controllers.

Only fixed root-owned policy is used by the public factory. Individual scope
identity, permissions, limits and cleanup remain the caller's responsibility.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re

from guard_identity import GuardIdentityError, _open_root_file, _read
from isolation_scope import CGROUP_ROOT, ScopeError, control, manager_environment

UNIT = 'app-invariant.slice'
UNIT_FILE = Path('/usr/lib/systemd/user')/UNIT
DROPIN_FILE = Path('/usr/lib/systemd/user/app-flatpak-org.invariant.Terminal-.scope.d/50-invariant-aggregate.conf')
UNIT_CONTENT = (b'[Unit]\nDescription=Invariant private programming sessions\n\n[Slice]\n'
                b'MemoryMax=60%\nMemorySwapMax=0\nTasksMax=256\nCPUWeight=80\nMemoryOOMGroup=no\n')
DROPIN_CONTENT = b'[Scope]\nSlice=app-invariant.slice\n'


@dataclass(frozen=True)
class _Policy:
    unit: str
    fragment: Path
    files: tuple[tuple[Path, bytes], ...]
    tasks: int = 256
    cpu_weight: int = 80
    memory_percent: int = 60


def _policy() -> _Policy:
    return _Policy(UNIT, UNIT_FILE, ((UNIT_FILE, UNIT_CONTENT), (DROPIN_FILE, DROPIN_CONTENT)))


def _verify_policy(policy: _Policy) -> None:
    if (type(policy) is not _Policy or not re.fullmatch('app-invariant[a-z0-9]*[.]slice', policy.unit)
            or type(policy.tasks) is not int or not 2 <= policy.tasks <= 256
            or policy.cpu_weight != 80 or policy.memory_percent != 60):
        raise ScopeError('The shared programming policy is invalid.')
    try:
        for path, expected in policy.files:
            descriptor = _open_root_file(path, 4096, 0o644)
            try:
                data, _ = _read(descriptor, 4096)
                if data != expected:
                    raise ScopeError('The shared programming policy changed.')
            finally:
                os.close(descriptor)
    except GuardIdentityError as error:
        raise ScopeError('The shared programming policy is not an intact OS file.') from error


@dataclass(frozen=True)
class AggregateScope:
    policy: _Policy
    relative: str
    group: Path
    identity: tuple[int, int]
    memory_max: int
    physical_memory: int
    environment: dict

    @property
    def unit(self):
        return self.policy.unit

    def verify(self) -> None:
        _verify_policy(self.policy)
        info = self.group.stat()
        if (info.st_dev, info.st_ino) != self.identity:
            raise ScopeError('The shared programming group was replaced.')
        expected = {'memory.max':self.memory_max, 'memory.swap.max':0,
                    'memory.oom.group':0, 'pids.max':self.policy.tasks,
                    'cpu.weight':self.policy.cpu_weight}
        for name, value in expected.items():
            if (self.group/name).read_text().strip() != str(value):
                raise ScopeError('The shared programming limit is not enforced: '+name)

    def verify_member(self, group: Path) -> None:
        self.verify()
        if group.parent != self.group or not group.is_dir():
            raise ScopeError('The private process is outside the shared programming budget.')

    def evidence(self) -> dict:
        self.verify()
        return {'verified':True, 'unit':self.unit, 'group':self.relative,
                'memory_max':self.memory_max, 'memory_swap_max':0, 'tasks_max':self.policy.tasks,
                'cpu_weight':self.policy.cpu_weight, 'memory_oom_group':0,
                'physical_memory':self.physical_memory}


def _prepare(policy: _Policy) -> AggregateScope:
    if os.getuid() == 0:
        raise ScopeError('Use an ordinary programming account.')
    _verify_policy(policy)
    environment = manager_environment()
    result = control(environment, 'start', policy.unit)
    if result.returncode:
        raise ScopeError('The shared programming group could not start.')
    result = control(environment, 'show', policy.unit, '--property=LoadState', '--property=ActiveState',
        '--property=ControlGroup', '--property=FragmentPath', '--property=DropInPaths',
        '--property=MemoryMax', '--property=MemorySwapMax', '--property=TasksMax', '--property=CPUWeight')
    fields = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if (result.returncode or fields.get('LoadState') != 'loaded' or fields.get('ActiveState') != 'active'
            or fields.get('FragmentPath') != str(policy.fragment) or fields.get('DropInPaths') != ''
            or fields.get('MemorySwapMax') != '0' or fields.get('TasksMax') != str(policy.tasks)
            or fields.get('CPUWeight') != str(policy.cpu_weight)
            or not re.fullmatch('[1-9][0-9]*', fields.get('MemoryMax',''))):
        raise ScopeError('The shared programming group has an unexpected policy or origin.')
    memory = int(fields['MemoryMax'])
    physical = os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
    if not 0 < memory <= physical*policy.memory_percent//100+os.sysconf('SC_PAGE_SIZE'):
        raise ScopeError('The shared programming memory limit exceeds its OS policy.')
    relative = PurePosixPath(fields.get('ControlGroup',''))
    if (not relative.is_absolute() or '..' in relative.parts
            or relative.parts[-3:] != (f'user@{os.getuid()}.service', 'app.slice', policy.unit)):
        raise ScopeError('The shared programming group is outside this account.')
    group = CGROUP_ROOT.joinpath(*relative.parts[1:])
    if not group.resolve(strict=True).is_relative_to(CGROUP_ROOT.resolve(strict=True)):
        raise ScopeError('The shared programming group escaped the unified hierarchy.')
    info = group.stat()
    aggregate = AggregateScope(policy, str(relative), group, (info.st_dev,info.st_ino), memory, physical, environment)
    aggregate.verify()
    return aggregate


def prepare_programming_group() -> AggregateScope:
    return _prepare(_policy())
