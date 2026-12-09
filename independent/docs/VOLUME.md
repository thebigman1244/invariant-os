# Invariant volume format 1

The guest mounts a root volume from the disposable secondary
Virtio block disk. The primary GPT/FAT32 UEFI image serves the bootloader.
Every volume sector is 512 bytes. This document covers the flat formats.
See the [typed directory format](DIRECTORY-VOLUME.md) for format 3, which
currently mounts read-only and exposes only regular files at its root.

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
read-only by default. Only init can open and enumerate root files. Reads and closes use
opaque handles owned by the calling task. Task exit releases remaining handles.

| Syscall | Arguments | Result |
| --- | --- | --- |
| 9, read byte | RDI handle, RSI offset | Byte, or a negative error |
| 10, open bootstrap object | RDI object ID 1 for `hello.txt` | Opaque handle, or a negative error |
| 11, close | RDI handle | Zero, or a negative error |
| 12, open root path | RDI filename pointer, RSI length from 1 to 31 | Opaque handle, or a negative error |
| 13, bulk read | RDI handle, RSI offset, RDX output pointer, R10 capacity | Bytes copied through EOF, or a negative error |
| 14, root entry | RDI zero-based index, RSI writable buffer for a 32-byte name | One for an entry, zero at end, or a negative error |
| 15, launch | RDI executable file handle | Child PID 5, or a negative error |
| 16, open for replacement | RDI filename pointer, RSI filename length | Write-only handle for init's `hello.txt` or `state.txt`, or a negative error |
| 17, replace | RDI write handle, RSI source pointer, RDX byte count from 1 to 512 | Bytes committed, or a negative error |
| 18, create state file | RDI source pointer, RSI byte count from 1 to 512 | Bytes committed to a new `state.txt`, or a negative error |
| 22, console volume status | None | Console init receives 0 for no mounted root, 1 for format 1, 2 for a read-only generation volume, or 3 for a writable generation volume. Other callers receive a negative error. |
| 23, launch console editor | RDI filename pointer, RSI filename length | Child PID for console init to wait on, or a negative error |
| 24, rename state file | RDI source name pointer, RSI source length, RDX destination name pointer, R10 destination length | Zero or a negative error |
| 25, remove state file | RDI name pointer, RSI name length | Zero or a negative error |

The console's `cp <source> state.txt` command calls open, bulk read, and
close before passing the exact byte count to syscall 18. It inherits the
fixed destination and create-only policy of that syscall.

The editor launch transfers the selected file's read handle and any
authorized replacement handle to the child. The editor receives no directory
open or create grant. A save uses syscall 17 under the transferred handle.

Path reads can use the task's code or stack page. Directory and bulk-read
output must fit entirely within the writable stack page. A failed check copies
no bytes. File data is verified against its CRC before read or launch.

Init looks for the optional `service.ivx` and waits for its child. To try the
same program used by the VM test, run these from `independent/` after building:

```sh
python3 language/compiler.py userland/volume-status.iv build/service.ivx
python3 tools/mkvolume.py build/root.img build/service.ivx
python3 tools/run_qemu.py --volume build/root.img
```

The program exits with status 73, recorded as hex `49` in the serial log.
Volume executables are limited to one sector by this filesystem version.
The scheduler maps the code and stack in a separate address space and gives
the child no VFS or IPC capability. The driver supports sector writes and
flushes. Standalone format-1 volumes support read operations only.

## Recoverable generation volume

The generation format keeps two complete root-volume snapshots on a single
secondary disk. Every sector is 512 bytes. LBA 0 contains `INVSL002` followed
by zeroes. Slot A uses payload sectors 1–10 and commit sector 11. Slot B
uses payload sectors 12–21 and commit sector 22. Each payload contains a
format-1 volume with logical sector addresses relative to its slot.
Unused payload sectors are zeroed.

The commit sector contains `INVCOM02` at byte 0, a little-endian u64
generation at byte 8, ten little-endian u32 sector CRCs at byte 16, and
a CRC32 of the first 56 bytes at byte 56. Remaining bytes are zero.
Generation numbers range from 1 through 2⁶³−1. Mount checks each
candidate's commit record, payload sectors, directory, and file data. It
selects the highest valid generation. Two fully valid generations with the
same number make the volume ambiguous.

A replacement writes the inactive payload, flushes the device, writes its
commit record, and flushes again. The previous active region stays intact.
On a writable, flush-capable generation volume, init may replace
`hello.txt` or `state.txt` and create `state.txt` once. Each attempt first copies the entire user
buffer through the checked code or stack mapping. Once disk work begins,
all old handles expire. The kernel remounts and acknowledges success only
after both flushes and verification of the expected generation. A failed
preflight leaves existing handles valid. After a commit attempt, reopen
files to obtain handles for the current directory.

Rename and removal require init authority and a writable generation volume.
Both names are confined to `state.txt` and `state-backup.txt`. Rename rejects
an existing destination and preserves the source file's bytes. Removal
compacts the directory and zeros the released data sector in the new
generation. The previous generation can retain the removed file.

Ordinary QEMU attachments are read-only. The [console export workflow](../README.md#save-console-changes)
attaches a writable temporary copy of a generation volume. The launcher
checks the slot footer, payload checksums, and inner volume before selecting
a valid generation. After the console exits cleanly, the launcher repeats
validation and publishes the copy at a new destination. The source stays
intact. The checks reopen the export in a fresh read-only VM.

The host formatter can produce a generation volume or create a separate
image from a prior canonical snapshot:

```sh
python3 tools/mkvolume.py --generations build/root.img build/service.ivx
python3 tools/mkvolume.py --generations --previous build/root.img build/next.img build/service.ivx
```
