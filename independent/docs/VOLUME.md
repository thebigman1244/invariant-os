# Invariant volume format 1

The guest mounts a root volume from the disposable secondary
Virtio block disk. The primary GPT/FAT32 UEFI image serves the bootloader.
Every volume sector is 512 bytes. This document covers the flat formats.
The guest also mounts [typed directory volumes](DIRECTORY-VOLUME.md).
Typed volumes add absolute file paths, directory enumeration, directory
creation, and scoped regular-file writes. V3 through V5 share the same syscall
interface.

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
read-only by default. Only init can open files or enumerate directories. Reads and closes use
opaque handles owned by the calling task. Task exit releases remaining handles.

| Syscall | Arguments | Result |
| --- | --- | --- |
| 9, read byte | RDI handle, RSI offset | Byte, or a negative error |
| 10, open bootstrap object | RDI object ID 1 for `hello.txt` | Opaque handle, or a negative error |
| 11, close | RDI handle | Zero, or a negative error |
| 12, open file path | RDI path pointer, RSI byte count. Use 1–31 bytes for a flat name or up to 256 bytes for a typed absolute path. | Owned read handle, or a negative error |
| 13, bulk read | RDI handle, RSI offset, RDX output pointer, R10 capacity | Bytes copied through EOF, or a negative error |
| 14, root entry | RDI zero-based index, RSI writable buffer for a 32-byte name | One for an entry, zero at end, or a negative error |
| 15, launch | RDI executable file handle | Child PID or a negative error. The console uses PID 5. The desktop assigns consecutive PIDs starting at 5 and returns `-28` when both launch slots are reserved. The volume-deny build returns `-13` for a readable executable snapshot. |
| 16, open for replacement | RDI name or path pointer, RSI byte count | Write-only handle for an allowed flat state file or a direct regular-file child of the selected typed directory, or a negative error |
| 17, replace | RDI write handle, RSI source pointer, RDX byte count from 1 to 512 on flat volumes or 0 to 4,096 on typed volumes | Bytes committed, or a negative error |
| 18, create state file | RDI source pointer, RSI byte count from 1 to 512 | Bytes committed to a new `state.txt`, or a negative error |
| 22, console volume status | None | Console init receives 0 for no mounted root, 1 for format 1, 2 for read-only format 2, 3 for writable format 2, 4 for a read-only typed volume, or 5 for a typed volume with directory creation and scoped regular-file writes enabled. Other callers receive a negative error. |
| 23, launch console editor | RDI path pointer, RSI byte count, as in syscall 12 | Child PID for console init to wait on, or a negative error |
| 24, rename file | RDI source name or path pointer, RSI source byte count, RDX destination name or path pointer, R10 destination byte count | Zero or a negative error |
| 25, remove file | RDI name or path pointer, RSI byte count | Zero or a negative error |
| 26, typed directory entry | RDI absolute directory path pointer, RSI byte count from 1 to 256, RDX zero-based child index, R10 output pointer for 33 bytes | One for an entry, zero at end, or a negative error |
| 27, create typed directory | RDI absolute path pointer, RSI byte count from 2 to 256 | Zero or a negative error |
| 28, create empty typed file | RDI canonical absolute path pointer, RSI byte count | Zero for a new direct regular-file child of the writable directory, or a negative error |
| 30, copy typed file | RDI owned source read handle, RSI destination path pointer, RDX destination byte count | Bytes committed (up to 4 KiB on V3, 8 KiB on V4, or 16 KiB on V5), or a negative error |
| 35, select typed writable directory | RDI canonical absolute directory path pointer, RSI byte count | Zero or a negative error |
| 39, launch with source | RDI owned read handle for an executable, RSI distinct owned read handle for the source | Child PID or a negative error. Available to console init. |
| 40, launch with source and output | RDI owned read handle for an executable, RSI distinct owned read handle for the source, RDX distinct owned typed replacement handle for the output | Child PID or a negative error. Available to console init. |
| 41, launch with two sources and output | RDI owned read handle for an executable, RSI owned read handle for first source, RDX owned typed replacement handle, R10 owned read handle for second source | Child PID or a negative error. Available to console init. The four handles must be distinct. |
| 42, replace from two buffers | RDI owned typed replacement handle, RSI first buffer, RDX first count, R10 second buffer, R8 second count | Bytes committed on V4 or V5, or a negative error. Each count is 1–4,096 and each span fits one readable user page. |
| 43, replace from slices | RDI owned typed replacement handle, RSI pointer to the slice array, RDX slice count from 1 to 4 | Bytes committed on V5, or a negative error. The array and each slice fit within one readable page. |
| 44, match read handle path | RDI owned read handle, RSI pointer to a path, RDX byte count | Zero when the path names the same object as the handle on a typed volume, or a negative error |

On a successful syscall 39, the child starts with the source handle in
RDI. The kernel transfers that handle to the child. Console init retains
its executable handle, and a failed launch leaves both handles with init.
The child can read with syscall 9 or 13 or close the handle with syscall 11.
Closing, task exit, and volume-wide handle revocation cancel access.
Opening a path and changing a file still require their own authority.
A normal syscall 15 launch starts without file grants.

Syscall 40 also transfers the selected output handle and passes its ID
in the child's RSI. The output handle permits syscall 17 to replace the
whole file using a buffer owned by the task. On V4 and V5 the same handle
also permits syscall 42 to replace it using two buffers. The launcher opens the
handle through syscall 16, which applies the selected directory scope
and requires an existing regular file. An invalid grant or failed
spawn leaves ownership with the console. The normal replacement
transaction revokes volume handles once it starts, including both grants.
Syscall 41 transfers a separately selected second read handle and passes
its ID in the child's RDX. It leaves all ownership with init if it cannot
launch the child.

Syscall 44 checks an owned read handle against a typed path before the
assembler reads a dependency. It accepts an absolute path or a path
relative to the volume root. The entire counted path must fit inside
one readable page and the absolute spelling must fit in 256 bytes.
The kernel walks from the held object through its parents and compares
the canonical components. This operation grants no new handles or rights.
It returns `-13` for an unowned or non-read handle, a non-typed volume,
or a different path, `-14` for an unreadable span, and `-22` for invalid
path syntax or length.

Syscall 43 reads a contiguous array of 16-byte descriptors. Each descriptor
contains a little-endian 64-bit user address followed by a 64-bit length from
1 to 4,096. The kernel stages the slices in order and publishes their
concatenation as one file replacement. A malformed count, slice length, or
volume format returns `-22`. An unreadable array or slice returns `-14`.
Those checks finish before the kernel revokes handles or writes to the
inactive slot. A retry with a valid array can use the original handle
after either validation error. Use syscall 17 for an empty file.

On typed volumes, console init can select a writable directory with syscall
35. The path must name an existing directory on a writable, flush-capable
attachment. Selection stores the resolved directory ID for the current
console session and revokes existing file handles. Rejected requests
preserve the old selection and handles. The default scope on a fresh boot
is `/notes`. Syscall 16 grants console init a replacement handle only for
a direct regular-file child of the current scope. Syscall 17
accepts 0–4,096 bytes with that typed handle and continues to require 1–512 bytes
for legacy handles. The foreground editor receives only the read handle and
the optional replacement handle for its selected file.

Syscall 42 concatenates its two slices in argument order. It validates
the format, slice sizes, handle ownership and rights, and both user
spans before revoking handles or writing to disk. If either slice is
invalid, the previous file and the handle remain usable. A valid
replacement uses the same generation commit and handle revocation as
syscall 17. An unsupported format or invalid count returns `-22`. A
missing or wrong-kind handle returns `-13`, and an unreadable span
returns `-14`.

On format 2, `cp <source> state.txt` reads the source before passing its
exact byte count to syscall 18. The destination remains fixed and must be
absent. On a typed volume, `cp` passes the owned read handle to syscall 30.
Console init can copy any readable typed regular file to a new canonical
path directly under the selected writable directory.
The commit allocates a distinct object ID and preserves the source bytes.
Empty copies have no data extent. Typed replacement and copy return `-28`
when no contiguous run can hold the data.

Syscall 12 keeps flat filenames scoped to regular root files. On a typed volume,
a leading slash selects the typed resolver. It returns -2 for a missing
component, -20 for a regular file used as an intermediate directory, -21
for a directory as the final target, -22 for an invalid absolute path, and
-14 for an unreadable user path buffer.

Syscall 26 enumerates the immediate children of a typed directory in
record order. For an entry, it copies a 32-byte NUL-padded name followed by
a type byte (1 for directory and 2 for regular file). It returns -2 for an
unmounted volume or missing component, -20 for a regular file as an
intermediate or final directory, -22 for an invalid path, -14 for invalid
user memory, -13 for a caller other than init, and -95 for a mounted
format-1 or format-2 volume. The output buffer is used only for an entry.

The editor launch transfers the selected file's read handle and any
authorized replacement handle to the child. The editor accepts up to
16 KiB on V5, 4 KiB on V3 and V4, or 512 bytes on flat volumes. It receives no
directory open or create grant. It saves up to one page through syscall 17
and uses syscall 43 for larger saves under the same replacement grant.

Path reads can use the task's code, stack, or data pages. Directory and
bulk-read output must fit entirely within the writable stack page or one
owned data page. Read larger files with successive offsets. A failed span
check copies no bytes. File data is verified against its CRC before read or
launch. Whole-file copy can preserve an existing 16 KiB V5 file. Typed
replacement from a single user buffer accepts up to 4 KiB. V4 and V5 support
up to 8 KiB with two valid slices in syscall 42. V5 also supports up to
16 KiB with syscall 43.

Init looks for the optional `service.ivx` and waits for its child. To try the
same program used by the VM test, run these from `independent/` after building:

```sh
python3 language/compiler.py userland/volume-status.iv build/service.ivx
python3 tools/mkvolume.py build/root.img build/service.ivx
python3 tools/run_qemu.py --volume build/root.img
```

The program exits with status 73, recorded as hex `49` in the serial log.
Flat volumes hold executables up to 512 bytes. V3 files and IVX1
executables are limited to 4,096 bytes. V4 and V5 volumes can hold IVX2
executables of up to 8,192 and 16,384 bytes respectively, including
the header. The scheduler
maps private code, a guarded stack, and writable non-executable data
pages for the child. It starts without VFS or IPC capability. The driver
supports sector writes and flushes. Standalone format-1 volumes support
read operations only.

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
Format 2 confines both names to `state.txt` and `state-backup.txt`. On
a typed volume, console init supplies canonical absolute paths and can rename
or remove direct regular-file children of the writable directory. A
rename must keep both paths within that directory.

Rename rejects an existing destination and preserves the source file's
contents. On a typed volume it also preserves the object ID, parent ID, and
extent. Removal compacts the directory and zeros any released data sector
in the new generation. On a typed volume, the object-ID high-water mark stays
the same. The previous generation can retain the removed file.

Syscall 27 is reserved for console init on writable, flush-capable typed
volumes. It accepts a canonical absolute path other than `/`. The parent
must exist and be a directory. An existing sibling of either type produces
`-17`, a missing parent or unmounted root produces `-2`, and a file in the
parent path produces `-20`. A format or attachment without directory creation
produces `-30`. Invalid path syntax returns `-22`, an invalid buffer returns
`-14`, and a full directory table or exhausted object IDs return `-28`.
Unauthorized callers receive `-13`. Commit or generation exhaustion errors
return `-5`.

Ordinary QEMU attachments are read-only. The [console export workflow](../README.md#save-console-changes)
attaches a writable temporary copy of a V2 through V5 generation volume.
The launcher checks the slot footer, payload checksums, and inner volume
before selecting a valid generation. V3 through V5 use the typed decoder.
Console init can create directories on a writable typed volume. After a clean exit, the launcher
checks the result again, enforces format preservation, and publishes to a new
destination while preserving the source. It permits the same generation only
for a byte-identical copy. The checks reopen exports in a fresh read-only VM.

The host formatter can produce a generation volume or create a separate
image from a prior canonical snapshot:

```sh
python3 tools/mkvolume.py --generations build/root.img build/service.ivx
python3 tools/mkvolume.py --generations --previous build/root.img build/next.img build/service.ivx
```
