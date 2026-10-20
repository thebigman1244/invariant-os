"""Verified budgets and cleanup for the actual post-Flatpak process scope.

This does not authorize execution. The caller must authenticate the pinned
native guard and validate its executable, namespace and permission policy.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
import time

from isolation_scope import (CGROUP_ROOT, DEFAULT_BUDGET, ScopeBudget, ScopeError,
                             control, manager_environment, populated, verify_kernel_budget)
from launch_peer import LaunchPeer
from aggregate_scope import AggregateScope


def scope_name(application: str, instance: str) -> str:
    if (not isinstance(application, str) or len(application) > 180
            or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*){2,}', application)
            or not isinstance(instance, str) or not re.fullmatch(r'0|[1-9][0-9]{0,9}', instance)
            or int(instance) > 0xffffffff):
        raise ScopeError('invalid Flatpak app or instance identity')
    return f'app-flatpak-{application}-{instance}.scope'


def peer_group(peer: LaunchPeer, unit: str) -> tuple[str, Path]:
    entries = [line[3:] for line in (peer.proc/'cgroup').read_text().splitlines() if line.startswith('0::')]
    if len(entries) != 1:
        raise ScopeError('a unified app cgroup is required')
    relative = PurePosixPath(entries[0])
    if (not relative.is_absolute() or '..' in relative.parts or relative.name != unit
            or f'user@{os.getuid()}.service' not in relative.parts):
        raise ScopeError('the blocked peer is not in the expected local app scope')
    group = CGROUP_ROOT.joinpath(*relative.parts[1:])
    if not group.resolve().is_relative_to(CGROUP_ROOT.resolve()):
        raise ScopeError('the app scope escaped the unified hierarchy')
    peer.assert_alive()
    return str(relative), group


def unit_properties(environment: dict, unit: str) -> dict:
    result = control(environment, 'show', unit, '--property=ControlGroup',
                     '--property=LoadState', '--property=ActiveState', '--property=OOMPolicy')
    if result.returncode:
        raise ScopeError('the local app scope could not be inspected')
    return dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)


@dataclass(frozen=True)
class FlatpakScope:
    unit: str
    relative: str
    group: Path
    environment: dict
    budget: ScopeBudget
    aggregate: AggregateScope | None = None

    def verify(self, peer: LaunchPeer) -> None:
        relative, group = peer_group(peer, self.unit)
        if relative != self.relative or group != self.group:
            raise ScopeError('the app changed its process scope')
        verify_kernel_budget(self.group, self.budget)
        if self.aggregate is not None:
            self.aggregate.verify_member(self.group)
        peer.assert_alive()

    def finish(self) -> None:
        if not populated(self.group):
            return
        # Do not wait for a default stop timeout before terminating descendants.
        control(self.environment, 'kill', '--signal=KILL', '--kill-whom=all', self.unit)
        control(self.environment, 'stop', '--no-block', self.unit)
        deadline = time.monotonic()+2
        while populated(self.group):
            if time.monotonic() >= deadline:
                raise ScopeError('app descendants are still present after shutdown')
            time.sleep(.01)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.finish()


def apply_budget(peer: LaunchPeer, application: str, instance: str,
                 budget: ScopeBudget = DEFAULT_BUDGET, *,
                 aggregate: AggregateScope | None = None) -> FlatpakScope:
    if (os.getuid() == 0 or type(budget) is not ScopeBudget
            or (aggregate is not None and type(aggregate) is not AggregateScope)):
        raise ScopeError('an ordinary user and a validated app budget are required')
    unit = scope_name(application, instance)
    relative, group = peer_group(peer, unit)
    environment = manager_environment()
    properties = unit_properties(environment, unit)
    if (properties.get('ControlGroup') != relative or properties.get('LoadState') != 'loaded'
            or properties.get('ActiveState') != 'active' or properties.get('OOMPolicy') != 'kill'):
        raise ScopeError('the app scope or its creation-time OOM policy was not enforced')
    peer.assert_alive()
    scope = FlatpakScope(unit, relative, group, environment, budget, aggregate)
    try:
        result = control(environment, 'set-property', '--runtime', unit,
            f'MemoryMax={budget.memory}', 'MemorySwapMax=0', f'TasksMax={budget.tasks}',
            f'CPUQuota={budget.cpu_percent}%')
        if result.returncode:
            raise ScopeError('the local manager refused app resource limits: '+result.stderr.strip())
        scope.verify(peer)
        return scope
    except BaseException:
        scope.finish()
        raise
