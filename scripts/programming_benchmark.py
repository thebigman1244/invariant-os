#!/usr/bin/env python3
"""Measure complete native/managed programming workflows in the disposable VM.

This does not measure startup-to-first-paint or certify a performance budget.
Each worker is a new process; the managed route keeps all its normal checks.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import platform
import pwd
import re
import resource
import statistics
import subprocess
import sys
import tempfile
import time

MODES=('native','managed')


def require_test_vm():
    if (sys.platform!='linux' or os.getuid()==0 or pwd.getpwuid(os.getuid()).pw_name!='invariant'
            or Path('/sys/block/vda/serial').read_text().strip()!='INVARIANT_VM_TARGET'
            or Path('/sys/block/vda/size').read_text().strip()!='67108864'):
        raise ValueError('Programming measurements require the ordinary disposable VM account.')


def application_resources(output):
    matches=re.findall(rb'(?m)^INVARIANT_TERMINAL_RESOURCES (\{[^\r\n]*\})\r?$',output)
    if len(matches)!=1 or len(matches[0])>4096:
        raise ValueError('The actual application resource report is missing or ambiguous.')
    report=json.loads(matches[0])
    fields={'format','self_cpu_ms','waited_child_cpu_ms','self_max_rss_kib','waited_child_max_rss_kib'}
    if (not isinstance(report,dict) or set(report)!=fields or type(report['format']) is not int or report['format']!=1
            or any(type(report[key]) not in (int,float) or not math.isfinite(report[key]) or report[key]<0
                for key in fields-{'format'}) or report['self_max_rss_kib']==0):
        raise ValueError('The actual application resource report is invalid.')
    return report


def worker(mode,wayland):
    require_test_vm()
    if mode not in MODES:
        raise ValueError('Unknown measurement mode.')
    before_self=resource.getrusage(resource.RUSAGE_SELF)
    before_child=resource.getrusage(resource.RUSAGE_CHILDREN)
    started=time.perf_counter()
    if mode=='managed':
        sys.path.insert(0,'/usr/lib/invariant')
        from managed_launch import run_terminal
        result=run_terminal(smoke=True,wayland=wayland)
        output,errors,code=result.stdout,result.stderr,result.returncode
        proof=result.evidence
        identity={'instance_id':proof['profile']['instance_id'],'generation':proof['generation'],
            'scope_empty_after_exit':proof['scope_empty_after_exit'],
            'private_state':proof['preparation']['private_state'],
            'native_wayland':proof['profile']['native_wayland'],
            'aggregate':proof['aggregate'],
            'preparation_resources':proof['preparation_resources'],
            'preparation_scope_empty_after_exit':proof['preparation_scope_empty_after_exit'],
            'kernel_limits':proof['kernel_limits'],'launch_timings_ms':proof['timings_ms']}
        if (identity['scope_empty_after_exit'] is not True or identity['private_state'] is not True
                or identity['native_wayland'] is not bool(wayland)
                or identity['aggregate']['verified'] is not True):
            raise RuntimeError('The measured managed instance did not verify its profile and cleanup.')
    else:
        identity={}
        with tempfile.TemporaryDirectory(prefix='invariant-native-measure-') as temporary:
            root=Path(temporary)
            environment={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8',
                'USER':'invariant','LOGNAME':'invariant','SHELL':'/bin/bash',
                'QT_QPA_PLATFORM':'wayland' if wayland else 'offscreen',
                'QT_QUICK_BACKEND':'software','LIBGL_ALWAYS_SOFTWARE':'1'}
            for name,key in (('home','HOME'),('config','XDG_CONFIG_HOME'),('data','XDG_DATA_HOME'),
                             ('cache','XDG_CACHE_HOME'),('tmp','TMPDIR')):
                directory=root/name
                directory.mkdir(mode=0o700)
                environment[key]=str(directory)
            if wayland:
                environment.update(WAYLAND_DISPLAY=wayland,XDG_RUNTIME_DIR='/run/user/'+str(os.getuid()))
            result=subprocess.run(['/usr/bin/python3','/usr/lib/invariant/terminal.py',
                '--smoke-test','--programming-test'],cwd=root,env=environment,
                stdin=subprocess.DEVNULL,capture_output=True,timeout=45)
            output,errors,code=result.stdout,result.stderr,result.returncode
    elapsed=time.perf_counter()-started
    after_self=resource.getrusage(resource.RUSAGE_SELF)
    after_child=resource.getrusage(resource.RUSAGE_CHILDREN)
    platform_marker=b'Invariant Terminal Qt platform: '+(b'wayland' if wayland else b'offscreen')
    markers=(b'Invariant Terminal Qt/PTY smoke test passed.',
        b'Invariant Editor edit/save/run workflow passed for both languages.',platform_marker)
    if code!=0 or not all(marker in output for marker in markers):
        raise RuntimeError('The measured programming workflow did not pass: '+
            errors.decode(errors='replace')[-2000:]+' '+output.decode(errors='replace')[-2000:])
    return {'mode':mode,'passed':True,'wall_ms':elapsed*1000,'application_resources':application_resources(output),
        'controller_and_child_cpu_ms':1000*((after_self.ru_utime+after_self.ru_stime-before_self.ru_utime-before_self.ru_stime)
            +(after_child.ru_utime+after_child.ru_stime-before_child.ru_utime-before_child.ru_stime)),
        'reported_controller_max_rss_kib':after_self.ru_maxrss,
        'reported_child_max_rss_kib':after_child.ru_maxrss,**identity}


def validate_row(row,mode):
    if not isinstance(row,dict) or row.get('mode')!=mode or row.get('passed') is not True:
        raise ValueError('A measurement did not complete its requested workflow.')
    for key in ('wall_ms','controller_and_child_cpu_ms','reported_controller_max_rss_kib','reported_child_max_rss_kib'):
        value=row.get(key)
        if type(value) not in (float,int) or not math.isfinite(value) or value<0 or (key!='controller_and_child_cpu_ms' and value==0):
            raise ValueError('A measurement has invalid timing or resource data.')
    report=row.get('application_resources')
    application_resources(b'INVARIANT_TERMINAL_RESOURCES '+json.dumps(report).encode())
    if mode=='managed' and (not isinstance(row.get('instance_id'),str) or not row['instance_id']
            or not isinstance(row.get('generation'),str) or not row['generation']
            or row.get('private_state') is not True or row.get('scope_empty_after_exit') is not True):
        raise ValueError('A measured managed instance has no fresh-state/cleanup proof.')
    if mode=='managed':
        preparation=row.get('preparation_resources')
        if (not isinstance(preparation,dict) or preparation.get('verified') is not True
                or row.get('preparation_scope_empty_after_exit') is not True
                or preparation.get('memory_max')!=512*1024*1024 or preparation.get('memory_swap_max')!=0
                or preparation.get('tasks_max')!=32 or preparation.get('cpu_percent')!=100
                or preparation.get('memory_oom_group')!=1
                or not isinstance(preparation.get('scope'),str)
                or not isinstance(preparation.get('aggregate_group'),str)
                or not isinstance(row.get('aggregate'),dict)
                or preparation['aggregate_group']!=row['aggregate'].get('group')
                or not Path(preparation['scope']).is_absolute()
                or Path(preparation['scope']).parent.as_posix()!=preparation['aggregate_group']):
            raise ValueError('A measured managed instance has no verified preparation budget/cleanup proof.')


def measure(mode,wayland):
    arguments=[sys.executable,'-I',str(Path(__file__).resolve()),'--worker',mode]
    if wayland:
        arguments+=['--wayland',wayland]
    result=subprocess.run(arguments,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=90)
    if result.returncode!=0 or len(result.stdout)>65536:
        raise RuntimeError('Programming measurement worker failed: '+(result.stderr or result.stdout)[-4000:])
    row=json.loads(result.stdout)
    validate_row(row,mode)
    return row


def run_batch(sample,*,samples=20):
    if type(samples) is not int or not 5<=samples<=25:
        raise ValueError('Choose 5 to 25 measured samples per mode.')
    warmups=[]
    rows=[]
    for mode in MODES:
        row=sample(mode)
        validate_row(row,mode)
        warmups.append(row)
    # Counterbalance the ordering. Keep the raw sequence and first observations;
    # no page-cache flush or hardware cold-start claim is made.
    for index in range(samples):
        for mode in (MODES if index%2==0 else tuple(reversed(MODES))):
            row=sample(mode)
            validate_row(row,mode)
            rows.append(dict(row,round=index))
    managed=[row for row in warmups+rows if row['mode']=='managed']
    if len({row['generation'] for row in managed})!=1:
        raise ValueError('The measured runtime generation changed during collection.')
    if len({row['instance_id'] for row in managed})!=len(managed):
        raise ValueError('A measured managed instance identity was reused.')
    summary={}
    for mode in MODES:
        group=[row for row in rows if row['mode']==mode]
        values=sorted(row['wall_ms'] for row in group)
        summary[mode]={'samples':len(group),'median_wall_ms':statistics.median(values),
            'p95_wall_ms':values[math.ceil(.95*len(values))-1],
            'median_cpu_ms':statistics.median(row['controller_and_child_cpu_ms'] for row in group),
            'largest_reported_controller_rss_kib':max(row['reported_controller_max_rss_kib'] for row in group),
            'largest_reported_child_rss_kib':max(row['reported_child_max_rss_kib'] for row in group),
            'median_application_cpu_ms':statistics.median(row['application_resources']['self_cpu_ms']+row['application_resources']['waited_child_cpu_ms'] for row in group),
            'largest_application_self_rss_kib':max(row['application_resources']['self_max_rss_kib'] for row in group),
            'largest_application_waited_child_rss_kib':max(row['application_resources']['waited_child_max_rss_kib'] for row in group)}
    return {'passed':True,'kind':'complete_programming_workflow','samples_per_mode':samples,
        'warmups':warmups,'samples':rows,'summary':summary,
        'managed_to_native_median_wall_ratio':summary['managed']['median_wall_ms']/summary['native']['median_wall_ms'],
        'generation':managed[0]['generation'],
        'environment':{'kernel':platform.release(),'architecture':platform.machine(),'logical_cpus':os.cpu_count()},
        'limits':['Not startup-to-first-paint, cold-boot or hardware performance.',
            'Kernel-reported per-process maximum RSS is not aggregate application memory.',
            'Controller/waited-child wrapper trees differ between modes; application-reported CPU is the comparable app measure.',
            'Managed measurements retain additional isolation validation; caches are not flushed.',
            'No speed or memory acceptance threshold is established by this collection.']}


NATIVE_PACKAGES=('python3','python3-pyside6.qtwidgets','gcc','git')


def package_versions(output):
    rows={}
    for line in output.splitlines():
        name,version,status=line.split('\t')
        base=name.split(':',1)[0]
        if base not in NATIVE_PACKAGES or base in rows or status!='installed' or not version:
            raise ValueError('The native tool inventory is incomplete or ambiguous.')
        rows[base]={'package':name,'version':version}
    if set(rows)!=set(NATIVE_PACKAGES):
        raise ValueError('The native tool inventory is incomplete or ambiguous.')
    return rows


def environment_snapshot(wayland):
    result=subprocess.run(['/usr/bin/dpkg-query','-W','-f=${binary:Package}\t${Version}\t${db:Status-Status}\n',
        *NATIVE_PACKAGES],capture_output=True,text=True,check=True,timeout=10,
        env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8'})
    if len(result.stdout)>65536:
        raise ValueError('The native tool inventory is too large.')
    sys.path.insert(0,'/usr/lib/invariant')
    from managed_runtime import open_registered_runtime
    runtime=open_registered_runtime()
    with open('/proc/cpuinfo',encoding='utf-8') as stream:
        cpu=next((line.partition(':')[2].strip() for line in stream.read(256*1024).splitlines()
            if line.partition(':')[0].strip()=='model name'),'unknown')
    with open('/proc/meminfo',encoding='utf-8') as stream:
        memory=next((line.partition(':')[2].strip() for line in stream.read(65536).splitlines()
            if line.startswith('MemTotal:')),'unknown')
    return {'kernel':platform.release(),'architecture':platform.machine(),'logical_cpus':os.cpu_count(),
        'virtual_cpu_model':cpu,'guest_memory_total':memory,'controller_python':platform.python_version(),
        'backend':'wayland' if wayland else 'offscreen','native_tool_packages':package_versions(result.stdout),
        'managed_generation':runtime.generation.name,'managed_app_commit':runtime.expected.app_commit,
        'managed_runtime_commit':runtime.expected.runtime_commit,'managed_registration_sha256':runtime.registration_sha256,
        'native_state':'New temporary HOME/config/data/cache/tmp per sample; kernel page cache is not flushed.'}


def collect(wayland,*,samples=20):
    require_test_vm()
    before=environment_snapshot(wayland)
    report=run_batch(lambda mode:measure(mode,wayland),samples=samples)
    after=environment_snapshot(wayland)
    if before!=after or report['generation']!=before['managed_generation']:
        raise ValueError('The benchmark environment or tools changed during measurement.')
    report['environment']=before
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',choices=MODES)
    parser.add_argument('--wayland')
    parser.add_argument('--samples',type=int,default=20)
    args=parser.parse_args()
    require_test_vm()
    if args.worker:
        report=worker(args.worker,args.wayland)
    else:
        report=collect(args.wayland,samples=args.samples)
    print(json.dumps(report),flush=True)
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        print(json.dumps({'passed':False,'error':str(error)}),flush=True)
        raise SystemExit(1)
