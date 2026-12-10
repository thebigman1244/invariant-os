# Resume Invariant OS development

Work on `independent/migration` in
[`thebigman1244/invariant-os`](https://github.com/thebigman1244/invariant-os).
Fetch before editing and compare the local branch with the remote. Preserve
uncommitted changes and the historical Debian/KDE branches.

Start from the checks recorded in [development-state.json](development-state.json).
From `independent/`:

```sh
python3 -m compileall -q tools tests language
python3 -m unittest discover -s tests
python3 tools/build.py
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

## Next dependency

The native console accepts PS/2 or UART input and displays output in the
QEMU window and on serial. Its `run` command starts a validated IVX1 or IVX2 child
from the selected root volume. The built-in line editor now runs as a
separate task with scoped terminal and file access.
On V5 it can edit and save the same 16 KiB sources that the guest
assembler can read.

The console can now create or replace designated state on an explicitly
writable volume copy and export it after a clean exit. It can also copy a
readable file into a new `state.txt`, rename between the two designated
state names, or remove either state file. Ordinary attachments are read-only.

Typed directory volumes support nested lookup and enumeration. Console
init can create directories on an explicitly writable typed copy, and
the launcher validates and exports the committed generation. Typed file
creation, replacement, rename, removal, and copy destinations are scoped to
direct regular files under one selected directory. Each console starts
with `/notes` as its default scope. Future grants need explicit delegation
rules before untrusted applications can receive write access.
Preserve flat-volume reads and writes. Verify authorization, bounds,
rollback, and cold-reboot persistence with each new mutation.

V4 provides 32 KiB of file storage and allows up to 8 KiB per file.
V5 provides 60 KiB of file storage and allows up to 16 KiB per file.
All typed layouts hold up to eight entries, and the original 4 KiB layout
remains the default. General file permissions and expanded process memory
management remain future work.

The native UEFI installer writes a prepared system image to a fresh 64 MiB
QEMU disk. Installation on physical devices, existing-disk partitioning,
and system updates and recovery remain future work. See the
[installation guide](INSTALLATION.md).

The scheduler is single-CPU, runs integer state, and serves a static table
of test services. Production service management needs restart policies,
non-fixed identities, permission grants, and general executable discovery.
Additional architectural faults need a consistent containment policy before
accepting external user executables.

The graphical console draws a clipped PS/2 pointer. In a separate boot
mode, the desktop discovers root IVX1 candidates and opens up to two
independent application windows at fixed positions. Next, extend placement
and focus policy for a general compositor, with broader native
applications and package updates.

The isolated fixtures verify Ethernet, ARP, ICMP echo, and UDP against a
loopback-only peer. Profile 30 grants one bounded UDP exchange to a native
task. Further work includes bounded neighbor state, address configuration,
and asynchronous operation before offering a general guest networking API.

The compiler emits native typed loops and checked byte loads and stores
within a private 4 KiB page. A console launch can transfer a selected
read-only source handle and an optional scoped output handle. Native tasks
can read source in page-contained chunks and replace output in one
transaction. V4 accepts two slices for up to 8 KiB of output. V5 accepts
up to four slices, so the guest assembler can read a 16 KiB source
and publish an equally large IVX2 image. The assembler produces standalone
IVX1 or IVX2, or relocatable IVXO. It accepts
base registers, optional scaled indexes, and integer displacements
for loads, stores, comparisons, and address calculation. It can also
address a local label or an external IVXO symbol relative to RIP. Both
assemblers use named constants for immediate operands, syscall vectors,
and address displacements. The expression parser covers the arithmetic,
shifts, and bitwise operations used in storage layouts and device flags.
Register-immediate ALU instructions cover common arithmetic, masks,
comparisons, and flag tests. Byte and word register operations cover
console byte handling. Immediate stores and ALU operations also work on
byte, word, dword, and qword base, indexed, or RIP-relative addresses.
The assemblers can use the source tree's `.L` labels directly, including
in the console's byte classifier and buffer updates.
Register or memory shifts and extending moves cover console byte reads
and parts of the filesystem record parser.
The standalone assemblers support reserved bytes, initialized
little-endian integers, quoted ASCII strings, and local address
differences. The guest can assemble the console's usage table and
message data. On V5, the include-enabled tool can insert one explicitly
granted, pathname-matched file or expand multiple and nested dependencies
from an explicitly granted source pack. It resolves only active includes
and carries configuration constants across their boundaries. The optional
guest tool also supports nested conditions, logical profile definitions,
and bounded instruction macros. The original UEFI `checked_call` macro and
standalone indirect calls assemble and run against a simulated method table.
The assembler can align standalone images and assemble the complete original
UEFI loader from an explicitly granted V5 source pack. The guest PE wrapper
produces a bootable EFI file through the same scoped output grants. A second
guest assembly generates an IVK1 handoff probe from the original boot ABI
and serial definitions. QEMU boots the exact exported EFI and probe.
The guest packager now constructs installation records for those files.
The native UEFI installer writes a marked blank disk from the guest-built
payload, then the installed probe cold-boots without its installer media.
The host prepares the bootstrap transport. Larger boot artifacts need a
way to supply the payload without the single 16 KiB V5 file limit.
Raw assembly can embed the kernel's compiled IVX test programs from its
scoped source pack. The complete kernel still needs more macro and
repetition forms. Several source files and the console kernel binary exceed
16 KiB, so the guest toolchain needs larger or streamed inputs and outputs,
or smaller translation units with a linker that can combine them. The
detached V6 codec and mount support kernel-sized files with scoped,
page-contained reads and streamed replacement. The QEMU fixture verifies
exact publication and previous-generation recovery after interruption.
The guest now assembles the original native executable validator and
serial routines as separate objects, creates a module archive, and links
a four-module IVK1 probe. It can publish a five-member archive at the
64 KiB V6 file limit. IVKO V2 supports the relocations needed by
`kernel/launch.inc`, including imported symbol differences for image
offsets and sizes. The default allow and deny catalog probes now compile
and pack their IVX1 inputs in V6 before assembling and linking the original
process probe and init services. A separate V6 path builds, packages and
installs the original frame allocator, paging, heap, MMIO and framebuffer
core. The CPU probe extends that path with the original descriptor table
setup and kernel fault handler plus a guest-generated interrupt table.
The guest now builds and links the original PIT scheduler, early process
entry and termination, IPC, memory code, and the production admission gate.
Four guest-built images boot and cover normal CPL3 exit, two protection
faults, and a PIT timeout. The V6 packager now supports up to 18 KiB and
prepares the demonstrated 10,000-byte fault image for cold boot from its
own installed disk. Support the full kernel size through a bounded
transport for larger payloads. The guest-built scheduled-task kernel now runs a ring-3
workload with the original registry, scheduler, IRQ handlers, and
admission path. Its fixture implements only spawn and wait. Split and
build the production service dispatcher and its VFS and device
dependencies, then connect them to the full kernel entry path.
The native linker resolves two IVXO modules. A guest compiler emits IVX1
for the core Invariant task grammar, including typed functions, forward
calls, and scoped file I/O. The compiler uses two code pages from a V4
volume, separate 4 KiB source and output pages, and three pages for
compiler metadata. The compiler and linker still emit one-page images.
The native tools and the default loader and kernel build bootstrap through Clang.
Self-hosting still needs enough language and toolchain support
to build the system's own source and images.

Maintain the [owner-authorized execution design](OWNER-AUTHORIZED-EXECUTION.md)
when adding process or executable-memory entry points. The current kernel
gate resolves embedded spans to stable internal catalog slots and roles.
Volume programs start without a trusted role through the same admission
path in the console and desktop. Map the full admitted image as
read-execute and keep the writable stack and data non-executable. Keep
every new route and mapping in the architecture inventory. Before enabling owner approval, establish
authenticated artifact identity, durable policy with rollback protection,
and verified boot. Invariant Authority will also need a protected input
and display path. Record guest-built loader bytes and the wrapped boot
executable separately as the native toolchain advances. An enforcing
installation must authenticate the final release through its system-update
authority and verify the separately loaded kernel.

Verify that every scoped launch form reaches the same kernel decision and
releases its file handles after denial. As new execution routes are added,
exercise their rejection and cleanup in QEMU before exposing them in an
enforcing configuration. Scheduled launches now install grants before making
the task runnable. When adding strict launch decisions, use that boundary to
validate and consume a single-use authorization before publication.
Move scoped handle ownership changes into that commit section, or make them
reversible, before adding a policy check that can fail after task preparation.
Test policy revocation during preparation and reuse of the reserved resources
after a denied launch.

Preserve the boundary between writing a program and launching it as the
guest toolchain grows. A compiler with a writable destination can publish
new executable bytes there. A future enforcing loader must require approval
for those exact bytes, even if it previously admitted the compiler or a
different executable at the same path.

Only commit and push changes after their relevant checks have run. Record
the code commit verified by the tests in the tracker. The following
documentation-only commit can reference that exact SHA.
