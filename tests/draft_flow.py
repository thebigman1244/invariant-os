"""Disposable real managed-app termination, draft recovery and fresh-instance gate.

The observer is test-only. Its caller owns and attests the launch peer; no app
message can choose a PID, directory or command for it. Normal launches never
create this observer or enable the terminating frontend helper.
"""
import base64
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import select
import signal
import stat
import tempfile
import threading
import time


class TerminationWatch:
    def __init__(self, peer, mode, digest):
        from launch_peer import LaunchPeer
        from project_channel import _unique, _constant
        if type(peer) is not LaunchPeer or mode not in ('kill','oom'):
            raise ValueError('An owned test peer and termination mode are required.')
        self.expected = {'v':1,'mode':mode,'sha256':digest}
        self.unique, self.constant = _unique, _constant
        self.stop = threading.Event()
        self.ready = self.signal_sent = False
        self.error = None
        self.pidfd = self.tmp = self.events = -1
        try:
            peer.assert_alive()
            self.pidfd = os.dup(peer.descriptor)
            self.tmp = os.open(peer.proc/'root/tmp',os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            records = (peer.proc/'cgroup').read_text().splitlines()
            if len(records)!=1 or not records[0].startswith('0::/'):
                raise ValueError('The test app has no unified process scope.')
            relative = PurePosixPath(records[0][3:])
            if '..' in relative.parts or relative.name in ('','/'):
                raise ValueError('The test app process scope is invalid.')
            group = Path('/sys/fs/cgroup').joinpath(*relative.parts[1:])
            self.events = os.open(group.parent/'memory.events',os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            self.before = self.memory_events()
            if 'oom_group_kill' not in self.before:
                raise RuntimeError('The kernel does not report group OOM events for this test.')
            self.thread = threading.Thread(target=self._run,daemon=True)
            self.thread.start()
        except BaseException:
            self.close()
            raise

    def memory_events(self):
        os.lseek(self.events,0,os.SEEK_SET)
        data = os.read(self.events,16385)
        if len(data)>16384:
            raise RuntimeError('The kernel memory event record exceeded its bound.')
        return dict((key,int(value)) for key,value in (line.split() for line in data.decode().splitlines()))

    def _run(self):
        try:
            deadline = time.monotonic()+25
            while not self.stop.is_set() and time.monotonic()<deadline:
                descriptor = -1
                try:
                    descriptor = os.open('invariant-draft-ready.json',os.O_RDONLY | os.O_NONBLOCK
                        | os.O_NOFOLLOW | os.O_CLOEXEC,dir_fd=self.tmp)
                    info = os.fstat(descriptor)
                    if not stat.S_ISREG(info.st_mode) or info.st_size>8192:
                        raise RuntimeError('The draft test readiness record is not bounded regular data.')
                    data = os.read(descriptor,8193)
                    if len(data)>8192:
                        raise RuntimeError('The draft test readiness record grew beyond its bound.')
                    value = json.loads(data,object_pairs_hook=self.unique,parse_constant=self.constant)
                    if value != self.expected or type(value.get('v')) is not int:
                        raise RuntimeError('The draft test readiness record did not match its acknowledged contents.')
                    self.ready = True
                    if self.expected['mode']=='kill':
                        signal.pidfd_send_signal(self.pidfd,signal.SIGKILL)
                        self.signal_sent = True
                    return
                except FileNotFoundError:
                    if select.select([self.pidfd],[],[],0)[0]:
                        raise RuntimeError('The test frontend exited before confirming draft recovery.')
                finally:
                    if descriptor>=0:
                        os.close(descriptor)
                self.stop.wait(.01)
            if not self.stop.is_set():
                raise RuntimeError('The test frontend did not confirm its draft before the deadline.')
        except BaseException as error:
            self.error = f'{type(error).__name__}: {error}'

    def close(self):
        self.stop.set()
        if hasattr(self,'thread'):
            self.thread.join(2)
            if self.thread.is_alive():
                raise RuntimeError('The bounded draft test observer did not stop.')
        for name in ('events','tmp','pidfd'):
            descriptor = getattr(self,name)
            setattr(self,name,-1)
            if descriptor>=0:
                os.close(descriptor)


def exercise_draft_termination(*, wayland=None, capture=False, directory=None):
    from ivproject import create_project
    from managed_launch import run_terminal
    from programming_check import draft_crash_source
    from project_worker_host import ProjectWorker
    from project_store import ProjectStoreError, RECOVERY
    from isolation_scope import populated
    records, homes, held = [], [], []
    frame = None
    with ExitStack() as cleanup:
        if directory is None:
            base = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix='invariant-draft-crash-')))
        else:
            base = Path(directory)
            base.mkdir(mode=0o700,exist_ok=False)
        project = base/'project'
        source = create_project(project,'high').source
        original = source.read_bytes()
        outside = base/'outside.txt'
        outside.write_bytes(b'outside selected draft project')
        exports = base/'exports'
        exports.mkdir(mode=0o700)
        root_fd = os.open(project,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
        export_fd = os.open(exports,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
        cleanup.callback(os.close,root_fd)
        cleanup.callback(os.close,export_fd)
        originals = {}

        def observe(peer,_process):
            args = (peer.proc/'cmdline').read_bytes().split(b'\0')
            workspace = Path(os.fsdecode(args[args.index(b'--directory')+1]))
            private = peer.proc/'root'
            copied = private/workspace.relative_to('/')/source.relative_to(project)
            if copied.read_bytes()!=original or (private/workspace.relative_to('/')/RECOVERY).exists():
                raise RuntimeError('A fresh instance imported unsaved draft data into its working copy.')
            home = private/workspace.parent.relative_to('/')/'home'
            if (home/'.previous-draft-instance').exists():
                raise RuntimeError('A fresh instance imported an earlier private cache.')
            descriptor = os.open(home,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
            held.append(descriptor)
            cleanup.callback(os.close,descriptor)
            homes.append(os.fstat(descriptor).st_dev)
            marker = os.open('.previous-draft-instance',os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
                             0o600,dir_fd=descriptor)
            os.close(marker)

        for mode in ('kill','oom'):
            expected = draft_crash_source(mode).encode('utf-8')
            digest = hashlib.sha256(expected).hexdigest()
            watches = []
            def started(peer,process):
                observe(peer,process)
                watches.append(TerminationWatch(peer,mode,digest))
            try:
                result = run_terminal(smoke=True,wayland=wayland,project=project,editable=True,
                    draft_test=mode,on_started=started,smoke_capture=capture and mode=='kill')
                if len(watches)!=1:
                    raise RuntimeError('The real draft test observer did not start.')
                watch = watches[0]
                watch.thread.join(2)
                if watch.thread.is_alive() or watch.error or not watch.ready:
                    raise RuntimeError('Draft readiness failed: '+str(watch.error))
                events = watch.memory_events()
                oom_delta = events.get('oom_group_kill',0)-watch.before.get('oom_group_kill',0)
                if ((mode=='kill' and (not watch.signal_sent or oom_delta!=0))
                        or (mode=='oom' and (watch.signal_sent or oom_delta<=0))):
                    raise RuntimeError('The actual kernel termination did not match the requested draft check.')
            finally:
                for watch in watches:
                    watch.close()
            proof = result.evidence
            if (result.returncode==0 or not proof['scope_empty_after_exit']
                    or not proof['project'].get('worker_scope_empty_after_exit')
                    or proof['project']['durable_saves']!=0 or proof['project']['durable_drafts']!=1
                    or source.read_bytes()!=original
                    or b'Unsaved draft recovery receipt confirmed before '+mode.encode()+b'.' not in result.stdout):
                raise RuntimeError('The actual terminating app did not preserve a separately acknowledged draft: '
                    +json.dumps({'mode':mode,'returncode':result.returncode,
                        'stdout':result.stdout.decode(errors='replace')[-3000:],
                        'stderr':result.stderr.decode(errors='replace')[-3000:],'project':proof['project']}))
            if capture and mode=='kill':
                frame = proof['editor_frame']
            with ProjectWorker(root_fd,purpose='recovery') as reader:
                rows = reader.recovery_page()['items']
                candidates = [row for row in rows if row['kind']=='draft' and row['key'] not in originals]
                if len(candidates)!=1:
                    raise RuntimeError('The terminated app did not leave exactly one new recoverable draft slot.')
                row = candidates[0]
                with reader.recovery_preview(row['key'],draft=True) as preview:
                    if preview.sha256!=digest or os.pread(preview.descriptor,len(expected)+1,0)!=expected:
                        raise RuntimeError('The recovered draft differs from the acknowledged unsaved text.')
                    with ProjectWorker(export_fd,purpose='export',editable=True) as writer:
                        writer.export_copy(mode+'.iv',preview)
                        try:
                            writer.export_copy(mode+'.iv',preview)
                        except ProjectStoreError:
                            pass
                        else:
                            raise RuntimeError('Draft export replaced an existing destination.')
                        writer_group = writer.lease.group
                reader_group = reader.lease.group
            if populated(reader_group) or populated(writer_group):
                raise RuntimeError('A draft recovery worker survived its owned scope.')
            originals[row['key']] = expected
            if any((project/RECOVERY/('draft-'+key)).read_bytes()!=data for key,data in originals.items()):
                raise RuntimeError('A new launch overwrote an older launch draft.')
            if (exports/(mode+'.iv')).read_bytes()!=expected:
                raise RuntimeError('The actual exported draft did not match the sealed preview.')
            records.append({'mode':mode,'returncode':result.returncode,'ready':True,
                'pidfd_sigkill':watch.signal_sent,'oom_group_kill_delta':oom_delta,
                'draft_sha256':digest,'key':row['key'],'durable_drafts':1,'durable_saves':0,
                'source_preserved':True,'export_exact':True,'existing_destination_preserved':True,
                'scope_empty_after_exit':True,'worker_scopes_empty':True,
                'native_wayland':proof['profile']['native_wayland']})
        reopened = run_terminal(smoke=True,wayland=wayland,project=project,editable=True,on_started=observe)
        if (reopened.returncode!=0 or len(set(homes))!=3 or source.read_bytes()!=original
                or outside.read_bytes()!=b'outside selected draft project'
                or reopened.evidence['project']['durable_saves']!=0
                or reopened.evidence['project']['durable_drafts']!=0
                or not reopened.evidence['scope_empty_after_exit']
                or not reopened.evidence['project'].get('worker_scope_empty_after_exit')):
            raise RuntimeError('The fresh post-crash app did not retain source and independent private state.')
        return {'passed':True,'terminations':records,'fresh_instance':True,'outside_preserved':True,
                'private_home_filesystems':homes,'source_sha256':hashlib.sha256(original).hexdigest(),
                'project':str(project),'editor_frame':frame,
                'fixture':{'project':str(project),'key':records[0]['key'],'mode':'kill','source_sha256':hashlib.sha256(original).hexdigest()}}


def exercise_draft_recovery_window(application,fixture):
    """Show and export an actual acknowledged draft left by the killed app."""
    from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, Qt
    from programming_check import draft_crash_source
    from recovery import RecoveryWindow
    from project_store import RECOVERY
    project = Path(fixture['project'])
    expected = draft_crash_source(fixture['mode']).encode('utf-8')
    source = project/'main.iv'
    window = RecoveryWindow(project)
    window.show()
    def wait(condition):
        deadline = time.monotonic()+20
        while not condition() and time.monotonic()<deadline:
            application.processEvents()
            time.sleep(.01)
        if not condition():
            raise RuntimeError('Draft recovery window did not finish: '+window.status.text())
    try:
        wait(lambda: not window.busy and window.windowHandle() is not None and window.windowHandle().isExposed())
        chosen = None
        for index in range(window.candidates.count()):
            item = window.candidates.item(index)
            row = item.data(Qt.ItemDataRole.UserRole)
            if row['kind']=='draft' and row['key']==fixture['key']:
                chosen = item
        if chosen is None or 'Unsaved draft' not in chosen.text():
            raise RuntimeError('The actual crashed-app draft was not labeled as an unsaved draft.')
        window.candidates.setCurrentItem(chosen)
        wait(lambda: not window.busy)
        if window.preview.toPlainText().encode()!=expected or not window.save.isEnabled():
            raise RuntimeError('The actual crashed-app draft did not preview its acknowledged bytes.')
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not window.grab().save(buffer,'PNG'):
            raise RuntimeError('The actual draft recovery window could not be captured.')
        png = bytes(buffer.data())
        destination = project.parent/'native-recovered-draft.iv'
        window.save_to(destination)
        wait(lambda: not window.busy)
        exact = destination.read_bytes()==expected and window.status.text().startswith('Saved native-recovered-draft.iv.')
        window.save_to(destination)
        wait(lambda: not window.busy)
        existing = 'not confirmed' in window.status.text() and destination.read_bytes()==expected
        originals = (hashlib.sha256(source.read_bytes()).hexdigest()==fixture['source_sha256']
            and (project/RECOVERY/('draft-'+fixture['key'])).read_bytes()==expected)
    finally:
        window.close()
        wait(lambda: not window.io.isRunning())
        application.processEvents()
        cleanup_complete=window.io.cleanup_complete
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    return {'checks':{'draft_recovery_native_wayland':application.platformName()=='wayland',
        'draft_recovery_saved_preview':exact,'draft_recovery_existing_preserved':existing,
        'draft_recovery_originals_preserved':originals,'draft_recovery_scopes_empty':cleanup_complete},
        'frame':{'sha256':hashlib.sha256(png).hexdigest(),'png_base64':base64.b64encode(png).decode('ascii')}}
