"""Actual installed recovery window, preview/export and native frame proof."""
import base64
import hashlib
import os
from pathlib import Path
import secrets
import time


def exercise_recovery_desktop(application, directory):
    from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice
    from project_store import ProjectStore, RECOVERY
    from recovery import RecoveryWindow
    directory = Path(directory)
    directory.mkdir(mode=0o700)
    source = directory/'main.iv'
    source.write_bytes(b'print(41);\n')
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        with ProjectStore.from_directory_fd(descriptor, writable=True) as store:
            revision = store.read_file('main.iv').revision
            key = store.save_file('main.iv', b'print(42);\n', revision, secrets.token_hex(32)).recovery_id
    finally:
        os.close(descriptor)
    window = RecoveryWindow(directory)
    window.show()

    def wait(condition):
        deadline = time.monotonic()+20
        while not condition() and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(.01)
        if not condition():
            raise RuntimeError('Recovery desktop did not finish: '+window.status.text())

    try:
        wait(lambda: not window.busy and window.windowHandle() is not None and window.windowHandle().isExposed())
        if window.candidates.count() != 1:
            raise RuntimeError('The actual retained version was not listed.')
        window.candidates.setCurrentRow(0)
        wait(lambda: not window.busy)
        if window.preview.toPlainText() != 'print(41);\n' or not window.save.isEnabled():
            raise RuntimeError('The recovery preview did not show the displaced file.')
        application.processEvents()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not window.grab().save(buffer, 'PNG'):
            raise RuntimeError('The actual recovery window could not be captured.')
        png = bytes(buffer.data())
        retained = directory/RECOVERY/('version-'+key)
        retained.write_bytes(b'changed after preview')
        destination = directory/'recovered.iv'
        window.save_to(destination)
        wait(lambda: not window.busy)
        confirmed = window.status.text().startswith('Saved recovered.iv.')
        exact = destination.read_bytes() == b'print(41);\n'
        window.save_to(destination)
        wait(lambda: not window.busy)
        existing = 'not confirmed' in window.status.text() and destination.read_bytes() == b'print(41);\n'
        originals = source.read_bytes() == b'print(42);\n' and retained.read_bytes() == b'changed after preview'
        resource_proofs = dict(window.io.resource_proofs)
        shared_budget = (set(resource_proofs) == {'reader', 'export'}
            and all(row.get('verified') is True
                    and Path(row['worker_scope']).parent.as_posix() == row['group']
                    for row in resource_proofs.values())
            and resource_proofs['reader']['group'] == resource_proofs['export']['group'])
    finally:
        window.close()
        wait(lambda: not window.io.isRunning())
        application.processEvents()
        cleanup_complete=window.io.cleanup_complete
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    return {'checks': {'recovery_native_wayland': application.platformName() == 'wayland',
        'recovery_saved_preview': confirmed and exact, 'recovery_existing_preserved': existing,
        'recovery_originals_preserved': originals, 'recovery_scopes_empty': cleanup_complete,
        'recovery_shared_budget': shared_budget}, 'resources': resource_proofs,
        'frame': {'sha256': hashlib.sha256(png).hexdigest(), 'png_base64': base64.b64encode(png).decode('ascii')}}
