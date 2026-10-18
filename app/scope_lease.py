"""Owned lifetime for an interactive, kernel-budgeted child.

Resource control only. The caller must separately constrain filesystem,
namespaces, executable identity, protocol and authority before doing work.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import select
import signal
import subprocess
import time
import uuid

import isolation_scope as scopes


class ScopeLease:
    def __init__(self, command: list[str], descriptors: tuple[int, ...], budget: scopes.ScopeBudget, *,
                 aggregate=None):
        if (os.getuid() == 0 or type(budget) is not scopes.ScopeBudget or not command
                or not Path(command[0]).is_absolute() or any(type(fd) is not int or fd < 0 for fd in descriptors)):
            raise scopes.ScopeError('an ordinary user, fixed command and budget are required')
        self.command, self.descriptors, self.budget = command, descriptors, budget
        if aggregate is not None:
            from aggregate_scope import AggregateScope
            if type(aggregate) is not AggregateScope:
                raise scopes.ScopeError('A verified shared programming budget is required.')
            aggregate.verify()
        self.aggregate = aggregate
        self.unit = 'invariant-app-'+uuid.uuid4().hex+'.scope'
        self.environment = scopes.manager_environment()
        self.process = self.captured = None
        self.relative = None
        self.group = None
        self._read = self._write = -1
        self.closed = False
        self.output = b'', b''

    def start(self) -> 'ScopeLease':
        if self.process is not None or self.closed:
            raise scopes.ScopeError('use a fresh resource lease')
        if self.aggregate is not None:
            self.aggregate.verify()
        self._read, self._write = os.pipe2(os.O_CLOEXEC)
        os.set_blocking(self._read, False)
        bootstrap = str(Path(scopes.__file__).resolve())
        arguments = [str(scopes.SYSTEMD_RUN), '--user', '--scope', '--quiet', '--collect', '--unit='+self.unit,
            f'--property=MemoryMax={self.budget.memory}', '--property=MemorySwapMax=0',
            f'--property=TasksMax={self.budget.tasks}', f'--property=CPUQuota={self.budget.cpu_percent}%',
            '--property=OOMPolicy=kill', '--property=TimeoutStopSec=2s', '/usr/bin/python3', '-I', bootstrap,
            self.unit, str(self.budget.memory), str(self.budget.tasks), str(self.budget.cpu_percent),
            str(self._write), *self.command]
        if self.aggregate is not None:
            arguments.insert(6, '--slice='+self.aggregate.unit)
        try:
            self.process = subprocess.Popen(arguments, pass_fds=(*self.descriptors, self._write),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=True, env=self.environment, close_fds=True, umask=0o077)
            self.captured = scopes._CapturedPipes(self.process)
            os.close(self._write)
            self._write = -1
            deadline = time.monotonic()+8
            while time.monotonic() < deadline:
                if select.select([self._read], [], [], .1)[0]:
                    record = os.read(self._read, 4097)
                    if not record or len(record) > 4096:
                        raise scopes.ScopeError('the resource bootstrap did not attest its controls')
                    message = json.loads(record)
                    if set(message) != {'group'}:
                        raise scopes.ScopeError('the resource bootstrap returned an invalid identity')
                    self.relative = message['group']
                    self.group = scopes.group_path(self.relative, self.unit)
                    scopes.verify_kernel_budget(self.group, self.budget)
                    if self.aggregate is not None:
                        self.aggregate.verify_member(self.group)
                    return self
            raise scopes.ScopeError('the resource bootstrap timed out')
        except BaseException:
            self.close()
            raise
        finally:
            for name in ('_read', '_write'):
                descriptor = getattr(self, name)
                setattr(self, name, -1)
                if descriptor >= 0:
                    os.close(descriptor)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        errors = []
        if self.process is not None:
            try:
                if self.process.poll() is None:
                    try:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                self.process.wait(timeout=3)
            except BaseException as error:
                errors.append(error)
            try:
                scopes.finish_scope(self.unit, self.environment, self.relative)
            except BaseException as error:
                errors.append(error)
            if self.captured is not None:
                try:
                    self.captured.pump(3, enforce_limit=False)
                    self.output = self.captured.output()
                except BaseException as error:
                    errors.append(error)
                finally:
                    self.captured.close()
                    self.captured = None
            else:
                for stream in (self.process.stdout, self.process.stderr):
                    if stream is not None:
                        stream.close()
        if errors:
            self.closed = False  # A caller can retry failed whole-scope cleanup.
            if not isinstance(errors[0], Exception):
                raise errors[0]
            raise scopes.ScopeError('could not confirm complete resource-lease cleanup') from errors[0]

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.close()
