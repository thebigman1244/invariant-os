# Typed directory volume format

Formats 3 through 5 store typed file and directory records with stable
object IDs. All three hold up to eight records. V3 is the default with
4 KiB of shared data and a 4 KiB file limit. Opt-in V4 raises these limits
to 32 KiB and 8 KiB. Opt-in V5 raises them to 60 KiB and 16 KiB.
The guest validates these volumes before init enumerates directories or
opens regular files by absolute path, including empty files. Ordinary
attachments are read-only. Console init can create directories when an
explicitly writable typed copy is attached and can create, replace, rename,
or remove direct regular-file children of its writable directory. The
default is `/notes`. The launcher can export the committed image after a
clean console exit.

## Volume and commit records

All sectors are 512 bytes. The outer marker sets the geometry of both
slots. V3 shares its geometry and footer with the
[flat V2 generation format](VOLUME.md#recoverable-generation-volume).

| Record | V3 physical LBA | V4 physical LBA | V5 physical LBA |
| --- | --- | --- | --- |
| Outer marker, zero-padded | 0, `INVSL003` | 0, `INVSL004` | 0, `INVSL005` |
| First slot payload | 1–10 | 1–66 | 1–122 |
| First commit footer | 11, `INVCOM02` | 67, `INVCOM04` | 123, `INVCOM05` |
| Second slot payload | 12–21 | 68–133 | 124–245 |
| Second commit footer | 22, `INVCOM02` | 134, `INVCOM04` | 246, `INVCOM05` |

The V4 footer contains an eight-byte magic, a u64 generation, and 66 u32
sector CRCs covering every payload sector in order. At byte offset 280,
a u32 CRC covers all preceding footer fields. Bytes 284–511 are zero.
The V5 footer uses the same field order with 122 sector CRCs, followed
by the footer CRC at offset 504 and four zero bytes. All three formats
use little-endian integers and IEEE CRC32.

Validate the footer, all sector CRCs, and the entire typed payload before
ranking a slot. Choose the highest valid generation from 1 through
2⁶³−1. Two valid slots with the same generation make the volume ambiguous.
A torn or invalid newer slot leaves the older committed snapshot mountable.

The guest selects the inactive slot, writes all payload sectors, flushes,
writes the new footer, then flushes again. Object IDs in each
committed slot must remain meaningful when mounted alone. The format
keeps an issued object's ID and type across renames or changes to data.
Directory creation appends an extent-free record whose ID equals the
previous high-water mark. Its parent is the resolved directory ID, or 1
when the path names a root child. The operation increments the record count
and high-water mark while preserving existing records and data.

## Slot payload

Logical LBAs are relative to the beginning of each slot payload. Logical
LBA 0 contains the header. Integers use little-endian encoding.

| Byte offset | Field |
| --- | --- |
| 0 | Eight-byte magic `INVFS003`, `INVFS004`, or `INVFS005` |
| 8 | u32 format version, 3, 4, or 5 |
| 12 | u32 populated record count, from 0 to 8 |
| 16 | u32 IEEE CRC32 of all 512 bytes of logical LBA 1 |
| 20 | u32 next object ID, from 2 to 65,536 |
| 24–511 | Zero |

Logical LBA 1 contains eight 64-byte records. The populated records are
packed first, with zeroes in every unused slot. The host encoder sorts by
object ID. Placement within the table never determines object identity.

| Record byte offset | Field |
| --- | --- |
| 0–31 | NUL-terminated, zero-padded ASCII component with 1–31 name bytes |
| 32 | u64 first logical data LBA, or zero for an extent-free object |
| 40 | u32 file byte length |
| 44 | u32 IEEE CRC32 of the file bytes |
| 48 | u16 object ID |
| 50 | u16 parent directory ID |
| 52 | u8 type, 1 for directory and 2 for file |
| 53–63 | Zero |

Directories and zero-length files have zeroes in the LBA, length, and CRC
fields. A nonempty file holds up to 4,096 bytes in V3, 8,192 bytes in
V4, or 16,384 bytes in V5. It occupies `ceil(length / 512)` contiguous
sectors. Data may occupy logical LBAs 2–9, 2–65, or 2–121 respectively.
Extents may not overlap. The total budget includes each file's last-sector
padding. The file CRC
covers exactly its logical bytes, and the remaining
bytes of its final sector and all unused sectors must be zero. Empty files
and directories are distinguished by type. Existing one-sector records use
the same representation.

## Identity and paths

Root directory ID 1 is implicit and counts outside the eight records.
Every populated record has a unique ID from 2 through `next_object_id - 1`
and a parent that identifies root or another directory. Parent chains
must reach root without a cycle. Names must be unique among children of
one directory under a case-sensitive ASCII byte comparison. Identically
named children of different directories are independent objects. IDs and
types describe the tree. Kernel permission policy supplies access grants
separately.

The next object ID is a high-water mark. Allocation uses an ID at or above
the previous mark and advances it beyond all allocated IDs. Deletion keeps
the mark so a future allocation cannot reuse an old ID. The value 65,536
means the u16 ID space is exhausted.

The host codec and guest resolver start at root. A canonical absolute path
uses a single slash between components and omits any trailing slash except
in the root path `/`. Each component uses printable, non-space
ASCII with slash and backslash excluded and can contain 1–31 bytes.
Components consisting of `.` or `..` are invalid. An empty component is valid
only for the root path `/`. Paths hold at most eight components and 256 bytes.
An intermediate file produces a type error. A missing child produces a
lookup error. The guest validates the whole counted path before looking up
any component. Enumeration returns immediate children in record order and
includes each child's type. Flat lookups and legacy enumeration expose only
regular root files. See the [file and directory syscall ABI](VOLUME.md).

## Host fixture

From `independent/`, format a directory tree as a typed volume:

```sh
mkdir -p build/tree/examples
printf 'Visible at the volume root.\n' > build/tree/hello.txt
printf 'Stored below the root.\n' > build/tree/examples/nested.txt
python3 tools/mkvolume.py build/directory-v3.raw --tree build/tree
```

Use one of these commands to create a higher-capacity volume from the same tree.

```sh
python3 tools/mkvolume.py build/directory-v4.raw --tree build/tree --expanded
python3 tools/mkvolume.py build/directory-v5.raw --tree build/tree --large
```

The tool includes empty directories and empty regular files. The whole tree
has room for eight records in each format. Symbolic links and other
special files are rejected. Keep the disk image outside its input tree.
Boot with `--volume build/directory-v3.raw` or one of the larger images and enter
`ls /` to list the root. Directory labels include a trailing slash. Use `ls /examples`,
`cat /examples/nested.txt`, or `edit /examples/nested.txt` to browse and view
the sample. The editor opens the example read-only. Append
`--export-volume build/directory-copy.raw` when starting the launcher to
use a writable temporary copy. The export preserves the format. Enter
`mkdir /notes` and then
`mkdir /notes/projects`. Each command requires an existing parent directory.
Enter `exit` to publish the verified image. The original stays intact,
and the launcher rejects an existing destination. On a writable copy, use
`touch /notes/draft.txt` to create an empty regular file and `edit /notes/draft.txt`
to modify it. Use `mv /notes/draft.txt /notes/revised.txt` to rename to an
absent destination or `rm /notes/revised.txt` to remove the file. Rename
changes only the name. Removal preserves the ID high-water mark and clears
every released data sector in the new generation. Replacement can grow,
shrink, or relocate an extent while preserving the file's identity. An
allocation that cannot find a contiguous run fails without publishing a
generation. The previous generation can retain replaced or removed file
data. Use
`cp /hello.txt /notes/hello-copy.txt` to create a separate object directly
under the default `/notes` scope with the same bytes as the readable source.
Empty files copy without an extent, and an existing destination is
preserved. `grant /notes/projects` switches the write scope to direct file
children of that existing directory for the current console session.
The grant is kept in kernel memory and carries no on-disk authorization.

For fixtures that assign object IDs explicitly, use the Python codec:

```sh
mkdir -p build
PYTHONPATH=tools python3 - <<'PY'
from pathlib import Path
from directory_volume import Entry, EntryType, Snapshot, create_volume

snapshot = Snapshot((
    Entry(2, 1, EntryType.DIRECTORY, "examples"),
    Entry(3, 2, EntryType.FILE, "hello.txt", b"Hello from a typed volume.\n"),
), next_object_id=4)
Path("build/directory-v3.raw").write_bytes(create_volume(snapshot))
PY
```

`encode_payload` and `decode_payload` work with a single slot payload.
To construct V4 explicitly, use `Snapshot(..., expanded=True)` and pass
`expanded=True` to `encode_payload` or `create_volume`. For V5, use
`version=5` when constructing the snapshot and encoding the image.
`create_volume`
emits the initial full image, `recover_volume`
returns its highest valid commit and decoded snapshot, and
`replacement_writes` returns the two ordered writes for an inactive slot.
These APIs support deterministic fixtures for path validation, malformed
trees, CRC errors, and interrupted writes. QEMU checks cover selecting the
latest valid slot, falling back from invalid typed metadata, rejecting
duplicate valid generations, and preserving the image during guest reads.
They also cover nested listings, absolute reads, path errors, and the
read-only editor. Export checks cover unchanged copies and committed
root and nested directories, source and destination protection, and directory
visibility after reboot. Interrupting the guest discards its temporary copy.

## Detached V6

Create a V6 image from a directory tree and attach it to the console.

```sh
python3 tools/mkvolume.py build/large-read.raw --tree build/tree --v6
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/large-read.raw
```

Ordinary attachments are read-only. A task can use a scoped file handle to
read a large file in page-contained chunks of up to 4 KiB. Use the runner's
`--export-volume` option with a new path to request a private writable copy.
V6 supports streamed file replacement in a selected directory. Installed
roots retain their existing formats.

### Replace a file through a scoped stream

The QEMU bundle includes `build/examples/v6-publication-65536-seed.raw`,
which contains the copy tool, a 64 KiB input, and an existing destination.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/v6-publication-65536-seed.raw --export-volume build/v6-copied.raw
```

At the console, select the directory, replace the existing file, and exit
to publish the image.

```text
grant /notes
run v6-copy.ivx input.bin /notes/target.bin
exit
```

The copy succeeds with exit status 0. The runner checks the new generation
and its retained predecessor before publishing the export. It preserves the
source image. Interrupting QEMU before clean exit leaves the export path
absent. To verify every byte, attach the export read-only and enter
`run verify.ivx /notes/target.bin`. The verifier exits with status 73.

Build the tool with `python3 tools/build_native_v6_copy.py build/v6-copy.ivx`
to use custom inputs. The source and destination must be distinct. The
destination must already exist directly under the directory selected by
`grant`. The native editor opens V6 files read-only.

### Stream syscalls

| Number | Arguments | Result |
| --- | --- | --- |
| 45 | RDI destination handle, RSI exact length, RDX source handle | Positive transaction token |
| 46 | RDI token, RSI user pointer, RDX byte count, R10 next offset | Number of bytes staged |
| 47 | RDI token | 1 while finalizing, 0 after publication |
| 48 | RDI token | 0 after canceling the transaction |

Append a single page-contained span of up to 4 KiB. Each append ends on a
sector boundary unless it supplies the final bytes. A zero-length file has
no append steps. Commit only after supplying the declared length. The
kernel binds the transaction to the task, both handles, and the mounted
generation. Closing either handle or exiting the task cancels an unfinished
transaction. The legacy mutation syscalls remain unavailable on V6.

### Layout and recovery

`tools/volume_v6.py` encodes two generation slots. Each slot has one header
sector, eight directory sectors, 2,048 payload sectors, 17 checksum-table
sectors, and one commit footer.
The 512-byte volume marker precedes both slots. The image is 2,125,312 bytes.
The directory holds up to 64 records and regular files can hold up to
65,536 bytes. V3–V5 retain their existing layouts.

The header declares the geometry, generation, record count, next object ID,
and directory checksum. The checksum table covers every header, directory,
and payload sector. The footer binds its slot and generation to the table
checksum and carries a separate CRC. The decoder also checks file checksums,
extent bounds and overlap, directory ancestry, and zero padding. Recovery
selects the newest fully validated generation and rejects duplicate valid
generation numbers.

The kernel invalidates and flushes the inactive footer before staging
data. Commit steps finish and verify the slot body and checksum table in
bounded batches. A final step flushes those writes, publishes and flushes
the footer, and revokes the old handles. The host codec models the same
ordering. QEMU tests verify exact 39,623-byte and 65,536-byte replacements,
reopen the committed files, and stop QEMU before footer publication to
check that the previous slot remains recoverable.
