"""Actual bounded/coalesced draft storage and recovery races on Linux."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import secrets
import select
import shutil
import signal
import socket
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app'))
if sys.platform == 'linux':
    import project_store
    from project_store import DraftStore, ProjectStore, ProjectLimits, ProjectStoreError, ProjectConflict


@unittest.skipUnless(sys.platform == 'linux' and hasattr(os,'getuid') and os.getuid() != 0,
                     'ordinary Linux user and real POSIX filesystem required')
class DraftStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_worker_policy import use_local_worker_policy
        use_local_worker_policy(cls)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root/'main.iv').write_bytes(b'original project\n')
        self.store = self.enterContext(ProjectStore(self.root,writable=True))
        self.drafts = DraftStore(self.store,secrets.token_hex(32))
        self.recovery = self.root/'.invariant-recovery'

    def save(self, data=b'unsaved text\n', *, name='main.iv', sequence=1, identity=None, drafts=None):
        return (drafts or self.drafts).save(name,data,sequence,identity or secrets.token_hex(32),hashlib.sha256(data).hexdigest())

    def test_hundreds_of_updates_coalesce_and_survive_new_store_without_changing_the_project(self):
        identities = set()
        for sequence in range(1,151):
            receipt = self.save(str(sequence).encode(),sequence=sequence)
            identities.add(receipt.key)
            self.assertEqual(len(list(self.recovery.iterdir())),3)
            self.assertEqual(len(self.drafts.slots),1)
        self.assertEqual(len(identities),1)
        self.assertEqual((self.root/'main.iv').read_bytes(),b'original project\n')
        old = self.recovery/('draft-'+receipt.key)
        self.assertEqual(old.read_bytes(),b'150')
        self.assertEqual(stat.S_IMODE(old.stat().st_mode),0o600)
        with ProjectStore(self.root,writable=True) as reopened:
            fresh = DraftStore(reopened,secrets.token_hex(32))
            new = self.save(b'new launch',drafts=fresh)
            self.assertNotEqual(new.key,receipt.key)
            self.assertEqual(old.read_bytes(),b'150')
            self.assertEqual((self.recovery/('draft-'+new.key)).read_bytes(),b'new launch')

    def test_exact_last_replay_is_idempotent_and_older_or_changed_sequences_are_refused(self):
        identity = secrets.token_hex(32)
        first = self.save(identity=identity)
        self.assertEqual(first,self.save(identity=identity))
        self.save(b'newest',sequence=2)
        for sequence,data in ((1,b'older'),(2,b'changed'),(0,b'invalid'),(True,b'invalid')):
            with self.assertRaises(ProjectStoreError):
                self.save(data,sequence=sequence)
        self.assertEqual((self.recovery/('draft-'+first.key)).read_bytes(),b'newest')

    def test_namespace_paths_hashes_readonly_and_text_limits_cannot_change_source_authority(self):
        for name in ('../outside','/absolute','.invariant-recovery/file','a/../../outside'):
            with self.assertRaises(ProjectStoreError):
                self.save(name=name)
        with self.assertRaises(ProjectStoreError):
            self.save(b'x'*(2*1024*1024+1))
        with self.assertRaises(ProjectStoreError):
            self.drafts.save('main.iv',b'bytes',1,secrets.token_hex(32),'0'*64)
        with ProjectStore(self.root) as readonly:
            with self.assertRaises(ProjectStoreError):
                self.save(drafts=DraftStore(readonly,secrets.token_hex(32)))
        self.assertEqual(list(self.recovery.iterdir()),[self.recovery/'.gitignore'])
        self.assertEqual((self.root/'main.iv').read_bytes(),b'original project\n')

    def test_slot_and_session_byte_limits_bound_live_receipts_and_do_not_prune_old_candidates(self):
        with patch('project_store.DRAFT_SESSION_FILES',2), patch('project_store.DRAFT_SESSION_BYTES',10):
            first = self.save(b'12345',name='first')
            second = self.save(b'12345',name='second')
            with self.assertRaises(ProjectStoreError):
                self.save(b'x',name='third')
            with self.assertRaises(ProjectStoreError):
                self.save(b'123456',name='first',sequence=2)
            self.save(b'x',name='first',sequence=2)
            self.assertEqual(self.drafts.bytes,6)
            self.assertEqual((self.recovery/('draft-'+second.key)).read_bytes(),b'12345')
            self.assertEqual(len(self.drafts.slots),2)

    def test_recovery_quota_is_checked_before_publication_and_existing_draft_is_retained(self):
        first = self.save()
        self.store.limits = replace(self.store.limits,recovery_entries=4)
        with self.assertRaises(ProjectStoreError):
            self.save(b'new version',sequence=2)
        self.assertEqual((self.recovery/('draft-'+first.key)).read_bytes(),b'unsaved text\n')
        self.assertEqual(len(list(self.recovery.iterdir())),3)

    def test_fifo_symlink_and_outside_replacement_are_refused_without_reading_or_deleting_them(self):
        for kind in ('fifo','link','regular'):
            drafts = DraftStore(self.store,secrets.token_hex(32))
            receipt = self.save(drafts=drafts)
            slot = self.recovery/('draft-'+receipt.key)
            slot.unlink()
            if kind == 'fifo': os.mkfifo(slot)
            elif kind == 'link': slot.symlink_to(self.root/'main.iv')
            else: slot.write_bytes(b'outside replacement')
            with self.assertRaises(ProjectStoreError):
                self.save(b'new draft',sequence=2,drafts=drafts)
            if kind == 'fifo': self.assertTrue(stat.S_ISFIFO(slot.lstat().st_mode))
            elif kind == 'link': self.assertTrue(slot.is_symlink())
            else: self.assertEqual(slot.read_bytes(),b'outside replacement')
            slot.unlink()

    def test_exchange_race_retains_the_actual_displaced_inode_and_blocks_automatic_retry(self):
        first = self.save()
        slot = self.recovery/('draft-'+first.key)
        real_exchange = project_store._exchange
        def race(*arguments):
            slot.unlink()
            slot.write_bytes(b'outside race')
            real_exchange(*arguments)
        with patch('project_store._exchange',side_effect=race):
            with self.assertRaises(ProjectConflict) as conflict:
                self.save(b'private second draft',sequence=2)
        self.assertEqual((self.recovery/('version-'+conflict.exception.recovery_id)).read_bytes(),b'outside race')
        self.assertEqual(slot.read_bytes(),b'private second draft')
        with self.assertRaises(ProjectStoreError):
            self.save(b'do not overwrite',sequence=3)
        self.assertEqual(slot.read_bytes(),b'private second draft')

    def test_write_and_postpublication_sync_failures_never_acknowledge_or_replace_the_project(self):
        with patch('project_store._write_all',side_effect=OSError('injected write failure')):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(list(self.recovery.iterdir()),[self.recovery/'.gitignore'])
        first = self.save()
        real_exchange, real_sync = project_store._exchange, os.fsync
        published = False
        def exchange(*args):
            nonlocal published
            real_exchange(*args)
            published = True
        def fail_sync(fd):
            if published and fd == self.store.recovery:
                raise OSError('injected published directory sync failure')
            return real_sync(fd)
        with patch('project_store._exchange',side_effect=exchange), patch('project_store.os.fsync',side_effect=fail_sync):
            with self.assertRaises(OSError):
                self.save(b'unconfirmed newer',sequence=2)
        self.assertEqual(self.drafts.slots['main.iv'].receipt,first)
        retained=[path.read_bytes() for path in self.recovery.glob('version-*')]
        self.assertIn(b'unsaved text\n',retained)
        self.assertEqual((self.recovery/('draft-'+first.key)).read_bytes(),b'unconfirmed newer')
        self.assertEqual((self.root/'main.iv').read_bytes(),b'original project\n')

    def test_actual_confined_worker_keeps_drafts_then_separate_reader_and_export_use_exact_sealed_bytes(self):
        from project_worker_host import ProjectWorker
        from project_channel import ProjectRequest
        from sandbox import memory_file, seal
        from isolation_scope import populated
        fixture = os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT') or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')
        if not fixture and os.environ.get('INVARIANT_REQUIRE_MANAGED_TESTS') != '1':
            self.skipTest('actual root-owned worker fixture required')
        workspace = self.enterContext(tempfile.TemporaryDirectory(dir='/dev/shm'))
        target = self.root/'copies'
        target.mkdir()
        fds = [os.open(path,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC) for path in (self.root,workspace,target)]
        self.addCleanup(lambda: [os.close(fd) for fd in fds])
        replacement = patch('project_worker_host.LIBRARY',Path(fixture)) if fixture else patch.dict(os.environ,{})
        with replacement:
            with ProjectWorker(*fds[:2],editable=True) as worker:
                worker.copy()
                for sequence,data in ((1,b'unsaved first'),(2,b'unsaved newest')):
                    fd = memory_file('draft-worker-check')
                    os.write(fd,data)
                    seal(fd)
                    with ProjectRequest('draft','main.iv',secrets.token_hex(32),size=len(data),descriptor=fd,
                                        sequence=sequence,sha256=hashlib.sha256(data).hexdigest()) as request:
                        receipt = worker.request(request)
                    self.assertTrue(receipt['ok'],receipt)
                    self.assertEqual(receipt['sequence'],sequence)
                group = worker.lease.group
            self.assertFalse(populated(group))
            with ProjectWorker(fds[0],purpose='recovery') as reader:
                row = next(row for row in reader.recovery_page()['items'] if row['kind']=='draft')
                self.assertEqual(row['key'],receipt['key'])
                with reader.recovery_preview(row['key'],draft=True) as preview:
                    (self.recovery/('draft-'+row['key'])).write_bytes(b'outside later mutation')
                    with ProjectWorker(fds[2],purpose='export',editable=True) as writer:
                        writer.export_copy('recovered.iv',preview)
                        with self.assertRaises(ProjectStoreError):
                            writer.export_copy('recovered.iv',preview)
                        writer_group = writer.lease.group
                reader_group = reader.lease.group
            self.assertFalse(populated(reader_group))
            self.assertFalse(populated(writer_group))
        self.assertEqual((target/'recovered.iv').read_bytes(),b'unsaved newest')
        self.assertEqual((self.root/'main.iv').read_bytes(),b'original project\n')

    def test_draft_and_version_with_the_same_key_use_separate_explicit_snapshot_roles(self):
        from recovery_io import RecoveryCatalog
        receipt = self.save(b'unsaved draft')
        (self.recovery/('version-'+receipt.key)).write_bytes(b'retained version')
        fd = os.open(self.root,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            with RecoveryCatalog(fd) as catalog:
                self.assertEqual({row['kind'] for row in catalog.page()['items']},{'file','draft'})
                with catalog.snapshot(receipt.key,draft=True) as draft, catalog.snapshot(receipt.key) as version:
                    self.assertEqual(os.pread(draft.descriptor,100,0),b'unsaved draft')
                    self.assertEqual(os.pread(version.descriptor,100,0),b'retained version')
        finally:
            os.close(fd)

    def _observe_real_frontend(self, *, malformed=False):
        from draft_flow import TerminationWatch
        from launch_peer import receive_peer
        from scope_lease import ScopeLease
        from isolation_scope import ScopeBudget, ScopeError, manager_environment
        if not shutil.which('bwrap'):
            self.skipTest('actual namespace backend required')
        try:
            manager_environment()
        except (OSError,ScopeError) as error:
            if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS')=='1':
                raise
            self.skipTest(str(error))
        endpoint=self.root/'observer-gate'
        token=secrets.token_hex(32)
        listener=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.addCleanup(listener.close)
        listener.bind(str(endpoint))
        listener.listen(1)
        listener.settimeout(3)
        code=r'''import ctypes,json,os,socket,sys,time
assert ctypes.CDLL(None).prctl(4,0,0,0,0)==0
connection=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
connection.connect(sys.argv[1])
connection.send(('IVG1 '+sys.argv[2]+'\n').encode())
assert connection.recv(1)==b'G'
path='/tmp/invariant-draft-ready.json'
if sys.argv[3]=='bad': os.mkfifo(path)
else:
    with open(path,'w') as stream: json.dump({'v':1,'mode':'kill','sha256':'a'*64},stream)
while True: time.sleep(.05)
'''
        private_endpoint='/tmp/invariant-observer-gate'
        lease=ScopeLease(['/usr/bin/bwrap','--ro-bind','/','/','--tmpfs','/tmp',
            '--ro-bind',str(endpoint),private_endpoint,
            '--unshare-user','--uid',str(os.getuid()),'--gid',str(os.getgid()),'--cap-drop','ALL',
            '--unshare-pid','--as-pid-1','--die-with-parent','--','/usr/bin/python3','-I','-c',
            code,private_endpoint,token,'bad' if malformed else 'valid'],(),ScopeBudget()).start()
        process=lease.process
        peer=watch=None
        try:
            try:
                connection,_=listener.accept()
            except TimeoutError:
                lease.close()
                output,error=lease.output
                if os.environ.get('INVARIANT_REQUIRE_SANDBOX_TESTS')=='1':
                    self.fail('Required namespace observer fixture failed: '+error.decode(errors='replace'))
                self.skipTest('namespace observer fixture unavailable: '+error.decode(errors='replace')[:200])
            with connection:
                peer=receive_peer(connection,token)
                watch=TerminationWatch(peer,'kill','a'*64)
                self.assertFalse(watch.ready)
                self.assertFalse(select.select([peer.descriptor],[],[],0)[0])
                connection.send(b'G')
                watch.thread.join(3)
                self.assertFalse(watch.thread.is_alive())
                if malformed:
                    self.assertIsNotNone(watch.error)
                    self.assertFalse(watch.signal_sent)
                    self.assertFalse(watch.ready)
                    self.assertFalse(select.select([peer.descriptor],[],[],0)[0])
                else:
                    self.assertIsNone(watch.error)
                    self.assertTrue(watch.ready)
                    self.assertTrue(watch.signal_sent)
                    self.assertTrue(select.select([peer.descriptor],[],[],2)[0])
        finally:
            if watch is not None:
                watch.close()
            if peer is not None:
                try:
                    signal.pidfd_send_signal(peer.descriptor,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                peer.close()
            lease.close()

    def test_observer_waits_for_exact_private_readiness_before_killing_only_its_pinned_frontend(self):
        self._observe_real_frontend()

    def test_observer_refuses_a_private_fifo_without_blocking_or_signaling_the_frontend(self):
        self._observe_real_frontend(malformed=True)
