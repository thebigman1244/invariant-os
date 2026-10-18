"""Bound the installed-VM refresh job and clean its entire owned cgroup.

This is test orchestration, not an application confinement policy. The fixed
refresh command is permitted only after the disposable guest identity check.
"""
from pathlib import Path
import secrets
import subprocess

from guest_fixture import test_vm_context

ENVIRONMENT = {'PATH':'/usr/sbin:/usr/bin:/sbin:/bin',
    'LANG':'C.UTF-8', 'LC_ALL':'C.UTF-8'}
DEADLINE = 1900
STOP_SECONDS = 20
ROOT_PREFIX = ['sudo','-S','-p','']
PASSWORD = 'invariant-vm\n'  # Public disposable guest fixture only.


def service_arguments(unit, command, deadline=DEADLINE, stop_seconds=STOP_SECONDS):
    return ['/usr/bin/systemd-run','--unit='+unit,'--wait','--pipe',
        '--property=Type=exec','--property=Slice=system.slice',
        '--property=KillMode=control-group','--property=SendSIGKILL=yes',
        '--property=RuntimeMaxSec='+str(deadline)+'s',
        '--property=TimeoutStopSec='+str(stop_seconds)+'s',
        '--property=UMask=0022','--property=WorkingDirectory=/',
        '--setenv=PATH='+ENVIRONMENT['PATH'],'--setenv=LANG=C.UTF-8',
        '--setenv=LC_ALL=C.UTF-8','--',*command]


def _run(arguments, *, root=False, timeout=10):
    return subprocess.run((ROOT_PREFIX if root else [])+arguments,
        input=PASSWORD if root else None, stdin=None if root else subprocess.DEVNULL,
        capture_output=True,text=True,timeout=timeout,env=ENVIRONMENT)


def _snapshot(unit):
    result = _run(['/usr/bin/systemctl','show',unit,'--no-pager',
        '--property=LoadState,ActiveState,SubState,Result,ControlGroup,ExecMainStatus'])
    values = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') not in ('loaded','not-found'):
        raise RuntimeError('Cannot inspect the owned refresh service: '+result.stderr[-2000:])
    return values


def _empty_cgroup(path):
    try:
        values = dict(line.split() for line in (path/'cgroup.events').read_text().splitlines())
    except FileNotFoundError:
        return not path.exists()
    return values.get('populated') == '0'


def refresh_runtime(report):
    # This refusal must precede every privileged command.
    fixture = test_vm_context()
    unit = 'invariant-vm-refresh-'+secrets.token_hex(16)+'.service'
    proof = {'unit':unit,'deadline_seconds':DEADLINE,'stop_seconds':STOP_SECONDS,
        'kill_mode':'control-group','fixture':fixture,'scope_empty_after_exit':False,
        'application_deadlines_changed':False}
    report['runtime_refresh_scope'] = proof
    command = service_arguments(unit,['/usr/bin/invariant-runtime','refresh'])
    result = subprocess.CompletedProcess(command,1,'','')
    try:
        result = _run(command,root=True,timeout=DEADLINE+STOP_SECONDS+20)
        proof['service_after_wait'] = _snapshot(unit)
    except (OSError,RuntimeError,subprocess.SubprocessError) as error:
        proof['runner_error'] = type(error).__name__+': '+str(error)
        def text(value):
            return value.decode(errors='replace') if isinstance(value,bytes) else value or ''
        result = subprocess.CompletedProcess(command,124,
            text(getattr(error,'stdout',None)),
            text(getattr(error,'stderr',None))+'\n'+proof['runner_error'])
    finally:
        try:
            stopped = _run(['/usr/bin/systemctl','stop',unit],root=True,timeout=STOP_SECONDS+25)
            proof['stop_returncode'] = stopped.returncode
            proof['service_after_stop'] = state = _snapshot(unit)
            expected = '/system.slice/'+unit
            actual = state.get('ControlGroup','')
            empty = _empty_cgroup(Path('/sys/fs/cgroup'+expected))
            proof['kernel_cgroup_empty'] = empty
            proof['scope_empty_after_exit'] = (state.get('ActiveState') in ('inactive','failed')
                and actual in ('',expected) and empty)
            if proof['scope_empty_after_exit'] and state.get('LoadState') == 'loaded':
                reset = _run(['/usr/bin/systemctl','reset-failed',unit],root=True)
                proof['reset_failed_returncode'] = reset.returncode
        except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as error:
            proof['cleanup_error'] = type(error).__name__+': '+str(error)
        if not proof['scope_empty_after_exit']:
            result = subprocess.CompletedProcess(command,1,result.stdout,
                result.stderr+'\nThe owned VM runtime refresh group did not confirm empty cleanup.')
    report['checks']['managed_runtime_refresh_cleanup'] = proof['scope_empty_after_exit']
    return result
