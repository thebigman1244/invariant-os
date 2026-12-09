# Invariant volume format 1

The guest mounts a read-only root volume from the disposable secondary
Virtio block disk. The primary GPT/FAT32 UEFI image serves the bootloader.
Every volume sector is 512 bytes.

| Sector | Format |
| --- | --- |
| 0 | Eight bytes `INVFS001`, LE u32 version `1`, LE u32 entry count up to 8, LE u32 CRC32 of sector 1, then zero padding |
| 1 | Up to eight populated 64-byte entries, then zeroed unused entries |
| 2 onward | One data sector per file, containing 1–512 file bytes followed by padding |

An entry holds a 32-byte NUL-padded name, LE u64 sector index, LE u32 file
size, LE u32 CRC32 of the file bytes and 16 reserved zero bytes. Names use
non-space printable ASCII with slash and backslash excluded. The mount
operation checks duplicate names and sectors, extent bounds, canonical
padding, and metadata CRC. Reads check the data CRC before copying bytes.

Create and attach a root volume:

```sh
python3 tools/mkvolume.py build/root.img /path/to/hello.txt
python3 tools/run_qemu.py --volume build/root.img
```

The launcher makes a temporary copy of the supplied image and attaches it
read-only. The kernel grants only PID 1 access to the bootstrap root object for `hello.txt`.
Syscall 10 opens object 1 and returns an opaque file handle. Syscall 12
accepts a filename pointer in RDI and a length of 1–31 bytes in RSI.
The kernel validates the whole span against the task's read-only code page
or writable stack before copying the name. Only the bootstrap object is
published by the current policy.

Syscall 9 takes the handle in RDI and byte offset in RSI. Syscall 11 closes
the handle. All remaining handles owned by a task are released on exit. The driver
can write and flush sectors independently. The volume layer currently
supports directory lookup and reads.
