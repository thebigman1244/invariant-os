# Invariant assembler

The host assembler converts a small Intel-style x86-64 subset into either
a standalone IVX1 or IVX2 executable or a relocatable IVXO object. The linker
combines IVXO objects into an IVX1 executable. Those tools run on host Python.
The guest assembler supports the same three output formats. Both assemblers
also have an opt-in headerless mode for the UEFI loader. Clang bootstraps
the guest tools and remains the default loader and kernel assembler.

## Run the example

From `independent/`:

```sh
python3 tools/build.py --console
python3 language/assembler.py language/examples/status.asm build/status.ivx
python3 tools/mkvolume.py build/status-volume.img build/status.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/status-volume.img
```

At the guest prompt, enter `run status.ivx`. The sample calls a subroutine
and checks the sum. The console reports `Exit status 0x0049` for 73.

A minimal standalone task:

```asm
.entry start
start:
    mov edi, 73
    mov eax, 1
    int 0x80
    ud2
```

The exit syscall reads the syscall number in RAX and the byte-sized exit
status in RDI. The trailing `ud2` traps if the exit call returns.

## Assemble inside Invariant OS

From `independent/`, bootstrap the native tool and put it beside the
assembly source on a V4 or V5 volume. The assembler itself uses two code
pages and nine private data pages. The target must already exist in the
console's writable directory. This example creates an empty target.

```sh
mkdir -p build/native-assembly-tree/notes
python3 tools/build_native_assembler.py build/native-assembly-tree/assembler.ivx
cp language/examples/status.asm build/native-assembly-tree/status.asm
: > build/native-assembly-tree/notes/status.ivx
python3 tools/mkvolume.py build/native-assembly.raw --tree build/native-assembly-tree --expanded
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/native-assembly.raw --export-volume build/native-assembly-saved.raw
```

At the prompt, enter `run assembler.ivx status.asm /notes/status.ivx`.
Status 0 confirms a saved result. Then enter `run /notes/status.ivx`
to run the generated image. The example exits with status 73.
Enter `exit` to publish the volume for a later boot.
The QEMU bundle also includes this preformatted volume at
`independent/build/examples/native-assembly.raw`. Use it with the same
console image and a new export path.


The guest assembler supports the instruction table below for standalone
IVX1 and IVX2. It accepts ASCII identifiers, spaces and tabs, LF and CRLF lines,
and both comment styles. It resolves forward and backward branches in
two passes. The source and completed IVX1 can each be up to 2,048 bytes,
with up to 64 labels. Start the source with `.object` to emit IVXO
instead of a standalone executable. Start with `.ivx2 3` to emit IVX2
with three private data pages. The count must be a single digit from
1 to 9. Include `.entry` as for IVX1. The guest reads up to 16,384 bytes
of IVX2 source and emits up to 16,384 bytes on V5. V4 files are limited
to 8,192 bytes. The guest saves up to 4,096 bytes
with a single-buffer replacement, and up to 8,192 bytes with an atomic
two-buffer replacement on a writable V4 or V5 volume. Larger output
requires a writable V5 volume and commits all slices together.
Status 1 indicates malformed or unresolved source or a size limit
failure during assembly. Status 2 indicates a source or output grant
or I/O failure. Rejections before the write transaction preserve the
existing output.

### Assemble with an explicitly granted include

Use `python3 tools/build_native_assembler.py --with-include assembler.ivx`
to build the V5 tool with include support. The main source may use one
active standalone `.include "path"` line with a direct file grant. The path
is absolute or relative to the volume root and uses the typed volume's
case-sensitive name rules.

Give the tool the matching file as the fourth argument to `run`, after
the main source and the output. The assembler verifies that the path
identifies that read handle, inserts the included bytes at the directive,
and assembles both files with shared labels and constants. The main file
selects IVX1, IVX2, IVXO, or raw output. The expanded input must fit the selected
mode's source limit. An absent or mismatched grant, malformed path, or
second active include causes an assembly failure before publication.

From `independent/` in the QEMU bundle, this V5 fixture includes constants
from the real boot ABI and an assembly helper.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-include-seed.raw --export-volume build/native-assembler-include-saved.raw
```

Enter `grant /notes` and
`run assembler.ivx main.asm /notes/include.ivx /boot/scoped-abi.inc`.
Then enter `run /notes/include.ivx` for exit status 73 and `exit` to
save the volume. On the host, supply the logical name and the local
file explicitly.

```sh
python3 language/assembler.py main.asm include.ivx --include /boot/scoped-abi.inc scoped-abi.inc
```

### Assemble the UEFI loader

The include-enabled guest assembler accepts the following wrapper as the
main source. Pack the original files at `/boot/uefi.s`, `/boot/abi.inc`, and
`/boot/serial.inc` using the source-pack workflow below.

```asm
.raw
.entry uefi_entry
.include "boot/uefi.s"
```

The `.raw` directive must be the first non-comment statement. The image
starts directly with code, and `uefi_entry` must be at byte zero. The
guest accepts up to 119 named constants in this mode. It can read and
write up to 16 KiB on V5. From a writable V5 console, grant `/notes` and
run `run assembler.ivx loader.asm /notes/loader.bin sources.pack`. The
output file must already exist. The equivalent host command is
`python3 language/assembler.py loader.asm loader.bin --raw --include-pack sources.pack`.

The result is the loader's machine code. Wrap it as an EFI application in
the guest using the native PE tool below. The normal build still defaults
to Clang.

The QEMU bundle contains the V5 inputs and a placeholder output file in
`build/examples/native-assembler-raw-loader-seed.raw`. Boot it from
`independent/` with the console image and a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-raw-loader-seed.raw --export-volume build/loader-saved.raw
```

After the assembly command succeeds, enter `exit` to save the volume.

### Wrap EFI inside Invariant OS

Bootstrap the native wrapper with
`python3 tools/build_native_pe.py build/native-pe.ivx`. Put it on a writable V5
volume alongside the assembler or an existing raw payload. The intended EFI
entry must be the first byte of position-independent x86-64 code. The
replacement file must already exist in the selected writable directory.

The bundle includes both tools, the original loader source pack, and
two placeholder output files in `build/examples/native-boot-chain-seed.raw`.
Boot that volume with the console image and a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-boot-chain-seed.raw --export-volume build/efi-saved.raw
```

At the prompt, enter the following commands.

```text
grant /notes
run assembler.ivx loader.asm /notes/loader.bin sources.pack
run native-pe.ivx /notes/loader.bin /notes/BOOTX64.EFI
exit
```

The wrapper reads up to 15,360 bytes through the input handle and publishes
the PE32+ image in one scoped replacement. Exit status 1 means the payload
was empty or too large. Status 2 reports a missing handle or an I/O failure.
The tool writes only the selected V5 file. EFI deployment and authentication
are separate operations. The QEMU regression places the exported EFI and
kernel bytes on a disposable disk using the host disk writer.

### Emit binary data from a scoped source pack

In raw mode, `.incbin "status.ivx"` appends the named pack member as exact
bytes. Use the same fourth argument to `run` as for a source pack. The
assembler searches only the granted pack, and inactive branches skip
the directive. Empty pack members emit zero bytes. The full output remains
subject to the 16 KiB V5 limit. Text `.include` retains its existing rules.

Raw metadata can use a label at the end of the image in size expressions
such as `.long image_end - uefi_entry`. All branch and RIP-relative targets
must resolve inside the image. This allows a guest program to emit an IVK1
size field calculated from the finished image.

### Assemble with multiple source dependencies

Give the same include-enabled assembler a source pack as its fourth `run`
argument to resolve multiple or nested `.include` directives. Every logical
path is relative to the volume root or starts with `/`. Include names resolve
only to members of the granted pack. The pack grants no access to a directory
or to files outside the pack, even if they share a member's logical name.

Build a pack by explicitly listing each logical path and local file. The
host assembler can use the same pack when building the same main source.

```sh
python3 tools/mkinclude.py includes.pack --file /boot/abi.inc boot/abi.inc --file /lib/helper.inc helper.inc
python3 language/assembler.py main.asm packed.ivx --include-pack includes.pack
```

On a writable typed volume, put `includes.pack` beside `main.asm` and
`assembler.ivx`, and create `/notes/packed.ivx` as the output target.
Enter `grant /notes` and
`run assembler.ivx main.asm /notes/packed.ivx includes.pack`.
The bundled `native-assembler-include-pack-seed.raw` uses `packed.asm`
as the main source. Its output returns status 73.

A pack holds up to 16,384 bytes and 32 explicitly named sources. The
assembler permits eight active include levels and 128 expansions. Repeated
includes after a previous expansion returns are permitted. Active cycles,
missing members, malformed packs, and expanded input larger than the
selected output mode's source limit fail before output replacement.

The pack begins with the eight-byte magic `INVINC01`, a 16-bit member
count, a reserved zero 16-bit field, and a 32-bit total file size. All
integers are little-endian. Each table entry contains four 16-bit fields
for the absolute path offset, path length, source offset, and source length.
After the table, each exact path and its source follow in order without
padding. Canonical absolute ASCII paths are strictly sorted by byte value.
Use the guest's ASCII assembly syntax for portable sources. Both assemblers
validate the pack on the first active include. The guest reads it through
the auxiliary handle at that point.

### Build a kernel unit in the guest

The include-enabled native assembler accepts `.kobject` as the first
statement for a relocatable IVKO kernel object. The supplied unit wrapper
uses the original `kernel/native.inc`, profile constants drawn from the
kernel sources, and the compiled status and overflow programs. Build its
source pack and bootstrap tools from `independent/`.

```sh
mkdir -p build
python3 tools/mkkernelpack.py build/kernel.pack
python3 tools/build_native_assembler.py --with-include build/assembler.ivx
python3 tools/build_native_kernel_linker.py build/kernel-linker.ivx
```

The assembler emits a bounded IVKO to an existing scoped destination.
On a writable V6 attachment it uses streamed replacement. On V5 it uses
the existing atomic replacement path. The native kernel linker can stream
its IVK1 output to V6. For small inputs it can also publish through V5.

The QEMU bundle includes `build/examples/native-ivko-chain-seed.raw`.
Boot the console with that seed and a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-ivko-chain-seed.raw --export-volume build/kernel-linked.raw
```

At the console assemble the original unit and the probe, then link and
export the image.

```text
grant /notes
run assembler.ivx kernel-unit.asm /notes/native.ivko kernel.pack
run assembler.ivx kernel-link-probe.asm /notes/peer.ivko kernel.pack
run linker.ivx /notes/peer.ivko /notes/kernel.bin /notes/native.ivko
exit
```

Each tool succeeds with exit status 0. The host can place the exact exported
kernel beside the bundled guest-built EFI on a disposable disk.

```sh
PYTHONPATH=tools python3 - <<'PY'
from pathlib import Path
from disk import write_disk
from volume_v6 import recover_volume

saved = recover_volume(Path("build/kernel-linked.raw").read_bytes()).snapshot
efi = Path("build/examples/native-boot-chain.efi").read_bytes()
write_disk(Path("build/linked-probe.raw"), efi, saved.lookup("/notes/kernel.bin").data, exclusive=True)
PY
python3 tools/run_qemu.py --image build/linked-probe.raw
```

The probe prints that the real `native_validate` accepted the valid IVX1
header and rejected the malformed header. Stop QEMU after the message.
The bundle also contains an installed copy built from the guest-linked
probe. Run `python3 tools/run_qemu.py --installed-disk build/installed/native-ivko-probe.raw`
to boot it without installer media.

The first object must contain a 16-byte IVK1 header template with the
entry at byte 16. The second input can be one entryless IVKO or an IVKB
archive of up to five entryless modules on V6. Each object supports 16
declared imports and exports combined and 256 near-call relocations.
Each input and the linked image can be up to 65,536 bytes. The V5
direct-pair path keeps inputs within 2,048 bytes each and the output
within 4,096 bytes.

The linker resolves external calls against unique exports across the
module set and fills the IVK1 image length and entry offset. It rejects
duplicate symbols, unresolved imports, and invalid relocation records
before publication. The hosted reference is
`python3 language/kernel_linker.py FIRST SECOND -o KERNEL.BIN`.
Choose an output file distinct from both inputs.

An IVKO version 1 stores a 28-byte little-endian header, then the payload,
named exports, named imports, and relocations. The header fields following
the four-byte magic are version, payload size, entry offset or
`0xffffffff`, and the three record counts. Exports store a four-byte
payload offset and a one-byte length before the ASCII name. Imports store
a one-byte length and the ASCII name. Each relocation stores its four-byte
payload offset and four-byte import index. Relocations are ordered and refer
to zero-filled signed relative displacements of near `call` instructions.
The producer supplies instruction boundaries and callable target addresses.
IVX and IVXO loaders retain their existing formats.

### Relocate kernel addresses and sizes

Start a typed relocation object with `.kobject2`. It uses the same IVKO
header and symbol records with version 2. Mixed V1 and V2 members can
share a V6 IVKB archive. The V1 `.kobject` format still supports external
near calls.

In V2, `.long target_end - target_start` records a signed difference
when either term is imported. Two local symbols are resolved during
assembly. `lea r64, [rip + symbol]` can use an imported symbol. A V2
object can export its endpoint, and the headed object can export offset
zero as the image base. Both boundaries can be used in address
computations. They are invalid branch targets.

Each eight-byte V2 relocation holds a 16-bit field offset, an 8-bit kind,
an 8-bit flag field, and two 16-bit operands. Kind 0 is a near call.
Kind 1 is a signed difference. Kind 2 is a 64-bit RIP-relative LEA.
Kind 3 is a near jump and kind 4 is a near conditional jump. The
`--kernel` assembler emits kinds 3 and 4 for direct branches to imports.
For instruction relocations, flags and the second operand are zero and
the first operand is an import index. A difference uses flag bits 0 and
1 to mark which operands refer to imports. Each other operand is a local
payload offset. Unused flag bits are zero. Instruction relocations are
relative to the end of their four-byte fields. Difference records
store exactly the signed first address minus the second.

The linker accepts up to 28 imports and exports combined and 256
relocations per V2 module. It checks the full instruction footprint,
zero-filled relocation fields, bounded references, and output size
before publishing a replacement. The examples
`kernel-relocation-probe.asm` and `kernel-relocation-target.asm`
exercise these records alongside the original V1 serial object.

### Build and boot the launch catalog in the guest

The allow and deny probes use the same production `kernel/launch.inc`.
The guest assembles the catalog, probe entry, native validator, serial
routines, original process probe, and four init services. All eight
active catalog payloads are built from source. The guest compiler
generates the status and overflow IVX1 programs. The pack writer fills
those two empty slots before assembly.
A separate runtime check places the exact guest-built process and
service bytes into the bootstrap kernel and runs them under the
production scheduler.

From `independent/` in the QEMU bundle, open the allow seed. Use
`native-launch-deny-seed.raw` to build the deny profile.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-launch-allow-seed.raw --export-volume build/kernel-linked.raw
```

```text
grant /notes
run compiler.ivx status.iv /notes/status.ivx
run compiler.ivx overflow.iv /notes/overflow.ivx
run pack-slot.ivx kernel.pack /notes/first.pack /notes/status.ivx
run pack-slot.ivx /notes/first.pack /notes/complete.pack /notes/overflow.ivx
run assembler.ivx head.asm /notes/head.ivko /notes/complete.pack
run assembler.ivx unit.asm /notes/unit.ivko /notes/complete.pack
run assembler.ivx validator.asm /notes/validator.ivko /notes/complete.pack
run assembler.ivx serial.asm /notes/serial.ivko /notes/complete.pack
run assembler.ivx process.asm /notes/process.ivko /notes/complete.pack
run assembler.ivx init.asm /notes/init.ivko init.pack
run bundler.ivx /notes/unit.ivko /notes/pair.ivkb /notes/validator.ivko
run bundler.ivx /notes/pair.ivkb /notes/trio.ivkb /notes/serial.ivko
run bundler.ivx /notes/trio.ivkb /notes/quad.ivkb /notes/process.ivko
run bundler.ivx /notes/quad.ivkb /notes/modules.ivkb /notes/init.ivko
run linker.ivx /notes/head.ivko /notes/kernel.bin /notes/modules.ivkb
exit
```

The native compiler publishes an IVX1 of up to 4 KiB with a scoped V6
replacement. It also supports the existing V5 writer. Use
`python3 tools/mkkernelpack.py --full-serial --empty-ivx build/kernel.pack`
to prepare a base pack with empty IVX1 slots.
`python3 tools/build_native_pack_ivx_slot.py build/pack-slot.ivx`
builds the slot writer. The tool accepts only the scoped `/notes/status.ivx` and `/notes/overflow.ivx` inputs.
It requires an empty matching member, validates the entire canonical
pack, and publishes to a distinct file. The limit is 16 KiB per pack.

Use the IVK1 disk command above to boot the exported `kernel.bin`. The
probe prints which profile passed. The bundle also includes the allow
probe on a guest-packaged and natively installed disk.

```sh
python3 tools/run_qemu.py --installed-disk build/installed/native-launch-probe.raw
```

### Link a kernel module bundle in the guest

The V6 bundle workflow assembles the original `kernel/native.inc` and
`boot/serial.inc` as separate objects. A third module supplies the IVK1
header and probe entry. A support module supplies fail-closed definitions
for the validator unit's process and memory imports. QEMU exercises all
four original serial exports and calls the original executable validator.

Use the bundled `build/examples/native-ivkb-seed.raw` with the console and
a new export path. To prepare tools for another volume, build the
include-enabled assembler and kernel linker as above, then run
`python3 tools/mkkernelpack.py --full-serial build/kernel.pack` and
`python3 tools/build_native_kernel_bundler.py build/bundler.ivx`.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-ivkb-seed.raw --export-volume build/kernel-linked.raw
```

```text
grant /notes
run assembler.ivx head.asm /notes/head.ivko kernel.pack
run assembler.ivx unit.asm /notes/native.ivko kernel.pack
run assembler.ivx serial.asm /notes/serial.ivko kernel.pack
run assembler.ivx process.asm /notes/process.ivko kernel.pack
run assembler.ivx init.asm /notes/init.ivko init.pack
run bundler.ivx /notes/native.ivko /notes/pair.ivkb /notes/serial.ivko
run bundler.ivx /notes/pair.ivkb /notes/modules.ivkb /notes/support.ivko
run linker.ivx /notes/head.ivko /notes/kernel.bin /notes/modules.ivkb
exit
```

The same IVK1 disk command above boots this export. The probe prints
`0123456789abcdef` through the original serial routines in addition to the
validator result.
The bundled native installation boots that same probe with
`python3 tools/run_qemu.py --installed-disk build/installed/native-ivkb-probe.raw`.

IVKB version 1 has a 16-byte little-endian header with magic, version,
member count, and total file length. A directory of eight-byte records
gives the absolute offset and length of each contiguous IVKO member.
One to five members consume the file exactly. The bundler can combine
two entryless IVKO files or append one entryless IVKO to an existing
IVKB. It checks the bound, directory, and member headers before opening
a V6 replacement transaction. The linker checks complete object records
and resolves symbols. For each append, provide a distinct existing
destination within the write scope.

### Build the privileged memory probe

The `--kernel` assembler profile accepts larger IVKO v2 objects up to
16 KiB and the privileged instruction forms used by the frame allocator,
paging, MMIO, and framebuffer routines. It supports scoped include packs
and conditional assembly. Use `--with-include` for workflows that need
source macros. Both profiles use the existing IVX2 page limits. In
`.kobject2`, `.set size, end - start` can define a layout constant from two
local labels already measured in the object. Use `offset size` for a
numeric operand. Layout constants are resolved during assembly, after
include expansion and its conditionals.
Build the kernel profile with
`python3 tools/build_native_assembler.py --kernel build/kernel-assembler.ivx`.

From `independent/` in the QEMU bundle, open the V6 seed. The seed
contains the original kernel sources in scoped packs and the guest-built
EFI loader for the packaging step.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-privileged-seed.raw --export-volume build/privileged-saved.raw
```

```text
grant /notes
run assembler.ivx head.asm /notes/head.ivko memory.pack
run assembler.ivx frames.asm /notes/frames.ivko memory.pack
run assembler.ivx paging.asm /notes/paging.ivko paging.pack
run assembler.ivx heap.asm /notes/heap.ivko memory.pack
run assembler.ivx display.asm /notes/display.ivko display.pack
run assembler.ivx serial.asm /notes/serial.ivko display.pack
run bundler.ivx /notes/frames.ivko /notes/pair.ivkb /notes/paging.ivko
run bundler.ivx /notes/pair.ivkb /notes/three.ivkb /notes/heap.ivko
run bundler.ivx /notes/three.ivkb /notes/four.ivkb /notes/display.ivko
run bundler.ivx /notes/four.ivkb /notes/five.ivkb /notes/serial.ivko
run linker.ivx /notes/head.ivko /notes/kernel.bin /notes/five.ivkb
run native-disk.ivx BOOTX64.EFI /notes/INSTALL.BIN /notes/kernel.bin
exit
```

The guest-built image can initialize page tables, create and tear down
private user mappings, run the original heap checks and render the
original GOP calibration. The probe halts after reporting success.
Follow the [V6 installation workflow](../docs/INSTALLATION.md#install-the-privileged-memory-probe)
to boot the packaged image from an installed disk.

### Build the CPU probe

The CPU seed uses the same kernel assembler, bundler, linker, and disk
packager. It also contains `vector-table.ivx`, which reads a 16-byte
`IVCV` manifest with version, slot width, and exception error-code mask.
The tool emits all 256 vector slots and one external jump to the common
handler. The manifest in the seed uses the layout from
`kernel/cpu-layout.inc`.

Run the read-only CPU probe shipped in the QEMU bundle from
`independent/`.

```sh
python3 tools/run_qemu.py --installed-disk build/installed/native-cpu.raw
```

The probe exercises the original panic handler and intentionally halts
after printing page fault vector 14. Press Ctrl+C to close QEMU.
Use the [CPU test](../tests/native_cpu_qemu.py)
for the full V6 build sequence, including the separate interrupt-return
probe.

### Build the early process probe

The QEMU bundle contains `build/examples/native-process-seed.raw` and
the four linked IVK1 images. The test builds the early process probe
against the original PIT scheduler, IPC, paging, and launch admission
sources. The seed uses a catalog containing the early process template.
Run `python3 tests/check.py --evidence-dir build/evidence` from
`independent/` to replay the guest build and four direct boots. The
[process fixture](../tests/native_process_qemu.py) specifies the console
commands, exact frame checks, and expected outcomes. The
[installer workflow](../docs/INSTALLATION.md#install-the-guest-built-process-probe)
boots the fault profile from the disk written by the native installer.

### Build the scheduled-task kernel

The scheduled-task seed contains the original task registry, scheduler
control, saved-frame handlers, paging, and CPU sources. The guest builds
five archive members and a headed probe, links a 12,094-byte IVK1 image,
and writes the installer payload in the same V6 session. Build inputs
are in `build/examples/native-scheduled-seed.raw` in the QEMU bundle.
The [verification fixture](../tests/native_scheduled_qemu.py) records
the console commands and checks exact linkage and native installation.
The [installed probe](../docs/INSTALLATION.md#boot-the-installed-scheduled-task-probe)
runs the scheduler workload directly.

### Run the two-page example

From `independent/` in the QEMU bundle, start the console with the
preformatted V4 volume and a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-wide-assembly.raw --export-volume build/native-wide-assembly-saved.raw
```

Enter `run assembler.ivx wide.asm /notes/wide.ivx`. The assembler writes
the complete 8,192-byte image in one commit. Enter
`run /notes/wide.ivx` to call from the second code page into the first.
It exits with status 73. Enter `exit` to publish the volume.

### Run the four-page example

From `independent/` in the QEMU bundle, start with the V5 example volume
and choose a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-v5-seed.raw --export-volume build/native-assembler-v5-saved.raw
```

Enter `run assembler.ivx four.asm /notes/four.ivx` to assemble a
16,384-byte source and publish a 16,384-byte executable. Enter
`run /notes/four.ivx` to start on the fourth code page and call helpers
on the first page and at the end of the image. It exits with status 73. Enter `exit`
to save the updated volume.

### Run the console table example

From `independent/` in the QEMU bundle, boot the writable copy of the
V4 example volume.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-data-seed.raw --export-volume build/native-assembler-data-saved.raw
```

Enter `run assembler.ivx data.asm /notes/data.ivx` to assemble the program,
then enter `run /notes/data.ivx`. The program uses the console's relative
offset table to read values through all eight entries and exits with
status 73. Enter `exit` to save the updated volume.

### Run the console string example

From `independent/` in the QEMU bundle, start the console with the V4
string fixture and a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-strings-seed.raw --export-volume build/native-assembler-strings-saved.raw
```

Enter `run assembler.ivx strings.asm /notes/strings.ivx`, then
`run /notes/strings.ivx`. The program reads and checks the original
console usage, newline, and erase bytes and exits with status 73.
Enter `exit` to save the updated volume.

## Source and instructions

Write one instruction or directive per line with destination first. A label
may be on its own line or before an instruction or directive. Labels are case-sensitive
ASCII names starting with a letter or underscore, followed by letters,
digits, or underscores. Local labels may instead start with uppercase
`.L` followed by a letter, digit, or underscore. They can name entries,
branch targets, and RIP-relative targets within their own module.
`.global`, `.extern`, and `.equ` use plain names. Supported register
names are reserved. Mnemonics and registers are case-insensitive.
A hash or semicolon outside a quoted string starts a comment to the end of the line.
Operands are comma-separated.

A standalone program declares exactly one `.entry name` with a defined
label. Labels bind to the current output offset. A label at the end of
the file is invalid. Put the entry label before its first instruction.

In a standalone source, `.zero expression` emits that many zero bytes.
The expression accepts earlier `.equ` constants and the same checked
arithmetic. The count must be nonnegative and fit within the executable
limit. Use it for reserved data before or between instruction sequences.

Standalone sources can also use `.byte`, `.word` (or `.short`),
`.long`, and `.quad` to write lists of 1-, 2-, 4-, and 8-byte
little-endian integers. Each operand is a checked constant expression.
The smaller widths accept values from their signed minimum through
their unsigned maximum. Eight-byte values use the signed 64-bit
expression range. A `.long` operand can also be the difference between
two bare labels in the same source. Both labels may be defined later,
and the result is a signed 32-bit displacement from the explicitly
named base. When both names are earlier `.equ` constants, the operand
uses their constant values.

```asm
.Ltable:
    .long first - .Ltable, second - .Ltable
```

IVXO modules contain instructions and their relocations. These raw data
directives are available in standalone IVX1 and IVX2.

In standalone sources, `.ascii` and `.asciz` take a comma-separated
list of one or more double-quoted literals. An empty literal is valid.
`.ascii` emits the literal bytes. `.asciz` adds a zero byte after each
literal. Use printable ASCII, or escapes `\b`, `\f`, `\n`, `\r`, `\t`, `\\`, or `\"`.
Punctuation inside a literal is part of its data. Each directive stays
on one physical line and is subject to the executable size limit.

Branches can refer to labels defined earlier or later in the file. Each
direct branch uses a signed 32-bit displacement from the end of the
instruction.

Operands can use the 8-, 16-, 32-, and 64-bit general-purpose registers.
This includes the low-byte names `spl`, `bpl`, `sil`, and `dil`,
and the extended forms `r8b` through `r15b`, `r8w` through `r15w`,
`r8d` through `r15d`, and `r8` through `r15`. Register pairs must
have the same width. The high bytes `ah`, `ch`, `dh`, and `bh`
are available when no operand or address needs a REX prefix.

| Instructions | Operands |
| --- | --- |
| `mov` | Two registers of the same width, a register and a memory operand in either order, or a register or qualified memory destination and an immediate |
| `cmp` | Two registers of the same width, a register and a memory operand in either order, or a register or qualified memory destination and an immediate |
| `lea` | A 32-bit or 64-bit destination register and a memory operand |
| `add`, `sub`, `and`, `or`, `xor`, `test` | Two registers of the same width, or a register or qualified memory destination and an immediate |
| `inc`, `dec` | One register or explicitly sized memory operand |
| `shl`, `sal`, `shr`, `sar` | A register or explicitly sized memory destination, with a literal or named count or `cl` |
| `movzx`, `movsx` | A wider register destination and a byte or word source. A memory source needs an explicit size. |
| `movsxd` | A 64-bit register destination and a 32-bit register or memory source |
| `push`, `pop` | One 64-bit register |
| `jmp`, `call`, `je`, `jne`, `jl`, `jle`, `jg`, `jge`, `jb`, `jbe`, `ja`, `jae`, `jo`, `jno`, `js`, `jns`, `jp`, `jnp` | A direct label |
| `int` | The syscall vector `0x80` as a literal or named constant |
| `ret`, `nop`, `ud2` | None |

`jl`, `jle`, `jg`, and `jge` test signed order. `jb`, `jbe`, `ja`, and
`jae` test unsigned order. `jo` and `jno` test overflow. `js` and
`jns` test the sign flag. `jp` and `jnp` test parity. `inc` and
`dec` leave the carry flag unchanged.

Machine-instruction shift counts accept values from 0 through 255.
The CPU uses the low six bits for a 64-bit destination and the low five
bits for other widths. The assembler uses the compact opcode for a
literal or named count of one. Shifts at an explicit RIP-relative
memory destination include any trailing count byte in the displacement base.

Literals use decimal or the `0x` hexadecimal prefix with an optional sign.
An N-bit destination accepts values from `-(2**(N - 1))` through `2**N - 1`.
Negative values are stored in two's complement. Arithmetic and stack use
follow x86-64 behavior and are the assembly programmer's responsibility.

For arithmetic, bitwise operations, comparisons, and `test`, an
immediate can be a literal or an earlier constant. Destinations up to
32 bits accept signed or unsigned values of their width. A 64-bit
destination accepts a signed 32-bit value that the CPU sign-extends.
The assembler emits an 8-bit ALU immediate when sign extension produces
the same operand, and otherwise emits the full immediate. `test` and
memory-immediate `mov` always use a full immediate of 8 bits for a byte,
16 bits for a word, or 32 bits for a dword or qword.

### Named constants

Use `.equ NAME, expression` before referencing a constant. Both assemblers
accept up to 56 definitions per source file. Names are case-sensitive, use
up to 63 ASCII letters, digits, or underscores, and start with a letter or
underscore. Supported register names and `rip` are reserved. Constants
occupy a separate namespace from instruction labels and IVXO symbols.

The operators below are listed from highest to lowest precedence. Operators
at the same precedence evaluate from left to right. Parentheses can be nested
up to eight levels.

| Operators | Meaning |
| --- | --- |
| `*`, `/` | Multiply and divide. Division truncates toward zero. |
| `+`, `-` | Add and subtract. |
| `<<`, `>>` | Shift left and arithmetic shift right. Counts range from 0 to 63. |
| `&` | Bitwise AND. |
| `\|` | Bitwise OR. |

Each literal and intermediate result must fit a signed 64-bit integer.
A decimal or hexadecimal literal can carry an attached sign at the start of
an expression or group. For example, `12 / (-3)` gives `-4`. Earlier
constants can appear in any term. Division by zero and arithmetic overflow
are source errors.
Profiles declared with `.ivx2` or `.object` still begin with that directive.

```asm
.equ PAGE_BYTES, 1 << 12
.equ FIRST_PAGE, 0x40004000
.equ SECOND_PAGE, FIRST_PAGE + PAGE_BYTES
.equ EXIT_TASK, 1
.equ SYSCALL_VECTOR, 0x80
.entry start
start:
    mov r12, FIRST_PAGE
    lea r13, [r12 + PAGE_BYTES]
    mov r14, SECOND_PAGE
    mov edi, 73
    mov eax, EXIT_TASK
    int SYSCALL_VECTOR
    ud2
```

A named value uses the same operand bounds as a literal. Names can replace
the immediate in the instructions above and the final displacement in a
base-register address. RIP-relative operands still reference instruction
labels or IVXO imports.

### Conditional assembly

The hosted assembler and the guest tool built with `--with-include`
support `.if`, `.elseif`, `.else`, and `.endif`. The expression in an
`.if` or `.elseif` selects a branch when it evaluates to a nonzero value.
Both directives and `.equ` accept logical `!`, `&&`, and `||`, plus signed
comparisons `==`, `!=`, `<`, `<=`, `>`, and `>=`. Unary `!` binds to its
operand first. After the arithmetic and bitwise operators, precedence is
comparisons, then `&&`, then `||`. A comparison returns `-1` for true or
`0` for false, and a logical operator returns `1` or `0`. Use parentheses
or a logical operator between comparisons. Parentheses and consecutive
unary negations each have an eight-level limit.

The assembler evaluates both operands of logical operators in a selected
expression. An undefined constant or division by zero in either operand
fails assembly. Raw data and `.zero` expressions keep the arithmetic
grammar. Use a named `.equ` value to emit a logical result as data.

`.ifdef NAME` and `.ifndef NAME` test whether an earlier active `.equ`
defined the named constant. Conditional directives occupy their own lines.

```asm
.equ DATA_BYTES, 4096
.if DATA_BYTES > 4096
    .error "buffer exceeds one page"
.endif
```

The assembler selects the first true alternative in each block. It checks
the directive structure in inactive branches and evaluates expressions and
assembles statements only where active. Blocks can nest up to 16 levels.
An active `.error` with a quoted message fails assembly. Put `.ivx2 3`
or the guest's `.object` directive before any conditional in the main source.

The assemblers resolve includes only in active branches. An inactive
`.include` can be absent, cyclic, or malformed without using a file grant.
The physical source still counts toward the source size limit. Conditional
state and selected `.equ` definitions continue across file boundaries, so
an included configuration can select a later dependency.

From `independent/` in the QEMU bundle, boot the filesystem guard example.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-assembler-conditionals-seed.raw --export-volume build/conditionals-saved.raw
```

Enter `grant /notes`, then `run assembler.ivx conditionals.asm /notes/conditional.ivx`.
Run `/notes/conditional.ivx` with the `run` command to see exit status 73.
Enter `exit` to save the volume for a cold boot.

The QEMU bundle also includes `build/examples/native-assembler-logic-seed.raw`.
Use it in the same launcher command with a fresh export path. Enter `grant /notes`
and `run assembler.ivx desktop.asm /notes/logic.ivx`, then `run /notes/logic.ivx`
to see status 73 from the example's desktop-profile constants.

For the selected-include example, boot `build/examples/native-assembler-active-includes-seed.raw`
with a fresh export path. Enter `grant /notes`, then
`run assembler.ivx profile.asm /notes/active.ivx selection.pack` and
`run /notes/active.ivx`. The result returns status 73.

### Assembly macros and indirect calls

The hosted assembler and the guest tool built with `--with-include` accept
`.macro NAME` and `.endm` around a block of instructions. Define a macro
before the first use. Declare up to four comma-separated parameter names and
write `\parameter` in the body where an argument belongs. Invoke the macro on
its own line with comma-separated register names, symbols, or integer literals.
The assembler matches macro and parameter names case-sensitively.

The assembler accepts up to eight definitions, 128 expansions, and 512 bytes
per expansion. A body can use supported instructions. Labels, directives,
nested definitions, and macro invocations inside the body are outside this
subset. Use a separate line for any label before a macro invocation.

Standalone IVX1 and IVX2 can use a near indirect `call qword ptr [base + offset]`
with a 64-bit base and an optional signed numeric or `.equ` displacement.
IVXO continues to use its existing direct calls and relocations.

The QEMU bundle ships `build/examples/native-assembler-boot-macro-seed.raw`.
Boot it with a fresh export path, enter `grant /notes`, and run
`run assembler.ivx boot-macro.asm /notes/boot-macro.ivx`. Then enter
`run /notes/boot-macro.ivx` for status 73. The example uses the original
UEFI `checked_call` macro with simulated method tables in guest memory.

### Standalone image alignment

The hosted assembler and the guest tool built with `--with-include` support
`.p2align exponent[, fill[, max_skip]]` and `.balign bytes[, fill[, max_skip]]`
in IVX1 and IVX2. Offsets include the executable header. The exponent can
be 0–12, and the byte alignment can be a power of two through 4096. A zero
byte alignment leaves the offset unchanged.

The optional fill is an unsigned byte. Omitted fill and `0x90` use x86 NOP
sequences. A positive maximum skip suppresses padding when the required
bytes exceed it. Use `,, max_skip` to keep the default fill. Operands may
use earlier constants and arithmetic. Padding shares the executable's
output budget.

The bundle's `build/examples/native-assembler-alignment-seed.raw` contains
the original boot-table directives. Boot with a fresh export path, enter
`grant /notes`, then run `run assembler.ivx alignment.asm /notes/aligned.ivx`
and `run /notes/aligned.ivx` for status 73.

### Memory operands

Write a 64-bit base register in brackets. You can add a 64-bit index
register with scale 1, 2, 4, or 8. Omit the scale for 1. A final plus or
minus displacement can use a literal or an earlier constant and must fit
a signed 32-bit integer. The register operand
determines the operation's width. An explicit `byte ptr`, `word ptr`,
`dword ptr`, or `qword ptr` must match it. R12 can be an index.
RSP can serve only as a base. Every
general register address needs a base. The separate `[rip + label]` form
accepts a case-sensitive local label or a declared IVXO import. The
assembler selects the shortest valid encoding and the linker checks
instruction boundaries before resolving relocations.

When the source is an immediate, qualify the memory destination with
`byte ptr`, `word ptr`, `dword ptr`, or `qword ptr`. These instructions
accept the base-register and RIP-relative addressing forms above. In a
RIP-relative instruction, the displacement is measured from the end of
the instruction, including the immediate. The symbol must name an
instruction label or an IVXO import.

```asm
mov rax, [r13]
mov qword ptr [rsp - 8], rax
cmp eax, dword ptr [r12 + 128]
lea rsi, [r12 + 4096]
mov edx, dword ptr [r13 + rcx * 4]
lea r8, [rbp + r12 * 8 - 128]
lea r13, [rip + status_address]
mov qword ptr [r12 + 8], 0
cmp dword ptr [r13 + r9 * 4], 73
test dword ptr [r15 - 128], 0x80000000
mov word ptr [r12 + 8], 1
cmp byte ptr [r13], 0xff
cmp byte ptr [rip + status_address], 0xc3
```

The conditional aliases `jz`, `jnz`, `jc`, `jnc`, `jpe`, and
`jpo` encode the same branches as `je`, `jne`, `jb`, `jae`, `jp`,
and `jnp`.

The [page copy example](examples/copy-page.asm) uses memory operands to
copy up to 4 KiB between two private data pages. It receives its source
and destination through scoped file handles. The QEMU bundle includes
`build/examples/native-memory-copy.raw`. Attach it as a writable copy
using the console image and a new export path, then run these commands.

```text
run assembler.ivx copy.asm /notes/copy.ivx
run /notes/copy.ivx short.bin /notes/result.bin
exit
```

The [record sum example](examples/sum-records.asm) uses scaled-index
loads to sum up to one page of unsigned 32-bit little-endian values. It
writes one unsigned 64-bit little-endian result and rejects a trailing
partial record. Attach the bundled `build/examples/native-indexed-sum.raw`
as a writable V4 volume, then enter these commands.

```text
run assembler.ivx sum.asm /notes/sum.ivx
run /notes/sum.ivx numbers.bin /notes/result.bin
exit
```

## Assemble and link modules in the guest

To produce IVXO, put `.object` on the first nonempty, noncomment line.
Then use the same `.global` and `.extern` directives as the host
assembler. An object may declare an entry point. Exactly one object
in the link must declare it.

From `independent/`, create a typed volume with both tools and both
source files.

```sh
mkdir -p build/native-link-tree/notes
python3 tools/build_native_assembler.py build/native-link-tree/assembler.ivx
python3 tools/build_native_linker.py build/native-link-tree/linker.ivx
{ printf '.object\n'; cat language/examples/linked-main.asm; } > build/native-link-tree/main.asm
{ printf '.object\n'; cat language/examples/linked-add.asm; } > build/native-link-tree/add.asm
: > build/native-link-tree/notes/main.ivo
: > build/native-link-tree/notes/add.ivo
: > build/native-link-tree/notes/linked.ivx
python3 tools/mkvolume.py build/native-link.raw --tree build/native-link-tree --expanded
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/native-link.raw --export-volume build/native-link-saved.raw
```

In the guest, assemble the two modules, link them, and run the result.

```text
run assembler.ivx main.asm /notes/main.ivo
run assembler.ivx add.asm /notes/add.ivo
run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/add.ivo
run /notes/linked.ivx
exit
```

The linker reads the two input objects in the order given, with the
output path between them. Each object and the final image can be up to
2,048 bytes. Status 0 means the guest saved the linked image. Status 1
means invalid objects or an unresolved link, and status 2 means a grant
or I/O failure. Invalid input preserves the previous output. The sample
executable exits with status 73. The QEMU bundle includes the
preformatted example at `independent/build/examples/native-link.raw`.

### Link the RIP-relative example

The [entry module](examples/rip-main.asm) locates and calls an imported
routine. The [second module](examples/rip-status.asm) returns its own
address. The program compares the two addresses and exits with status 73
when they agree. The QEMU bundle includes
`build/examples/native-rip-link.raw`. Attach it as a writable V4 volume
and enter these commands.

```text
run assembler.ivx main.asm /notes/main.ivo
run assembler.ivx status.asm /notes/status.ivo
run linker.ivx /notes/main.ivo /notes/linked.ivx /notes/status.ivo
run /notes/linked.ivx
exit
```

## Assemble and link multiple modules on the host

Use `--object` for modules. Declare a defined label with `.global name` to
export it. Declare `.extern name` to branch to a global label in another
module. Other labels are local to their module. Exports and imports are
case-sensitive, and each import requires a matching export. A module may
declare one local `.entry name`. Exactly one linked module supplies it.
Modules are laid out in the order given to the linker.

Run these commands from `independent/`.

```sh
python3 tools/build.py --console
python3 language/assembler.py --object language/examples/linked-main.asm build/main.ivo
python3 language/assembler.py --object language/examples/linked-add.asm build/add.ivo
python3 language/linker.py -o build/linked.ivx build/add.ivo build/main.ivo
python3 tools/mkvolume.py build/linked-volume.img build/linked.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/linked-volume.img
```

At the console, enter `run linked.ivx`. The entry module passes 70 and 3
to a separately assembled function and exits with the returned sum,
`Exit status 0x0049`. The guest loads only the linked IVX1 executable.
Run `python3 tests/linker_qemu.py` to verify both module orders in QEMU.

### IVXO version 1

All integers are little-endian. The header contains `IVXO` (four bytes),
followed by six unsigned 32-bit fields. In order, they are version 1, code
byte count, entry offset or `0xffffffff`, export count, import count and
relocation count. The header is followed by the blocks below.

| Block | Contents |
| --- | --- |
| Code | The declared number of instruction bytes in the supported subset |
| Exports | Code offset as a u32, name length as a u8 and the ASCII name bytes |
| Imports | Name length as a u8 and the ASCII name bytes |
| Relocations | Offset of the four-byte displacement and zero-based import index, each a u32 |

Offsets are relative to the module's code. Assembly resolves local
branches and RIP-relative memory references to instruction labels. External
references in both forms use the same rel32 records. The linker checks
instruction boundaries, requires one relocation and a zero placeholder
for each external displacement, and patches it relative to the end of the
instruction. An object can contain
up to 256 exports, 256 imports and 816 relocations. Export and import names
contain 1–63 bytes. An object is limited to 65,536 bytes, and a link accepts
up to 64 objects.

## Image limits

The host assembler accepts up to 65,536 source characters. The IVX1
header and code fit in one 4,096-byte page. The IVX2 header and code fit
within 16,384 bytes. Both headers record the selected entry's byte offset
from the start of the file. The IVX2 header also records the requested
private data page count. V4 typed volumes hold files up to 8,192 bytes,
V5 typed volumes hold files up to 16,384 bytes, and flat volumes hold
files up to 512 bytes. Failed assembly or linking leaves an existing
output file intact.

Volume IVX1 programs have one zeroed 4,096-byte data page at
`0x40004000`. IVX2 programs receive the declared number starting at
the same address. The pages are private, writable, and non-executable. Compiler-generated operand stacks and locals
continue to use the separate stack page.
