"""Owned test-display inhibition; never change the installed lock configuration.

KScreenLocker's ScreenSaver interface removes a client's inhibitors when its
unique bus connection disappears. Use a dedicated connection, not a shared
SessionBus singleton, so cleanup remains tied to this test process.
"""
import os

SERVICE = 'org.freedesktop.ScreenSaver'
PATH = '/ScreenSaver'


class NativeDisplayLease:
    def __init__(self, address):
        if not isinstance(address, str) or not address.startswith('unix:'):
            raise ValueError('Native display validation requires a local session bus.')
        self.address = address
        self.bus = None
        self.owner = self.connection = None
        self.cookie = None
        self.held = self.released = self.closed = False

    def _owner(self):
        return str(self.bus.call_blocking('org.freedesktop.DBus', '/org/freedesktop/DBus',
            'org.freedesktop.DBus', 'GetNameOwner', 's', (SERVICE,), timeout=5))

    def _call(self, method, signature='', arguments=()):
        return self.bus.call_blocking(self.owner, PATH, SERVICE, method, signature, arguments, timeout=5)

    def acquire(self):
        import dbus
        if self.bus is not None or self.closed:
            raise RuntimeError('This native display lease has already been used.')
        try:
            self.bus = dbus.bus.BusConnection(self.address)
            self.connection = str(self.bus.get_unique_name())
            self.owner = self._owner()
            uid = self.bus.call_blocking('org.freedesktop.DBus', '/org/freedesktop/DBus',
                'org.freedesktop.DBus', 'GetConnectionUnixUser', 's', (self.owner,), timeout=5)
            if int(uid) != os.getuid() or bool(self._call('GetActive')):
                raise RuntimeError('The native test display is locked or belongs to another account.')
            reply = self._call('Inhibit', 'ss', ('Invariant native VM validation', 'Keep the disposable test desktop visible during validation'))
            if not isinstance(reply, dbus.UInt32):
                raise RuntimeError('The native test display did not acknowledge its inhibitor.')
            self.cookie = reply
            self.held = True
            self.verify()
        except Exception as error:
            try:
                self.close()
            finally:
                raise RuntimeError('Could not acquire the native test display lease: '+str(error)) from error
        return self

    def verify(self):
        try:
            if (not self.held or self.closed or not self.bus.get_is_connected()
                    or self._owner() != self.owner or bool(self._call('GetActive'))):
                raise RuntimeError('The native test display lease is no longer active.')
        except Exception as error:
            raise RuntimeError('Could not confirm the native test display lease: '+str(error)) from error

    def close(self):
        if self.closed:
            return
        try:
            if self.cookie is not None:
                if self._owner() != self.owner:
                    raise RuntimeError('The native screen-lock service changed before release.')
                self._call('UnInhibit', 'u', (self.cookie,))
            self.released = True
        except Exception as error:
            raise RuntimeError('Could not acknowledge native display lease release: '+str(error)) from error
        finally:
            if self.bus is not None:
                self.bus.close()
            self.closed = True
            self.held = False

    def evidence(self):
        disconnected = self.closed and (self.bus is None or not self.bus.get_is_connected())
        return {'held':self.held, 'released':self.released, 'connection_closed':disconnected,
            'connection_name':self.connection, 'service_owner':self.owner,
            'cookie':int(self.cookie) if self.cookie is not None else None,
            'lock_settings_changed':False}
