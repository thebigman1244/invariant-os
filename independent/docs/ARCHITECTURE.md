# Invariant OS architecture

The current target is a single-vCPU x86-64 QEMU guest with q35 hardware and x64 UEFI. The bootloader, kernel, drivers, and console run native assembly. The guest image uses original Invariant code. The host supplies the build tools, emulator, and firmware.

## Boot and memory

1. UEFI starts `EFI/BOOT/BOOTX64.EFI` from the GPT disk's FAT32 system partition. The loader opens `KERNEL.BIN` from that same partition.
2. The loader checks the kernel's 16-byte `IVK1` header, total size (at most 64 KiB), and entry offset. It reserves memory for the kernel, stack, memory map, and workspace. It refreshes the memory map and retries within a fixed limit if firmware rejects the map key.
3. After `ExitBootServices`, the loader switches stacks and jumps to the kernel with the `IVH1` handoff pointer in RDI. The handoff carries the final firmware memory map and optional GOP framebuffer information. See the [boot ABI](../boot/abi.inc).
4. The kernel installs its own GDT, TSS, IDT, and page tables. A dedicated IST stack handles double faults. A bitmap allocator tracks 4 KiB conventional-memory frames from 1 MiB to 1 GiB. The supervisor identity map protects kernel text from writes, marks writable pages non-executable, and leaves the null page and bootstrap stack guard unmapped.

The split-media build puts the loader and kernel on the boot image and
accepts a secondary Virtio disk for the native root volume. The installed
build boots from one Virtio disk and mounts its Invariant root partition.
See the [installation guide](INSTALLATION.md).

## Native UEFI installation

The host packages a validated 64 MiB reference disk into `INSTALL.BIN`.
Its sparse records encode up to 1,024 nonzero sectors, ordered by LBA.
The native installer validates the full record stream's length, CRC,
sector bounds, and required disk markers before it attempts writes. The
CRC checks integrity against corruption.

Through UEFI Block I/O, the installer selects one writable whole disk
with the expected geometry and opt-in marker, excluding its own boot
media. It checks that every sector beyond the marker is zero and
rechecks the marker and media ID before writing. It reads back each
written sector. It flushes the other records before writing and verifying
the protective MBR at LBA 0, then flushes again. The host publishes the
temporary disk to a new path after guest success and an exact comparison
with the reference. [UEFI 2.11 Block I/O specification](https://uefi.org/specs/UEFI/2.11/13_Protocols_Media_Access.html#block-i-o-protocol).

## Tasks and system calls

The scheduler uses PIT interrupts to preempt CPL3 tasks and wake sleepers. Each task has private page tables, private read-only executable code, a writable non-executable user stack, and a separate kernel stack. The kernel tracks runnable and blocked states, a per-task CPU budget, and exit status until init reaps it. Supported user faults terminate the faulting task. Kernel faults use the serial diagnostic and halt path.

A cataloged built-in image larger than 4 KiB uses two read-execute pages
at `0x40010000`. A volume-launched IVX2 image larger than 4 KiB uses
two to four pages starting at the same address. Smaller tasks retain the single
code page at `0x40000000`. The loader checks the embedded span or the
volume snapshot before mapping it. Both layouts keep the same stack guard
and data addresses.

Volume-launched IVX1 tasks receive one data page at `0x40004000`. IVX2
tasks request one to nine pages starting there. The embedded editor
uses ten data pages. The frames are zeroed,
private, writable and non-executable. The task owns them until exit or
launch rollback. Syscall input may read from code, the user stack, or
owned data. Output may use the writable stack or owned data. Each
nonempty syscall buffer must fit in one page even when its neighboring
virtual page is mapped. These pages add no capabilities.

The guest calls the kernel with `int 0x80`. RAX holds the operation number and the result. Negative results denote errors. The initial interface covers task identity and exit, a fixed capability-checked FIFO, service spawn and wait, yield and timer sleep, file operations, and console input and output. The scheduled file calls check task authority, opaque handle ownership, and the whole user buffer before copying. See the [service dispatcher](../kernel/services.inc) and the [volume ABI](VOLUME.md).

Native init supervises built-in services and can launch IVX1 and IVX2 from a
mounted volume. Before a scheduled task is allocated, the launch gate
resolves the kernel-selected executable ID against a fixed catalog. The
catalog binds an embedded image's exact start and length to its role.
These IDs identify internal catalog slots. PIDs remain task lifecycle
identifiers. File, terminal, IPC and device access still use syscall-specific
checks, including handle ownership and instance grants.

Scheduled launch reserves the PID and builds the private context in a
prepared state. The kernel installs instance grants before publication makes
the task runnable. A prepared task is invisible to ordinary PID lookup and
ineligible for scheduling.

The volume route validates and maps the same kernel-owned IVX snapshot.
Its child receives a separate address space, no trusted built-in role, and
no implicit VFS or IPC grants. A scoped console launch can transfer up to two
selected read handles and one optional typed replacement handle. The
replacement handle covers a single existing file in the selected writable
directory. On V4 and V5, a single transaction can replace that file from
two page-contained buffers after validating and staging both. V5 can also
commit a replacement staged from up to four page-contained slices. The executable
is still checked by the common volume gate. V3 images fit one 4 KiB page.
V4 can hold an IVX2 image spanning up to two pages and V5 supports up to
four pages. IVX1 retains its single code page. A development build can
deny volume launches. The current
policy and its future authentication requirements are described in
[owner-authorized execution](OWNER-AUTHORIZED-EXECUTION.md).

The [Invariant Language compiler](../language/README.md) runs as a native
IVX2 tool in the guest and has a Python implementation on the host.
Both produce IVX1 for tasks with checked integer arithmetic,
typed branches and loops, and mutable or immutable local bindings.
Locals and operands share one private stack page. Typed functions
declare their inputs and one result. The compiler rejects recursive call
cycles and bounds stack use across calls and loop iterations. On the
scheduled volume route, checked byte operations address the task's
separate writable, non-executable data page.
The [host and guest assemblers](../language/ASSEMBLER.md) emit IVX1, IVX2,
or relocatable IVXO from a bounded Intel-style x86-64 subset. They support
named integer constants, indexed memory operands, and RIP-relative
references to instruction symbols. The linkers resolve explicit imports
to exports, patch relative displacements, and use the single nominated
entry to emit IVX1. The guest loader consumes the final executable.

## Storage and console

The kernel drives a legacy Virtio block device and mounts the [Invariant root volume](VOLUME.md). Root enumeration and reads verify bounds and CRCs. The writable generation format keeps two copies of the flat root. A replacement writes and flushes the inactive payload, then writes and flushes its commit record. Mount chooses the highest complete and valid generation. On writable generation volumes, init can replace `hello.txt` and `state.txt` or create `state.txt`. Init can also rename between `state.txt` and
`state-backup.txt` when the destination is absent, or remove either name.
Each update commits one new generation. A disk commit attempt invalidates
earlier file handles.

The [typed directory format](DIRECTORY-VOLUME.md) adds object IDs, parent
IDs, and distinct directory and file records. The guest validates the tree
before selecting a generation and exposes absolute paths and directory
listings to init. Plain names and bare `ls` still expose regular root files
through the existing VFS calls. On an explicitly writable typed volume,
console init can resolve a parent by absolute path, append a new directory
record under that parent ID, and advance the object-ID high-water mark
using the shared inactive-slot commit writer. Console init can create,
replace, rename, or remove direct regular-file children of one writable
directory. Replacement preserves the file’s object ID, parent, and name. Rename preserves the object ID, parent,
data extent, and contents. Removal clears the entry and any released extent
in the new generation while preserving the object-ID high-water mark.
Typed copy reads through an owned source handle and creates a new object
in the same writable directory. It preserves the source and commits the
copy in one generation.

Each typed file uses a contiguous extent within the slot's eight data
sectors. The kernel checks ownership of every sector, validates the file
CRC across its complete length, and checks final padding and unused sectors.
Replacement can reuse or relocate an extent. It clears released sectors
in the inactive slot and preserves the old snapshot for fallback.

The default file write scope is the exact `/notes` directory. Syscall 35
lets console init select an existing absolute directory path on a writable
typed attachment. The kernel stores its resolved object ID in session
memory and checks each mutation against that parent. A successful switch
revokes open file handles. A rejected switch preserves them and the grant.
Committed remounts preserve the session grant. A new console session starts
with the default scope.

The installed-disk build requires a 64 MiB disk with fixed GPT geometry.
The kernel checks both GPT copies and requires one intact fixed layout. A
checksummed conflict in either copy prevents the root from mounting. The
kernel keeps the fixed root partition LBA in its workspace across remounts
and translates volume-relative reads and writes through that base. Commit
writes are limited to the two generation slots. The host runner can repair
one damaged GPT copy using the intact layout before booting the private
disk. Before export, it validates the extracted volume and compares every
byte outside the root partition against the preboot guest disk.

The optional ring-3 console starts after the boot-time init and native execution checks. It writes to COM1 and a supervisor-mapped GOP framebuffer, and accepts serial input or PS/2 keyboard input. Its file commands use root-volume system calls under init's authority.
The flat-volume copy command reads the source into the console's private buffer, then
uses the existing fixed-name creation syscall for `state.txt`. The launcher disables networking and attaches temporary copies of volumes read-only by default. Explicit export mode opens the copy for permitted writes, then validates the committed generation after a clean guest exit before publishing a new host image.

`edit` starts a built-in assembly editor as a separate CPL3 task. Console init
waits while the editor holds exclusive terminal access. The kernel transfers
a read handle for the selected file and, when authorized, a replacement
handle for that same file. The editor uses four private data pages each
for the document and a single undo snapshot, with two more for command
input and metadata. It reads documents in page-contained chunks. The
limit is 16 KiB on V5, 4 KiB on V3 and V4, and 512 bytes on flat volumes.
A V5 save larger than one page uses the existing slice replacement syscall
to commit one generation. The editor takes one byte snapshot before
each successful append, replacement, or deletion. `u` restores that
snapshot, including line endings. Rejected commands and failed saves keep
the pending snapshot. Exit releases the editor's handles and returns
terminal control to console init.

## PS/2 input and console pointer

Profile 24 enables the i8042 auxiliary port, resets a standard PS/2 mouse, and
enables streaming with bounded waits and retries. The driver decodes
three-byte packets. The keyboard and mouse polls leave bytes for the other
device in the shared controller queue. The profile's init polls both before
sleeping. The graphical console, desktop, and profile 31 also initialize
the mouse when GOP and the PS/2 keyboard are ready. Other boot modes keep
the auxiliary port disabled.

In profile 24, syscall 29 takes no arguments. Trusted init receives zero for no event,
`-19` when the mouse is unavailable, or a packed event in RAX. Ordinary
tasks receive `-13`. The event layout is:

| Bits | Value |
| --- | --- |
| 0–15 | Signed horizontal delta, positive right |
| 16–31 | Signed PS/2 vertical delta, positive up |
| 32–34 | Left, right, and middle button state |
| 35 | Event valid, including zero-motion button events |
| 36–63 | Zero |

The signed fields use two’s complement. Outside profile 24, init receives
`-19` from syscall 29. The graphical console polls the mouse in the kernel
during foreground character requests. The pointer appears on motion, saves
and restores the pixels beneath its sprite, and clips the draw at framebuffer
edges. Text output restores the underlying pixels before drawing and
repaints the pointer afterward. The ordinary console uses keyboard commands
and keeps pointer display separate from the application test scene.

## Owned surfaces and desktop

QEMU test profile 25 runs two native application tasks in a separate GOP
scene. Each task can allocate one surface of up to 32×32 pixels. The kernel
holds the backing frame and checks the owner on each handle operation.
Tasks upload a bounded row segment through the user-copy path. A full
present draws the surface into a fixed clipped tile. Release or task exit
clears the tile and frees the frame. The ordinary graphical console keeps
its own text and pointer path.

Profiles 25 and 31 and the desktop expose these surface calls through `int 0x80`.
Negative results are errors.

| RAX | Operation | Arguments | Success |
| --- | --- | --- | --- |
| 31 | Create surface | RDI width, RSI height | Owned surface handle |
| 32 | Upload row segment | RDI handle, RSI x, RDX y, R10 pixel count, R8 source pointer | Zero |
| 33 | Present surface | RDI handle | Zero |
| 34 | Release surface | RDI handle | Zero |

The pixel values carry 24-bit RGB in 32-bit words. The scene checks clipped
draws, rejects cross-owner calls, and keeps the GOP aperture supervisor-only.
Profile 31 adds a test-only pointer route. A left press focuses the
presented tile under the hotspot. A press outside both tiles clears focus.
Only the owner of the focused surface can receive its events. Event
coordinates are relative to that surface. A release outside the tile goes
back to the press owner with coordinates clamped to its nearest pixel.
Outside motion is withheld. Focus changes discard unread events and the
queue retains at most four. Releasing the handle or ending its task clears
focus and pending input.

Syscall 37 is available in profile 31 and the desktop. RDI is the owned surface
handle. A successful poll returns a packed RAX event, or zero when the
surface has no pending event. A foreign or stale handle returns `-13`.
An unavailable input scene returns `-19`.

| Bits | Value |
| --- | --- |
| 0–15 | Surface-local x |
| 16–31 | Surface-local y |
| 32–34 | Left, right, and middle button state |
| 35–37 | Motion, left press, and left release flags |
| 38 | Event valid |

The separate desktop boot mode starts a cataloged launcher with a display
grant. It enumerates up to eight regular root files through syscall 14
and keeps names ending in lowercase `.ivx` as launch candidates. The
launcher opens the selected file through the VFS and invokes the normal
volume launch gate on the resulting handle.
An admitted child receives its own display grant for that task instance.
It starts without a trusted built-in role or inherited VFS or IPC grants.
The kernel checks the two-app quota before reading the executable snapshot
or allocating a task. A successful launch reserves a fixed window slot
and gets the next unused PID in that desktop session, starting at 5.
The launcher collects exited children through syscall 5. A terminated
child keeps its slot reserved until collection.

The launcher tile starts at (24, 24) and the two app tiles start at
(176, 24) and (328, 24). A 32×32 surface renders at 4× scale, so the
desktop requires a GOP framebuffer at least 456 pixels wide. The GOP
aperture stays supervisor-only. Releasing a surface or ending its owner
clears only its tile and reclaims its frame.

The desktop routes PS/2 pointer events in surface-local coordinates and
keyboard events to the focused owner. For a keyboard event, bit 39 tags
it as a key and bit 38 marks validity. Bits 0–7 carry an ASCII character
or the desktop navigation code 0x80 for Left or 0x81 for Right.
An initial present focuses the new surface. A click on a visible surface
gives it focus. A left release can go only to the still-live, focused
surface that captured its press. Moving focus or closing that surface
cancels the capture. Closing a focused child restores launcher focus.

The kernel consumes Alt+Tab and Shift+Alt+Tab before queuing keyboard
events. It cycles forward or backward through the visible launcher and
app slots, skipping closed windows. An active pointer capture suppresses
the shortcut so the press and release stay paired. Ordinary Tab remains
the launcher's **Open** and **Quit** selector when it has focus.

On a focus change, the compositor clears the previous window's orange
stripe and draws the stripe above the new window. It restores the old
cursor backing before updating the stripes and samples the new backing
when repainting the pointer. The app's uploaded pixels remain unpublished
until their owner presents them.

Desktop syscall 38 returns elapsed whole seconds derived from scheduler
ticks since the scene started. It requires the calling task's display
grant. Status uses it together with the process identity syscall.
The desktop requires GOP and PS/2 devices and exits cleanly if it cannot
start them. See the [desktop setup and controls](DESKTOP.md).

## Isolated Ethernet, ARP, IPv4, and UDP tests

QEMU test profile 26 uses the legacy interface of a transitional Virtio PCI
network device on q35. The guest uses separate transmit and receive split
queues, a bounded DMA buffer, and bounded completion polling for one
exchange. The QEMU socket backend connects to a Python peer listening only
on `127.0.0.1`. The peer verifies all 60 transmit bytes and replies with a
60-byte Ethernet frame that the guest verifies before halt.

Profile 27 uses the same bounded kernel frame exchange to send one ICMP
echo request and validate its reply. It uses fixed link neighbors and the
documentation addresses `192.0.2.10` for the guest and `192.0.2.20` for the
peer. The guest accepts the fixture's unfragmented, option-free IPv4
reply only after validating both checksums, the addresses, and the echoed
identifier, sequence, and payload. [TEST-NET-1 reserved addresses](https://www.rfc-editor.org/rfc/rfc5737.html#section-3)

Profile 28 first broadcasts an ARP request for the configured IPv4 peer.
It validates the reply's sender and target fields, then uses the learned
unicast MAC as the Ethernet destination of the echo request. The learned
address is held only for that exchange. The profile has no neighbor cache.

Profile 29 resolves the same isolated IPv4 peer through ARP and exchanges
one UDP datagram. It checks IPv4 protocol and bounds, UDP ports and length,
the expected payload, and a nonzero checksum over the UDP header, data,
and IPv4 pseudo-header. The profile explicitly requires a transmitted UDP
checksum. [RFC 768](https://www.rfc-editor.org/rfc/rfc768)

Profile 30 gives one native ring-3 fixture a grant bound to its task
instance. Syscall 36 takes an opaque grant in RDI, source pointer in RSI,
source byte count in RDX, reply buffer pointer in R10, and reply capacity
in R8. The send length and reply capacity each range from 1 to 64 bytes. The
reply buffer must fit within the user's writable stack page. The kernel
copies request bytes before starting I/O and copies back only a checked
reply. It returns the received length or a negative error.

The kernel fixes the route to `192.0.2.20:49153` from
`192.0.2.10:49152` on the isolated QEMU link. The host peer listens only on
`127.0.0.1`. ARP and UDP use synchronous Virtio exchanges with bounded
reset and completion polling. An absent, foreign, or spent grant returns
`-13`. Invalid lengths or spans return `-22` before consumption. Once the
kernel accepts the request, it consumes the grant before I/O. Transport
failure or reply rejection returns `-5` without changing the user buffer,
and the grant stays spent. Exit clears any unused grant.

The default QEMU launcher attaches no network device. Syscall 36 is
available only in profile 30. General network services and a socket API
remain pending.

## Trust boundaries and limits

The development configuration trusts the host, emulator, firmware, and supplied boot artifacts. Boot images are unsigned. File and generation CRCs detect corruption. The guest checks executable structure, task identity, and user address ranges. Isolation still shares a privileged kernel, which includes the display, input, and block drivers. Fault containment has been tested for selected exceptions and does not cover every architectural fault. The current target has one CPU, integer-only task contexts, and a fixed capability and service policy.

The [security policy](../../SECURITY.md) describes how to report problems. The [testing guide](TESTING.md) identifies the verified configuration and checks.

## Build dependencies and roadmap

Clang's integrated assembler emits x86-64 COFF on the host. Python extracts the position-independent payloads, packages the EFI executable and kernel, and builds the disk image. The guest payload contains no host OS libraries or Python runtime. QEMU with TCG and EDK II supplies the test platform.

The [development roadmap](NEXT-STEPS.md) tracks general file permissions, service lifecycle and device boundaries, application UI, networking, packaging, and installation. Self-hosting still requires a native toolchain, build utilities, and an auditable bootstrap chain. The [language documentation](../language/README.md) describes the compiler subset available today.
