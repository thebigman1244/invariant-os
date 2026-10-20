"""Actual private D-Bus lease ownership, refusal and disconnect cleanup.

The isolated service models ScreenSaver protocol/lifetime behavior; actual KDE
and native Wayland acceptance remain separate VM gates.
"""
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
HAVE_DBUS = (platform.system() == 'Linux' and shutil.which('dbus-run-session')
             and importlib.util.find_spec('dbus') is not None and importlib.util.find_spec('gi') is not None)

SERVER = r'''
import sys
sys.path.insert(0,'/usr/lib/python3/dist-packages')
import dbus,dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
DBusGMainLoop(set_as_default=True)
bus=dbus.SessionBus()
name=dbus.service.BusName('org.freedesktop.ScreenSaver',bus=bus)
class Screen(dbus.service.Object):
    def __init__(self):
        super().__init__(bus,'/ScreenSaver')
        self.cookies={};self.next_cookie=1;self.active=False;self.reject_release=False
    @dbus.service.method('org.freedesktop.ScreenSaver',in_signature='',out_signature='b')
    def GetActive(self):return self.active
    @dbus.service.method('org.freedesktop.ScreenSaver',in_signature='ss',out_signature='u',sender_keyword='sender')
    def Inhibit(self,application,reason,sender=None):
        assert application and reason
        cookie=self.next_cookie;self.next_cookie+=1;self.cookies[cookie]=sender
        return dbus.UInt32(cookie)
    @dbus.service.method('org.freedesktop.ScreenSaver',in_signature='u',out_signature='')
    def UnInhibit(self,cookie):
        if self.reject_release:raise dbus.exceptions.DBusException('controlled release failure')
        self.cookies.pop(int(cookie))
    @dbus.service.method('org.invariant.Test',in_signature='',out_signature='u')
    def Count(self):return len(self.cookies)
    @dbus.service.method('org.invariant.Test',in_signature='b',out_signature='')
    def SetActive(self,value):self.active=bool(value)
    @dbus.service.method('org.invariant.Test',in_signature='b',out_signature='')
    def RejectRelease(self,value):self.reject_release=bool(value)
screen=Screen()
def disconnected(name,old,new):
    if old and not new:
        screen.cookies={key:owner for key,owner in screen.cookies.items() if owner!=str(name)}
bus.add_signal_receiver(disconnected,signal_name='NameOwnerChanged',dbus_interface='org.freedesktop.DBus')
print('READY',flush=True)
GLib.MainLoop().run()
'''

CLIENT = r'''
import json,os,select,subprocess,sys,time
sys.path.insert(0,'/usr/lib/python3/dist-packages')
sys.path.insert(0,sys.argv[1])
import dbus
from native_desktop_lease import NativeDisplayLease
mode=sys.argv[2];server_code=sys.argv[3]
server=subprocess.Popen([sys.executable,'-I','-c',server_code],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
def rpc(method,signature='',args=()):
    return probe.call_blocking('org.freedesktop.ScreenSaver','/ScreenSaver','org.invariant.Test',method,signature,args,timeout=3)
def wait_empty():
    deadline=time.monotonic()+3
    while int(rpc('Count')) and time.monotonic()<deadline:time.sleep(.01)
    assert int(rpc('Count'))==0,'The dedicated client connection left an inhibitor behind.'
lease=child=None
try:
    assert select.select([server.stdout],[],[],5)[0] and server.stdout.readline().strip()=='READY'
    address=os.environ['DBUS_SESSION_BUS_ADDRESS']
    probe=dbus.bus.BusConnection(address)
    if mode=='client-death':
        code="import sys,time;sys.path.insert(0,'/usr/lib/python3/dist-packages');sys.path.insert(0,sys.argv[1]);from native_desktop_lease import NativeDisplayLease;lease=NativeDisplayLease(sys.argv[2]).acquire();print('HELD',flush=True);time.sleep(30)"
        child=subprocess.Popen([sys.executable,'-I','-c',code,sys.argv[1],address],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        assert select.select([child.stdout],[],[],5)[0] and child.stdout.readline().strip()=='HELD'
        assert int(rpc('Count'))==1
        child.kill();child.wait(timeout=3);wait_empty()
    else:
        lease=NativeDisplayLease(address)
        if mode=='locked':
            rpc('SetActive','b',(True,))
            try:lease.acquire()
            except RuntimeError:pass
            else:raise RuntimeError('An already locked test display was accepted.')
            wait_empty();assert lease.evidence()['connection_closed']
            assert bool(probe.call_blocking('org.freedesktop.ScreenSaver','/ScreenSaver',
                'org.freedesktop.ScreenSaver','GetActive','',(),timeout=3))
        else:
            lease.acquire();lease.verify();assert int(rpc('Count'))==1
            assert lease.evidence()['held'] and not lease.evidence()['lock_settings_changed']
            if mode=='release-error':
                rpc('RejectRelease','b',(True,))
                try:lease.close()
                except RuntimeError:pass
                else:raise RuntimeError('A failed release was reported as acknowledged.')
                assert not lease.evidence()['released']
            else:
                lease.close();lease.close();assert lease.evidence()['released']
            wait_empty();assert lease.evidence()['connection_closed'] and not lease.evidence()['held']
    probe.close()
    print(json.dumps({'mode':mode,'passed':True,'owned_connection_cleanup':True}))
finally:
    if lease is not None:lease.close()
    if child is not None:
        if child.poll() is None:child.kill()
        child.wait(timeout=3)
        child.stdout.close();child.stderr.close()
    server.terminate();server.wait(timeout=3)
    server.stdout.close();server.stderr.close()
'''


@unittest.skipUnless(HAVE_DBUS, 'Linux private D-Bus daemon, python3-dbus and python3-gi required')
class NativeDesktopLeaseTests(unittest.TestCase):
    def exercise(self, mode):
        result = subprocess.run(['dbus-run-session', '--', sys.executable, '-I', '-c', CLIENT,
            str(ROOT/'tests'), mode, SERVER], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report, {'mode':mode, 'passed':True, 'owned_connection_cleanup':True})

    def test_real_private_bus_normal_release_and_repeat_close(self):
        self.exercise('normal')

    def test_already_locked_display_is_refused_without_unlocking(self):
        self.exercise('locked')

    def test_release_error_still_closes_the_owned_connection(self):
        self.exercise('release-error')

    def test_client_death_removes_its_inhibitor(self):
        self.exercise('client-death')
