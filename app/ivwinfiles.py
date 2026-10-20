"""Windows directory-relative file operations; no child pathname re-resolution."""
import ctypes
from ctypes import wintypes as w
from functools import lru_cache
import stat
from types import SimpleNamespace


@lru_cache(maxsize=1)
def api():
    class Information(ctypes.Structure):
        _fields_=[('attributes',w.DWORD),('created',w.FILETIME),('accessed',w.FILETIME),
            ('written',w.FILETIME),('volume',w.DWORD),('size_high',w.DWORD),('size_low',w.DWORD),
            ('links',w.DWORD),('index_high',w.DWORD),('index_low',w.DWORD)]
    class String(ctypes.Structure):
        _fields_=[('length',w.USHORT),('maximum',w.USHORT),('buffer',ctypes.c_void_p)]
    class Attributes(ctypes.Structure):
        _fields_=[('length',w.ULONG),('root',w.HANDLE),('name',ctypes.POINTER(String)),
            ('flags',w.ULONG),('security',ctypes.c_void_p),('quality',ctypes.c_void_p)]
    class Status(ctypes.Structure):
        _fields_=[('status',ctypes.c_void_p),('information',ctypes.c_size_t)]
    class Rename(ctypes.Structure):
        _fields_=[('replace',w.BYTE),('root',w.HANDLE),('length',w.ULONG),('name',w.WCHAR*1)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
    kernel.CreateFileW.restype=w.HANDLE
    kernel.GetFileInformationByHandle.argtypes=[w.HANDLE,ctypes.POINTER(Information)]
    kernel.GetFileInformationByHandle.restype=w.BOOL
    kernel.GetFileType.argtypes=[w.HANDLE];kernel.GetFileType.restype=w.DWORD
    kernel.CloseHandle.argtypes=[w.HANDLE];kernel.CloseHandle.restype=w.BOOL
    nt=ctypes.WinDLL('ntdll')
    nt.NtCreateFile.argtypes=[ctypes.POINTER(w.HANDLE),w.DWORD,ctypes.POINTER(Attributes),
        ctypes.POINTER(Status),ctypes.c_void_p,w.ULONG,w.ULONG,w.ULONG,w.ULONG,ctypes.c_void_p,w.ULONG]
    nt.NtCreateFile.restype=ctypes.c_long
    nt.NtSetInformationFile.argtypes=[w.HANDLE,ctypes.POINTER(Status),ctypes.c_void_p,w.ULONG,w.ULONG]
    nt.NtSetInformationFile.restype=ctypes.c_long
    nt.RtlNtStatusToDosError.argtypes=[ctypes.c_long];nt.RtlNtStatusToDosError.restype=w.ULONG
    return SimpleNamespace(kernel=kernel,nt=nt,Information=Information,String=String,
        Attributes=Attributes,Status=Status,Rename=Rename)


def checked(status):
    if status<0:raise ctypes.WinError(api().nt.RtlNtStatusToDosError(status))


def close(handle):
    if not api().kernel.CloseHandle(handle):raise ctypes.WinError(ctypes.get_last_error())


def info(handle):
    system=api();record=system.Information()
    if not system.kernel.GetFileInformationByHandle(handle,ctypes.byref(record)):
        raise ctypes.WinError(ctypes.get_last_error())
    if system.kernel.GetFileType(handle)!=1:raise OSError('Project paths require a disk file or directory.')
    return SimpleNamespace(st_dev=record.volume,st_ino=(record.index_high<<32)|record.index_low,
        st_mode=stat.S_IFDIR if record.attributes & 0x10 else stat.S_IFREG,
        st_file_attributes=record.attributes)


def anchor(path):
    # Only the volume/share anchor is opened by pathname. Every descendant
    # lookup and publication uses a captured parent handle and one component.
    handle=api().kernel.CreateFileW(path,0x100081,3,None,3,0x02200000,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    return handle


def child(parent,name,directory=False,create=False,write=False,query=False):
    if not name or name in ('.','..') or any(char in name for char in '/\\:\x00'):
        raise OSError('Windows project operations require one ordinary filename component.')
    encoded=name.encode('utf-16-le')
    if len(encoded)>65532:raise OSError('Project filename is too long.')
    system=api();buffer=ctypes.create_string_buffer(encoded+b'\0\0')
    text=system.String(len(encoded),len(encoded)+2,ctypes.cast(buffer,ctypes.c_void_p))
    attributes=system.Attributes(ctypes.sizeof(system.Attributes),parent,ctypes.pointer(text),0x40,None,None)
    status=system.Status();handle=w.HANDLE()
    # SYNCHRONIZE plus only the data/attribute rights needed by this operation;
    # new output also needs DELETE for handle-relative rename and cleanup.
    access=0x100081 if directory else 0x100080 if query else 0x110082 if write else 0x100081
    disposition=(3 if directory else 2) if create else 1
    checked(system.nt.NtCreateFile(ctypes.byref(handle),access,ctypes.byref(attributes),ctypes.byref(status),
        None,0x10 if directory else 0x80,3 if directory else 7,disposition,
        0x200020 | (1 if directory else 0x40),None,0))
    return handle.value


def rename(handle,parent,name):
    system=api();encoded=name.encode('utf-16-le')
    length=system.Rename.name.offset+len(encoded)
    buffer=ctypes.create_string_buffer(max(length,ctypes.sizeof(system.Rename)))
    record=system.Rename.from_buffer(buffer)
    record.replace=1;record.root=parent;record.length=len(encoded)
    ctypes.memmove(ctypes.addressof(buffer)+system.Rename.name.offset,encoded,len(encoded))
    status=system.Status()
    checked(system.nt.NtSetInformationFile(handle,ctypes.byref(status),buffer,length,10))


def discard(handle):
    status=api().Status();deleted=w.BYTE(1)
    checked(api().nt.NtSetInformationFile(handle,ctypes.byref(status),ctypes.byref(deleted),1,13))
