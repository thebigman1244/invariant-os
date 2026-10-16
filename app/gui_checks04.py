"""Offscreen controls checks. Invoked only by explicit --smoke-test builds."""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from activity import Sampler
from controlspane import ProbeJob


def exercise_controls(window, temporary: Path) -> None:
    software = window.software_pane
    software.loaded({'rows':[{'id':'sample.desktop','name':'Example App','description':'sample description','kind':'Desktop launcher'}], 'partial':False, 'errors':0})
    assert software.table.rowCount() == 1
    software.filter.setText('not-present')
    assert software.table.rowCount() == 0
    software.filter.clear()
    assert software.table.rowCount() == 1
    updates = window.updates_pane
    updates.loaded({'rows':[], 'read_at':'fixture-only', 'count':0, 'partial':False, 'broken_count':0, 'dpkg_interrupted':False})
    assert 'no online check performed' in updates.status.text()
    assert 'Check online' in updates.status.text()
    permissions = window.permissions_pane
    permissions.loaded({'rows':[], 'remotes':[], 'errors':[], 'scope_note':'Fixture only.'})
    assert permissions.table.rowCount() == 0
    manager = window.startup_pane.manager
    target = manager.own('smoke.desktop')
    target.parent.mkdir(parents=True, exist_ok=True)
    original = b'[Desktop Entry]\nType=Application\nName=Smoke fixture\nExec=/usr/bin/true\n'
    target.write_bytes(original)
    window.startup_pane.refresh()
    assert window.startup_pane.table.rowCount() == 1
    entry = manager.scan()['rows'][0]
    manager.modify(entry['filename'],hidden=True,expected_hash=entry['fingerprint'])
    assert manager.scan()['rows'][0]['hidden']
    manager.undo()
    assert target.read_bytes() == original
    window.activity_pane.display(Sampler().sample(temporary))
    for name in ('software','startup','updates','activity','permissions','notes','overview'):
        window.jump(name)
        QApplication.processEvents()
    assert not window.activity_pane.clock.isActive()
    # First entry reads local inventories; revisits keep the result.
    panes = (software, updates, permissions)
    initial_jobs = [pane.job for pane in panes]
    assert all(job is not None for job in initial_jobs)
    for name in ('software', 'updates', 'permissions', 'overview'):
        window.jump(name)
        QApplication.processEvents()
    assert [pane.job for pane in panes] == initial_jobs
    # Real QProcess round trips against local metadata, not just pure/mocked calls.
    # These do not install anything, contact repositories, or launch desktop apps.
    for name in ('apps','updates'):
        loop = QEventLoop()
        deadline = QTimer(); deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        results=[]
        job=ProbeJob(name,window)
        def received(data):
            results.append(data)
            loop.quit()
        job.result.connect(received)
        job.start(); deadline.start(40000)
        if not results:
            loop.exec()
        deadline.stop();job.close();job.deleteLater()
        assert results and results[0]['status']=='ok', f'Local {name} metadata probe failed: {results}'
    print('PASS: 0.4 controls widgets, temporary startup undo and real local metadata subprocesses.')
