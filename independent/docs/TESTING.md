# Testing Invariant OS

Run these commands from `independent/` with Python 3.10 or newer and Clang's integrated x86-64 assembler available on `PATH`. VM checks also need `qemu-system-x86_64` and a matching pair of non-Secure-Boot x64 OVMF code and variable-template files.

```sh
python3 -m compileall -q tools tests language
python3 -m unittest discover -s tests
python3 tools/build.py
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

The runner looks for bundled firmware near QEMU and for the common 4 MiB OVMF pair on Linux. To select a different pair, pass `--firmware-code PATH --firmware-vars PATH` or set `INVARIANT_OVMF_CODE` and `INVARIANT_OVMF_VARS`. Use `--qemu PATH` for an alternate QEMU executable and `--timeout SECONDS` on a slower host. `python3 tests/check.py --build-only` runs the deterministic build and disk structure checks without starting QEMU.

## Coverage

| Check | What it exercises |
| --- | --- |
| Host unit tests | Compiler syntax, stack types at branch joins, resource limits, native jump targets, generation selection, and malformed volume handling |
| Clean builds | Byte equality for the EFI loader, kernel, and raw image. Protective MBR and both GPT copies. |
| Boot and kernel | 256 MiB and 512 MiB boots, malformed or missing kernel rejection, exception handling, memory protection, scheduling, IPC, and resource reclamation |
| Storage | Virtio I/O, CRC and capability checks, recovery from incomplete generations, and persistence after a fresh VM boot |
| Native UEFI installer | Sparse payload checks, byte-identical installed image, cold boot without installer media, durable updates, and malformed payload or unsafe target rejection without writes |
| Virtual disk installation | Single Virtio boot disk, native edits and copied IVX1 after a cold boot, clean export, interruption and destination collision, GPT repair on the copy, conflicting geometry denial, and previous generation fallback |
| Console | UART commands, headless operation, PS/2 keyboard input, framebuffer output, and isolated IVX1 launch |
| Volume launch policy | Separate build denies valid IVX1 at startup and at `run`, retains file reads and the built-in editor, and reaches clean idle |
| Built-in launch catalog | Profile 32 checks exact embedded spans, assigned roles, absent and unknown IDs, and the reserved init PID. Console fixtures verify denial of built-in authority to a volume program. |
| PS/2 input | Profile 22 verifies keyboard events. Profile 24 verifies relative mouse movement, button press and release, interleaved keyboard input, and ordinary-task denial. |
| Graphical pointer | QMP movement, corner clipping, exact pixel restoration over console output, keyboard input, and a no-VGA regression |
| Compiled conditionals | Native IVX1 execution of a nested conditional from the serial and headless console fixtures, including an unselected overflow path |
| IVX1 assembler | Host encoding and validation tests, assembled program execution in both graphical and headless console fixtures, and separate native runs for selected assembly paths |
| IVXO linking | Host symbol and relocation checks, failed-output preservation, and a native call across both independently assembled module orders |
| Typed locals | Native execution of immutable local bindings in both branch paths and an overflowing branch |
| Typed functions | Nested functions, branch selection, function reuse, typed results and overflow in native IVX1, plus host recursion and stack-limit checks |
| Native editor | Foreground PS/2 input, one-step undo for append, replacement, and deletion, failed edits preserving undo, read-only denial, and ordinary IVX1 children lacking terminal access |
| Full-page editor | Exact 4,096-byte CRLF document, replacement, undo and cold-boot persistence on one installed disk, with rejected oversized edits, a save without enough sectors, and the flat 512-byte limit |
| V5 editor | Edit and save an exact 16 KiB assembly source on an installed disk, preserve CRLF and tabs, undo after rejected growth, save an empty typed file, then assemble and cold-boot the result |
| Private IVX1 data | Writes at both ends of the data page, zero initialization across launches, an NX instruction-fetch fault, and a clean relaunch after the fault |
| IVX2 data pages | Malformed header rejection, exact page count, fresh zeroed pages, NX, unchanged file rights, and the IVX1 guard |
| Data page validation | Profile 33 checks exact-page copies, NX page-table entries, independent task frames, complete rejection of invalid spans, and allocation rollback |
| Binary copy | Exact 512-byte copy to a new `state.txt`, invalid arguments, denied writes, existing destination, unchanged source image, and readability after cold reboot |
| State rename and remove | Read-only and protected-name denial, existing destination preservation, authorized rename and removal, and committed state after reboot |
| Typed directory volume | Latest valid generation, fallback from invalid typed metadata, duplicate-generation rejection, legacy root-file visibility, empty file EOF, and denied writes |
| Multi-sector typed files | Full read and launch, scoped copy, replace, rename and remove, contiguous capacity, cold boot, and fallback from invalid extents |
| Two-page IVX2 | Cross-page instructions and calls, execute and write protection, scoped reads, 8,192-byte V4 copy, and read-only reboot |
| Expanded V4 volume | Full 64-sector data budget, detached and installed export, native installation, and upper-sector corruption fallback |
| V5 volume and four-page IVX2 | Full 120-sector data budget, exact 16 KiB binary copy, cross-page instructions, code and data protections, native installation, and cold-boot recovery |
| Typed paths | Root and nested directory listings, absolute reads, read-only editor open, malformed path errors, and paths beyond the legacy flat-name limit |
| Typed directory creation | Root and nested creation, missing or non-directory parent, sibling collisions, read-only denial, export and cold reboot, and interruption without export |
| Volume export | Console writes and editor saves survive a fresh read-only guest boot. The test also checks read-only denial, interruption without publication, and destination collisions. |
| Typed file mutation | Scoped creation, collision and read-only denial, stable object IDs, empty saves, failed-save buffer preservation, and cold reboot |
| Typed rename and removal | Protected names and directories, destination collisions, stable rename identity and contents, prior snapshot preservation, and cold reboot after removal |
| Typed file copy | Exact binary and empty files, readable sources outside `/notes`, scoped destination, collision and read-only denial, distinct object IDs, and cold reboot |
| Writable directory grant | Default scope, selection, rejected changes preserving the old grant, scoped mutations, remount persistence, export, and reset on reboot |
| Isolated Ethernet | Profile 26 verifies exact 60-byte transmit and receive frames against a loopback-only QEMU peer, followed by a controlled guest halt |
| Isolated IPv4 echo | Profile 27 verifies a valid ICMP echo reply and separately rejects an invalid IPv4 header checksum and an invalid ICMP checksum |
| Isolated ARP | Profile 28 verifies a broadcast ARP request, use of the learned non-default MAC for the subsequent echo, and rejection of inconsistent Ethernet and ARP sender addresses |
| Isolated UDP | Profile 29 resolves the peer by ARP and accepts a checked UDP reply. Six separate guests reject invalid replies. |
| Ring-3 UDP grant | Profile 30 checks ownership, length and span rejection before I/O, single use, exact payload copy, and unchanged output on checksum or capacity failure |
| Owned application surfaces | Profile 25 checks two owners, row bounds, foreign-handle denial, QMP RGB samples and clipping, fault and release cleanup, and headless denial |
| Surface pointer focus | Profile 31 verifies owner-only clicks and local motion, release beyond the tile, focus clearing, clipped pointer pixels and fault cleanup, and no-VGA denial |
| Guest typed functions | Host byte parity, typed forward calls, cycle and type rejection, exact stack and routine limits, scoped input, and read-only reboot |
| Guest Invariant compiler | Hosted IVX1 byte parity at the 4,096-byte source and output limits, typed branches and loops, rejection preservation, and read-only cold boot |
| Guest object assembly and linking | Exact IVXO and both linked images, malformed and unresolved rejection, and execution after a read-only cold boot |
| Guest RIP-relative assembly | Forward and backward labels, external memory references, both link orders, code-page protection, and rejection before output publication |
| Guest named constants | Exact hosted IVX2 and IVXO bytes, checked arithmetic and grouping bounds, kernel declarations, the console's original file-close routine, preserved output on rejection, and cold boot |
| Guest register-immediate ALU | Short and full immediates, both register widths, the console's character filter, exact IVX2 and IVXO bytes, and preserved output when assembly or linking rejects input |
| Guest memory-immediate instructions | Dword and qword stores and ALU operations, 12-byte indexed instructions, the VFS handle-clear routine, exact IVX2 and IVXO bytes, and preserved output on rejection |
| Guest byte and word memory immediates | Virtio ring initialization stores, neighboring bytes, 16-bit prefix order, short and full word immediates, linked execution, and rejection preserving output |
| Guest byte and word registers | All 36 added names, the console byte classifier, high-byte and REX rules, width-matched memory, RIP-relative relocations, and cold boot |
| Guest local labels and unary operations | Original console labels and edits, register and memory widths, carry preservation, sign and parity branches, linked cold boot, and preserved output on rejection |
| Guest shifts and extending moves | Shift count forms and flags, sign and zero extension, original console instructions, RIP-relative relocation, and cold boot |
| Guest RIP-relative memory immediates | All four operand widths, instruction-end relocation in both module orders, protected code pages, and unchanged output on rejection |
| Guest assembler indexed operands | All four scales, SIB and REX.X restrictions, hosted parity, linked execution, and cold boot |
| Guest assembler memory operands | Scoped binary load/store and comparison, exact hosted standalone and linked bytes, malformed SIB rejection, and cold boot |
| Guest IVX2 assembler | Exact 8,192-byte source and output, hosted byte parity, invalid profile and output rejection, and execution from the second code page after reboot |
| Guest assembler | Exact hosted byte parity, checked source boundary, malformed-input preservation, and execution after cold boot |
| Two-buffer native output | Exact 8,192-byte atomic publication, invalid second-buffer rollback, rights and replay denial, V3 rejection, and cold boot |
| V5 guest output | Exact 16,384-byte replacement, late-slice rejection with same-grant retry, short slices in descriptor order, V4 rejection, and cold boot |
| V5 guest assembler | Exact 16,384-byte source and IVX2 output, source text spanning page boundaries, rejection at end of input, and cold boot from an entry on page four |
| Guest initialized data | Byte parity with Clang, all eight console table entries, signed offsets, integer width boundaries, unchanged output on rejection, and cold boot |
| Guest string data | Byte parity with Clang and the original console strings, quote-aware comments, empty and escaped literals, unchanged output on rejection, and cold boot |
| Scoped guest include | Shared labels and boot ABI constants, exact path identity, rejection of wrong grants and malformed includes, byte parity with Clang, and cold boot |
| Guest include pack | Nested and repeated dependencies through one owned read handle, byte parity with Clang and the hosted assembler, malformed source pack rejection, preserved volume generation, and cold boot |
| Guest conditional includes | Selected kernel include branches, constants shared across files, inactive includes without a grant, active failure rollback, Clang byte parity, and cold boot |
| Guest conditional assembly | Kernel storage guards, signed comparisons, nested alternatives and symbol tests, malformed-input rollback, byte parity with Clang, and cold boot |
| Guest logical expressions | Original kernel profile guards and surface definitions, signed comparison values, logical precedence, rejection without an output change, byte parity with Clang, and cold boot |
| Guest UEFI macros | Original boot-loader macro, named and numeric indirect-call displacements, simulated method dispatch, Clang byte parity, rejected inputs preserving output, and cold boot |
| Guest alignment | Original boot table padding, IVX header offsets, explicit fill, max skip, page boundary, Clang byte parity, and cold boot |
| Guest UEFI loader | Original boot source pack, invalid-entry rollback, exact hosted-to-guest raw bytes, and console boot from the wrapped loader |
| Guest EFI and IVK1 | Exact native PE32+ bytes, scoped replacement and maximum output, raw terminal-label size arithmetic, and QEMU boot from the exported EFI and kernel probe |
| Guest binary includes | Exact compiled IVX members, page crossings, and rollback for absent pack grants and invalid sizes |
| Guest install payload | Scoped packaging of guest EFI and IVK1 files, exact installed disk, 31-record boundary, untouched rejected target, and cold boot without installer media |
| Detached V6 codec | Hosted 64 KiB and kernel-sized files, slot recovery, and corruption rejection |
| Detached V6 guest reads | Every byte of 39,623- and 65,536-byte files, deep paths, page-boundary checks, corruption fallback, and read-only write denial |
| Detached V6 publication | Exact 39,623- and 65,536-byte exports, unchanged previous slot, cold reopen, and recovery after a process stop before footer publication |
| Kernel object and link probe | Original native validator assembly, exact compiled IVX blobs, resolved call relocations, V6 publication, and boot of the guest-linked IVK1 |
| Scoped native output | Full-page and sliced replacements, bounds and permission checks, replay denial, and read-only cold boot |
| Scoped native input | Exact binary and 4,096-byte reads, end of file, rejected spans and authority, and repeated handle cleanup |
| Native language byte access | First and last bytes, unsigned loads, rejected invalid offsets and byte values, and zeroed memory on relaunch |
| Native typed loops | Zero iterations, nested calls and state updates, timer containment, and a successful launch after timeout |
| Installed desktop | App discovery, two independent windows, keyboard focus switching and cue pixels, pointer capture, launch quota, PID progression, live uptime, missing app, and headless exit |
| Typed volume export | Launcher validation, byte-identical export, destination protection, and cold-reboot nested reads |

For a manual graphical smoke test, build with `python3 tools/build.py --console`, then run `python3 tools/run_qemu.py --display --image build/console/invariant-os.img`. At the `invariant>` prompt, enter `help`, `version`, and `exit`. To exercise volume commands, follow the [console build and sample program](../README.md#native-console).

## Verified checkpoint

The [development tracker](development-state.json) records 215 host unit tests
and 138 verification pass markers at code commit `755b69c`. The markers cover
deterministic builds, disk structure, and the QEMU regression suite. The native
serial and headless console fixtures ran a nested conditional that returned
`0x0049` while skipping an overflow branch. Eight additional IVX1 runs verified
signed ordering, both branch paths, nesting, and status 255 when the selected
branch overflows. A byte-for-byte comparison against the prior compiler
matched 150 straight-line executables.

Both console fixtures also ran `assembled.ivx` and checked exit status 73.
Four standalone runs checked the assembler sample, a nonzero exit, a comparison
fixture, and an overflow branch. The observed
statuses were 73, 1, 74, and 75. The linker fixture separately assembles
an entry module and a helper, links them in both orders, and runs both
executables in the headless console. Both return `0x0049`. The suite saves
the transcript as `linked-ivx1.txt`. The compiled local fixtures return
73, 42, and 255. Their transcript is `native-typed-locals.txt`. A separate
byte comparison checked that old sources without locals emit identical IVX1.
The typed function fixtures return 73, 50, and 255 through nested calls,
reused functions, and an overflow path. Their transcript is
`native-typed-functions.txt`. The loop suite then runs a zero-iteration
loop and a nested loop that calls typed functions. An endless loop reaches
the guest task time limit and returns status 512. A subsequent task updates
`bool` and `status` locals and exits successfully in the same session. The
sequence is 73, 62, 512, and 41 in `native-typed-loops.txt`. Run the
focused fixture with `python3 tests/loops_qemu.py`.

The native byte-page fixture checks offsets 0 and 4,095, zero extension
of byte 255, and zero initialization on the next launch. Separate
programs reject negative offsets and values, the first offset and value
above each bound, and operands of 2³² whose low bits are zero.
A loop then writes and reads 12 bytes and returns their sum, 78.
The transcripts are `native-language-data.txt` and
`native-language-data-width.txt`.

The scoped input fixture launches a compiled task with a selected file and
compares all 4,096 bytes in the guest. It also checks binary byte values,
EOF, invalid spans, and repeated failures followed by successful launches.
An assembly task checks that the read handle cannot write, open a different
file, or request a scoped launch. The task can still read its source after
those denials. The transcript is `native-language-input.txt`.

The output fixture transforms a 4,096-byte source and commits the result.
A second program commits four binary bytes from a nonzero page offset.
The launcher exports two consecutive generations. The test checks both
logical snapshots, confirms the other files are unchanged, and opens
the result after a read-only cold boot. It exercises out-of-scope and
absent targets, invalid spans, revoked handles, and repeated failed
admission. The transcript is `native-language-output.txt`.

Separate QEMU runs check a full 4,096-byte file with mixed newlines and an
empty result from the native normalizer, and deny scoped output launches without publishing a new
generation. The transcripts are `normalize-newlines-qemu.txt` and
`language-output-deny.txt`.

Separate QEMU probes verified code execution and usercopy from the second
read-execute page, rejected syscall writes into that page, and confirmed
that the deny build rejects a scoped launch while keeping console file reads
available. A deliberately oversized early boot probe was rejected before
entering its one-page process. Evidence includes `extended-code.txt`,
`language-input-deny.txt`, and `early-probe-limit.txt`.

The native assembler fixture reads source files inside the guest and emits
two IVX1 images. The exported generations match the hosted assembler byte
for byte. A duplicate label, undefined label, or 2,049-byte source
preserves the previous executable. A source of exactly 2,048 bytes
assembles successfully. The final sample runs after a read-only cold
boot. The transcript is `native-assembler.txt`.

Separate QEMU runs compare all register names and supported opcode forms
with the hosted assembler and exercise the bundle's preformatted example.
The transcripts are `native-assembler-forms.txt` and
`native-assembler-example.txt`.

The memory-operand fixture verifies register-width checks and canonical
encodings for RSP/R12, RBP/R13, and both displacement sizes. The guest
assembler builds and runs a scoped file transform and emits two IVXO
modules using memory operands. The guest linker resolves a call between the
modules, rejects a malformed SIB with scale bits and no index, and
preserves the prior executable. Both saved programs run after cold boot.
The transcript is `native-assembler-memory.txt`.

The RIP-relative fixture compares native and hosted bytes for local
labels and external memory references. It links both module orders,
executes the saved result after cold boot, and checks that attempts to
write through RIP-relative operands fault on read-execute code pages.
Malformed prefixes, targets inside instructions, nonzero external
placeholders, and unresolved symbols preserve the previous output.
The transcript is `native-assembler-rip.txt`. The bundled two-module
example has a separate transcript, `native-rip-link-example.txt`.

The RIP-relative memory-immediate fixture tests forward and backward
instruction targets with 1-, 2-, and 4-byte trailing immediates. Both
orders of guest-linked IVXO modules match the hosted result, and the
saved programs run after cold boot. A store faults at its intended
read-execute target. Invalid source, relocation offsets, placeholders,
and encodings preserve the previous executable. The transcript is
`native-assembler-rip-immediate.txt`.

The indexed-operand fixture assembles an array transform and two IVXO
modules with scaled addressing in the guest. It checks R12 as a real
index, RSP as a base, signed displacement boundaries, and hosted-byte
parity. The linker rejects a SIB with a missing required base. Invalid
sources and objects preserve the previous executable. Both exported
programs run after cold boot. The transcript is
`native-assembler-indexed.txt`.

The named-constants fixture assembles an IVX2 with 56 definitions and
a 63-character name. It checks signed 64-bit endpoints, indexed and
unindexed displacements, and a named interrupt vector. It runs the
existing console file-close routine with a scoped handle and confirms
that the handle can no longer be used afterward. A second fixture
assembles and links an IVXO module that uses constants. Both programs
match hosted bytes and run after cold boot. Duplicate and undefined
names, intermediate overflow, out-of-range displacement, and a 57th
definition preserve the prior output. A third fixture assembles the
filesystem handle table's path-buffer offset and the keyboard's error
mask from their original declarations. It checks operator precedence,
signed division and shifts, and eight nested groups. Division by zero,
signed division overflow, shift overflow and invalid shift counts, and
a ninth group preserve the prior executable. The transcript is
`native-assembler-constants.txt`.

The register-immediate fixture assembles both forms of the add, subtract,
logic, and compare immediates, and the full-width `test` immediate. It
checks the console's existing character filter and runs an independently
assembled module pair through the guest linker. Both executables run
again after cold boot. The linkers validate instruction lengths, allowed
opcode extensions, and canonical prefixes and immediate sizes. Invalid
sources and objects preserve the previous output. The transcript is
`native-assembler-alu.txt`.

The memory-immediate fixture runs the original VFS handle-clear instructions
on a private record and checks the adjacent field. It compares hosted and
guest bytes for both memory widths, including an extended base and index
with a full displacement and immediate. Standalone and guest-linked
executables run again after cold boot. The linker rejects unsupported
addresses, invalid opcode extensions, and incomplete or noncanonical
encodings while preserving the previous output. The transcript is
`native-assembler-memory-alu.txt`.

The byte and word fixture runs the original Virtio ring initialization
stores on private data and checks the adjacent bytes. It verifies short
and full word immediates with extended indexed addresses and compares
the exported standalone and linked images with hosted bytes. Both images
run again after cold boot. Invalid operand widths, prefixes, encodings,
and incomplete instructions preserve the prior output. The transcript
is `native-assembler-narrow-memory.txt`.

The byte and word register fixture runs the existing console byte
classifier and append instruction. It exercises all 36 added register
names, including legacy high bytes, REX-only low bytes, extended
registers, and 16-bit operand sizes. A guest-assembled module pair
exercises narrow RIP-relative loads. Hosted and guest artifacts match,
and the exported programs run after cold boot. Invalid widths, high-byte
and REX combinations, and malformed object prefixes preserve prior
output. The transcript is `native-assembler-narrow-register.txt`.

The local-label fixture assembles the console's original classifier,
append, overflow, and erase branches with their `.L` names. It verifies
`inc` and `dec` on registers and memory, carry preservation, and sign
and parity branching. A RIP-relative increment faults at the intended
read-execute address. Module-local labels work in both link orders, and
the exported programs match hosted bytes and run after cold boot.
Malformed sources and objects preserve the previous output. The
transcript is `native-assembler-local-labels.txt`.

The shift and extension fixture executes the original console byte-read,
digit-conversion, and jump-table offset instructions. It checks masked
shift counts, signed and unsigned results, and the adjacent memory
bytes. A guest-linked pair verifies an immediate RIP-relative shift
whose count byte follows the displacement. Invalid operands and objects
preserve the prior output. The transcript is
`native-assembler-shift-extend.txt`.

The bundled page copy separately verifies exact short and full-page binary
copies, refusal of an oversized source, and use of the saved executable
after a cold boot. The transcript is `native-memory-copy-example.txt`.

The paired-output fixture verifies that a failed second range leaves the
file and replacement handle usable. It then commits both 4 KiB ranges as
one generation and verifies exact bytes after a read-only cold boot. It
also checks invalid counts, wrong handles, replay, and V3 rejection. In
the volume-deny build, it checks that all three scoped launch variants
reach the kernel deny decision nine times each, without exhausting
handles or changing the volume. The transcript is `atomic-output.txt`.

The IVX2 assembler fixture compiles an exact 8,192-byte source, recovers
an exact hosted-identical 8,192-byte executable, and runs it from the
second code page after reboot. An oversized output preserves the existing
file. A separate volume tests late profile directives and invalid page
counts, keeping space for the assembler, both full-size inputs, and the
full-size output in the boundary fixture. The official fixture and the
bundled example have separate transcripts,
`native-assembler-ivx2.txt` and `native-wide-assembly-example.txt`.

The guest-linker fixture first assembles both modules, then links them
in each order. Both objects and both executables match the hosted
toolchain byte for byte. Missing grants, an incomplete object, and an
unresolved import preserve the previous executable. The guest reboots
the exported disk read-only and runs the saved result. The transcript
is `native-linker.txt`.

The guest include-pack fixture uses the original boot ABI, nested calls,
and a repeated include with no final newline. The 52-byte IVX2 matches
both the hosted assembler and Clang. A missing member cannot be supplied
by a same-named file on the mounted volume. Missing grants, malformed
records, cycles, and excessive nesting preserve the previous executable
and volume generation. After a cold boot, the committed executable still
returns status 73. The transcript is `native-assembler-include-pack.txt`.
The bundle also records a separate deny-volume build that rejected ten scoped
assembler launches while leaving the pack readable and the disk unchanged.
Its transcript is `native-assembler-include-pack-denied.txt`.

The conditional include fixture selects the desktop branch from the original
kernel include block using constants loaded from the first pack member. It
assembles the selected member chain byte-for-byte with Clang and boots the
exported result cold. Inactive directives also assemble without an auxiliary
grant, or with an unused malformed pack. Selected missing, mismatched, or
cyclic includes preserve the existing output and volume generation. The
transcript is `native-assembler-active-includes.txt`.

The conditional assembly fixture uses the original filesystem handle and
workspace guards. A one-byte reduction in the workspace limit activates the
original assertion and preserves the previous output. The valid case matches
Clang and the hosted assembler, including signed comparisons and 16 nested
levels. A separate run selects a branch in a source-pack member using a
constant from the main file. Both exported executables run after cold boot.
The transcript is `native-assembler-conditionals.txt`.

The logical expression fixture assembles the original kernel guards and
surface definitions under four valid boot profiles. Each executable
matches Clang and returns the expected profile status. The two incompatible
profile combinations trigger the original guards. An undefined constant or
division by zero in an evaluated logical operand also fails before output
replacement. The desktop-profile result still runs after a cold boot.
The transcript is `native-assembler-logic.txt`.

The boot macro fixture assembles the loader's original `checked_call` macro
and indirect calls using simulated method tables in a private guest address
space. It verifies two successful calls and the error branch, including the
original error-string pointer. Clang and both Invariant assemblers emit the
same bytes. Malformed macro and call forms preserve the saved output, and
the expected executable runs after a cold boot. Its transcript is
`native-assembler-boot-macro.txt`. A separate scoped pack fixture exercises
macro definitions and calls across CRLF file boundaries. The invocation
rejects an unknown formal in another source and leaves the prior executable
available after restart. Its transcript is `native-assembler-scoped-macro.txt`.

The alignment fixture assembles original loader GUID and UTF-16 path data
alongside the kernel catalog's alignment and first zero record. It checks
optimized NOPs, explicit fill, and max skip. Its final marker sits at file
offset 4,096, and the 4,097-byte image matches Clang and runs after cold boot.
Invalid directives preserve the prior volume state. The transcript is
`native-assembler-alignment.txt`.

The raw loader fixture grants the guest assembler a V5 pack containing the
original UEFI entry, ABI constants, and serial helpers. It rejects missing
and nonzero entry points and checks that one successful assembly commits
exactly one volume generation. The hosted assembler must produce the same
raw bytes. The test wraps the guest bytes with the host PE writer and boots
through the original kernel to the console. A separate boot from Clang-built
loader code serves as a control. See `native-assembler-raw-loader.txt`.

The native boot fixture starts with placeholder outputs. The guest
assembles the original loader and wraps it as PE32+. A separate V5 session
assembles an IVK1 probe that checks the real firmware handoff. The host
prepares disposable disks from the exported bytes. One boot reaches the
full console kernel and the other runs the guest-built probe. The PE
limit check writes a full 16 KiB file and rejects empty and oversized
payloads. See `native-boot-chain.txt` and `native-boot-handoff.txt`.

The raw binary-include fixture embeds the kernel's compiled status and
overflow programs. It checks byte results across an output page boundary
and rejects a direct file grant in place of the pack. See
`native-assembler-incbin.txt`.

The install payload fixture packages the exact native EFI and IVK1 files
from the preceding guest checks. It tests the 14 boot-sector and 31-record
limits, then passes the committed export through the installed-disk CLI.
Both GPT copies and the empty V5 root match the independently built disk.
The probe boots with only the installed disk attached. A separate firmware
run rejects a corrupt payload and leaves the marked target byte-identical.
See `native-install-payload.txt`.

The detached V6 fixture reads every byte of 39,623- and 65,536-byte
files through scoped native tasks, including reads across disk sectors and
checks at user-page and EOF boundaries. It boots two valid generations,
falls back from corruption, and rejects duplicate generation numbers.
Write requests leave a read-only backing image byte-identical. The normal
runner refuses to export from a seed with duplicate valid generations.
See `v6-detached.txt`.

The native copy fixture exports exact files through the normal V6 launcher,
then verifies every saved byte in a cold guest. The interruption case lets
the task finish the new slot body and checksum table before stopping QEMU.
It verifies the actual footer remains zero, the prior physical slot still
matches the seed, and the host creates no export. The stopped backing
reopens to the prior file. See `v6-publication.txt`.

The IVKO fixture builds the original kernel native validator and its
entry peer in a single V6 session. It checks the embedded IVX bytes,
preserves the prior generation across denied replacements, and repeats
the small link on V5. The full-size V6 case places a near-call relocation
across a 4 KiB boundary. Both guest-produced IVK1 images cold-boot and
call `native_validate` with accepted and malformed inputs. See
`native-ivko.txt`.

The IVKB fixture assembles four objects, produces an archive, and links a
bootable image in one V6 guest session. It compares all call targets and
the archive and image bytes with the hosted tools. The exact-limit run
produces and links a 65,536-byte five-member archive. Rejected malformed
archives and an aliased output preserve the committed generation. The
linked probe boots and exercises the unchanged native validator and
serial module. A separate test packages the probe in the guest, installs
it to a fresh virtual disk, and boots it read-only without installer
media. See `native-ivkb-trace.txt` and `native-ivkb-installed.txt`.

The IVKO V2 fixture assembles the two typed objects and the original V1
serial object, bundles them, and produces an image in one V6 session.
It checks exact guest and hosted bytes and boots the relocated kernel
in QEMU. The boundary fixture verifies a signed field crossing a 4 KiB
page and a full 65,536-byte image with 256 relocations in one module.
Malformed metadata, invalid header writes, and calls to a terminal
address leave the previous V6 generation intact. See
`native-ivko-v2-trace.txt`.

A separate QEMU instruction-count run exercised an interrupted write at
90% V6 occupancy. The prior V1 linker and the current linker in both
object formats hit the task watchdog. Every case left the staging
footer zero and cold-booted with the exact previous destination. The
same inputs completed under standard QEMU timing. See
`native-launch-watchdog.txt`.

The launch fixture assembles the verbatim production catalog in V6
for both volume execution policies. Each run links six guest objects
in the same session. The catalog checks all 288 bytes after relocation,
including zeroed slots, trusted roles, and the spans from the guest
objects. The Clang bootstrap provides an independent reference for
the slot IDs and roles. QEMU then exercises the original
admission code with correct, shifted, truncated, malformed, and
out-of-range candidates. The allow and deny traces record the
different decisions for the same valid volume executable. See
`native-launch-allow-trace.txt` and `native-launch-deny-trace.txt`.
The guest-packaged allow profile also boots from its installed disk
without installer media. See `native-launch-installed.txt`.

An additional assembler run covers the signed 32-bit `push` endpoints,
rejects out-of-range values across the supported output formats, and
checks that rejected assembly leaves the previous output. See
`source-catalog-push-range.txt`.

The V6 launch run starts with empty status and overflow pack members.
It compiles and executes both programs with exit statuses 42 and 255,
fills the pack in two scoped writes, and assembles the validator from
that exact pack. The save advances to generation 16. Rejected payloads
and pack writes preserve the prior output.

Separate V6 fixtures publish and run a 4,096-byte compiler result and
publish a 16,384-byte pack with 32 members and a 256-byte member path.
The bounds tests check that rejected writes leave the exact previous
snapshot intact. See `native-compiler-v6.txt` and
`native-pack-ivx-slot-bounds.txt`.

The same test boots the production scheduler with a test-only bootstrap
kernel that embeds the exact guest-built process and service bytes. It
exercises both CPL3 process instances, the four init services, eight
supervision cycles, and the expected startup volume decision in both
profiles. See `native-launch-allow-services.txt` and
`native-launch-deny-services.txt`.

The privileged V6 fixture builds the frame allocator, complete paging,
heap, MMIO, framebuffer and serial modules in one guest session. The
linker resolves 37 external calls and the disk packager writes the exact
16,664-byte sparse payload. The test compares it with the independent
host disk layout, invokes the installer on the V6 export, and cold-boots
the resulting disk without installer media. The 4,125-byte image boots
with and without GOP. It verifies CR3, NX, write protection, private user
mappings, guard holes, and restored frame ownership after teardown.
The GOP boot also verifies the original calibration pixels at 1280×800.
See `native-privileged-trace.txt` and `native-privileged-display.ppm`.

The same build session publishes an exact 16 KiB IVKO v2 object. The
16,385-byte attempt preserves that result. A separate V6 test uses a
4 KiB EFI input and an 18 KiB kernel to fill the 31,744-byte payload
buffer with 61 records. The test verifies shorter page-aligned inputs
and checks that truncated, oversized, and appended input, bad headers,
and aliases leave the committed outputs intact.
See `native-disk-v6-max.txt`.

The CPU fixture uses the V6 guest assembler and linker to build the
original CPU setup and fault code and generate 256 fixed-width interrupt
slots. It checks each slot against the original layout and verifies the
final guest-linked bytes with the hosted linker. One 5,104-byte probe
checks normalized and resumable frames for vectors 3, 32, 128, 255, and
a general protection fault carrying a selector error. A second,
7,894-byte probe initializes the original CPU and memory code and invokes
the original panic handler through a real null-pointer page fault.
The guest packs this image into a 20,304-byte installer payload. The
installed disk cold-boots read-only and QEMU confirms HLT with interrupts
disabled. This probe runs at CPL0. The full scheduler and user-fault
path are covered by the separate bootstrap-kernel QEMU cases.
See `native-cpu-trace.txt`.

The V6 process fixture assembles and links the original PIT scheduler,
early process loader, syscall and fault handlers, IPC runtime, memory
modules, and launch admission routine. The fixture boots four exact
guest-built IVK1 images. The first checks normal CPL3 exit and IPC
transfer. Two variants check vector 14 and its error code for a user read
of a supervisor page and execution from an NX stack. The fourth checks
timeout through the real PIT handler. Each run verifies that the second
process finishes, private frames are reclaimed, and the original ring-0
syscall gate is restored. The guest rejects malformed port, imported
absolute offset, and forward layout constants without replacing the
committed runtime object. It packs the exact 10,000-byte supervisor-page
fault image into a 22,384-byte payload in the same V6 session. The native
installer writes the independently reproduced disk. With installer media
removed, that disk boots read-only and verifies the same user-mode fault,
gate restoration, and frame cleanup. See `native-process-trace.txt`,
`native-process-profile*.txt`, and `native-process-cold.txt`.

The V6 scheduler fixture assembles the original task registry, control,
and interrupt units. It also assembles a desktop registry variant.
The headed fixture admits only its bundled init and worker images and
implements spawn and wait. The boot checks hidden PID reservations,
duplicate denial, one-time publication, and frame reclamation. Two
scheduler runs each execute three rounds of receivers, senders, and
faulting children. The workload checks real PIT preemption, idle sleep,
IPC blocking and wakeup, user fault status, and release of owned frames.
The test compares the guest linkage with the hosted linker, installs
the exact guest payload, and repeats the workload on a read-only cold
boot without installer media. See `native-scheduled-trace.txt` and
`native-scheduled-cold.txt`.

The guest compiler fixture checks signed integer limits, checked overflow,
nested loops and conditionals, and mutable and immutable locals. It
compares both durable image generations with the hosted compiler and
checks that invalid source and oversized output preserve the previous
executable. A 4,096-byte source file compiles to an exact 4,096-byte IVX1
image. The exported loop runs after a read-only cold boot. The transcript is
`native-compiler.txt`. A separate run compiles the bundled uppercase example
and runs it against the sample and a full 4 KiB page containing every byte
value. The executable matches the hosted output and the published copy
matches the expected transformation. The transcript is
`native-compiler-example.txt`.

The guest function fixture checks forward calls with typed arguments and
results, locals, calls inside loops and branches, and a file read inside
a function. Three accepted executables match hosted output byte for byte.
The compiler accepts 512 stack slots and 64 routines including the task,
and rejects one more of either. Invalid types, misplaced termination,
and direct and mutual recursion preserve the existing output. The
read-only cold boot runs the exported 512-slot program. The transcript
is `native-compiler-functions.txt`.

The IVX2 fixture verifies that all nine requested pages are independently
writable and zeroed again on relaunch. It checks instruction-fetch denial
on the last page, an unmapped fourth page when requesting three, and the
legacy IVX1 one-page limit. Invalid page requests and header offsets are
rejected. The desktop test additionally exercises a two-page Counter build
whose drawing buffer is on its second data page. The deny-volume-execution
profile rejects the IVX2 compiler and preserves the source volume. The
transcripts are `task-data-v2.txt`, `desktop-ivx2.txt`, and
`native-compiler-denied.txt`.

A separate V4 fixture admits an exact 8,192-byte IVX2 that enters in the
second page, executes an instruction across the page boundary, and reads
the final bytes. The fixture verifies read-execute code, non-executable
data, and launch rejection for a bad entry and a 4,097-byte IVX1. It also
reads both halves of an 8,192-byte document through the scoped source
handle, checks EOF, and verifies exact console copy after cold boot. The
editor rejects the oversized document without changing it. A V3 fixture
continues to launch an exact 4,096-byte IVX1. A standalone installed disk
also launches the two-page program. The deny-volume build refuses it
and leaves the exported generation unchanged. The transcripts are
`wide-volume.txt`, `wide-volume-installed.txt`, and
`wide-volume-denied.txt`.

The QEMU bundle includes the preformatted V4 fixture. Run this from
`independent/` and then enter `run wide.ivx /notes/wide.txt`. It exits with
status `0x0049`.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/wide-volume.raw
```

The editor suite checks undo after append, replacement, and deletion. A
failed line command and a rejected empty-file save preserve the pending
undo, and a read-only editor rejects it. A separate graphical QEMU probe
sends the undo command through PS/2 and verifies the committed image
byte for byte, including restored CRLF line endings.

For profile 24, the QEMU harness waits for
`INV input: waiting for QEMU mouse` before injecting input. Native init checks
`(-17, -23)` with the left button pressed, then `(9, 12)` with it released,
plus the keyboard character `a`. The guest reports
`INV input: init verified native mouse and keyboard events` after the
verification tasks complete. Profile 22 still checks the original keyboard
sequence. The graphical console separately uses QMP mouse movement and
framebuffer captures to check the arrow position and clipping, verifies
keyboard input, and checks that later output restores the previously covered
pixels. The no-VGA guest runs the console through serial.

In profile 25, two native tasks present their own surfaces. QMP captures
verify exact RGB pixels before and after release or fault, plus clipping at
the framebuffer edge. The no-VGA guest verifies surface-creation denial.
Profile 31 adds real PS/2 pointer input through QMP. The regression covers
the previously missed release beyond the pressed tile, delivery to the
press owner, and focus clearing after an outside click. The graphical and
headless cases save `surface-input-native.txt` and `surface-input-headless.txt`.

The desktop tests provision standalone installed disks. QMP events
browse the default catalog both ways and open Counter and Status.
Raster checks confirm that two Counter windows keep independent counts,
the two-app quota displays **Full**, and closing either slot leaves the
other intact. Status shows an advancing seconds value and receives PID 9
when reopened after an earlier launch with PID 7. A custom volume displays and
launches an app with a 27-character stem while skipping an unrelated
file and a directory ending in `.ivx`. Separate guests cover an empty
catalog and a boot without GOP. The evidence includes
`desktop-installed.txt`, `desktop-custom-catalog.txt`,
`desktop-missing-counter.txt`, and `desktop-headless.txt` plus frame
captures. A separate `--deny-volume-exec` probe checks that the launcher
lists both disk apps, denies each launch, leaves both slots blank, and
exits cleanly. Both shortcuts leave focus on the launcher without drawing
a cue over either empty slot.

The desktop raster checks exercise forward and reverse focus switching
with left and right Alt, wrap across the launcher, and skip a closed
window. They check the orange stripe above the focused window and verify
the old stripe stays cleared after the pointer moves off it. A held mouse
press suppresses switching and its release reaches the original owner.
The launcher keeps its ordinary Tab action when a chord is consumed.
A separate QEMU probe verifies that a repeated Tab stays consumed even
when Alt is released first, and a fresh Tab works afterward.
A separate host probe checks synthetic scan sequences against the desktop
and non-desktop keyboard decoders.

Separate instrumented probes check that a pending mouse release cannot
retarget after its captured owner closes and that a launcher fault clears
all three tiles, reclaims the app and launcher frames, and halts the guest.

A separate VFS probe confirmed that accepted directory selections revoke
existing read and replacement handles, while rejected requests preserve them.

In profile 26, the loopback peer checks every transmit byte before sending
a 60-byte reply. The guest reports `INV net: verified isolated Ethernet exchange`
after validating the reply. With `--evidence-dir`, the suite writes the
serial transcript to `ethernet-qemu.txt`. Profile 27 uses three disposable
guests to verify the good reply and the two checksum failures. The positive
guest reports `INV net: verified isolated IPv4 ICMP echo reply`. Evidence
is saved as `ipv4-echo-valid.txt`, `ipv4-echo-bad-ip-checksum.txt`, and
`ipv4-echo-bad-icmp-checksum.txt`. Profile 28 makes the peer reply with a
different MAC from the static IPv4 fixture. It checks that the next ICMP
request targets the learned address and rejects an ARP reply with a
mismatched sender. Evidence is saved as `arp-echo-resolved.txt` and
`arp-echo-bad-sender.txt`. Profile 29 accepts a valid UDP reply after ARP
and separately rejects an incorrect checksum, a zero checksum, a wrong
destination port, a wrong IPv4 protocol, an inconsistent UDP length, and
a truncated IPv4 datagram. Its transcripts use the `ipv4-udp-*.txt` names.
Profile 30 rejects use of the child's grant by init and a wrong token from
the child itself. It also checks invalid input spans, an oversized send, and
denial on reuse. The valid reply returns 11 bytes without changing the buffer
tail. Invalid-checksum and over-capacity replies leave the entire output
untouched. The suite writes `udp-task-valid.txt`, `udp-task-checksum.txt`,
and `udp-task-capacity.txt`.

The typed-volume checks cover path traversal, generation recovery, scoped file
mutations, clean export, interruption, and cold boot. A separate QEMU syscall
probe exercised the 256-byte path limit, caller permissions, and output-buffer
bounds.

The multi-sector fixture reads through the end of a second sector, runs a
compiled 824-byte IVX1, and verifies a 4,096-byte IVX1 whose entry is at
the end of the mapped page on an installed disk. It checks copy, rename,
replacement, removal, the shared sector budget, and a read-only cold boot.
The native editor reads past the first sector on a read-only typed volume.
A newer generation with overlapping extents or an invalid logical file
CRC falls back to the previous valid
generation. Evidence includes `large-typed-volume.txt` and
`large-typed-volume.raw`. A separate QEMU probe confirmed that
`--deny-volume-exec` rejects the full 4,096-byte IVX1 before execution.

The expanded-volume fixture fills all 64 V4 data sectors, launches
an IVX1 stored above logical sector 32, and exports a detached
volume. It provisions the result with `native_install.py` and compares
the installed disk with the host reference. Later sessions check an
installed save, cold-boot persistence, and fallback after damaging an
upper-sector CRC or a logical file CRC in the newer slot. Evidence includes `expanded-volume.txt`,
`expanded-volume-full.raw`, and `expanded-volume-saved.raw`.

The V5 fixture launches a 16 KiB IVX2 from its fourth page, then calls
back across all three code-page seams. QEMU checks read-execute code
permissions, the unmapped page beyond the image, and non-executable data.
A scoped replacement accepts bytes from the end of page four and rejects
a buffer that extends into the unmapped page. The fixture fills the 120-sector data area
with a 16 KiB binary copy, compares each read byte in the guest, installs
the exported image, and checks recovery after corrupting the last occupied
sector of the newest generation. See `v5-volume.txt` and `v5-volume-full.raw`.

Profile 32 admits a cataloged init and rejects shortened, shifted, or
wrong-slot images. It also rejects absent and unknown slots, and verifies
that either direction of an init-role and PID mismatch fails. The console
authority probe launches a volume IVX1 and checks denial of terminal output,
keyboard input, state creation, and service spawn. The transcripts are
`launch-catalog.txt`, `native-serial-console.txt`, and
`native-headless-console.txt`. A separate QEMU run also exercised profile 32
with the console and volume-deny policy enabled together.

The full-page editor fixture replaces and restores a complete CRLF line
at the 4,096-byte limit on a standalone installed disk. A clean save
preserves the exact line endings and persists on a read-only cold boot.
An out-of-space save on a separate attached volume preserves the
pending text and undo snapshot and leaves the disk unchanged. A flat
volume rejects growth beyond 512 bytes. The evidence includes
`large-native-editor.txt` and the extracted typed volume
`large-native-editor.raw`.

The volume-task data fixture checks that successive launches start with
zeroes, that the first and last bytes are writable, and that an instruction
fetch from the data mapping faults. A subsequent launch succeeds. The
transcript is `task-data-nx.txt`.

Profile 33 checks simultaneous task mappings, full-page copies in both
directions, and no partial copy when a span crosses a page boundary or
targets an unmapped slot. It checks that a launch under allocator pressure
releases its partial backing frames and page tables. It also checks that a
prepared task reserves its PID without appearing in ordinary lookup or
counting as a launch. The fixture attaches read and replacement handles
before publishing, then verifies the saved arguments, the single launch
counter increment, and rejection of a second publication. The transcript is
`user-data.txt`.

The installed-disk test boots with one Virtio disk. It saves a file with
the native editor, copies and runs an IVX1 program, and checks both after a
fresh read-only boot. It also repairs GPT on the private copy, falls back
from an incomplete generation, and denies CRC-valid conflicting partitions
in the primary, backup, or both GPT copies. `installed-disk.txt` records the
serial sessions. `installed-disk-saved.raw` contains the exported test disk.
See the [provisioning and export commands](INSTALLATION.md).

The native installer test compares the guest-written disk with the host
reference, boots the result without installer media, exports a file
update and a copied IVX1, then checks both on the next cold boot. Separate
guests reject a wrong payload CRC, an out-of-bounds record with a valid
CRC, a target containing data in its last byte, two marked targets, and an
unmarked target. The test compares all rejected targets byte for byte.
Evidence includes `native-install.txt` and `native-installed.raw`.
A separate `--volume` run installed a supplied flat-generation image. The
file from that image was visible after boot and the input stayed byte-identical.

The recorded environment was Apple Silicon macOS 26.5.2, Apple Clang
17.0.0, Python 3.14.4, and QEMU 11.1.2 with a single q35 guest CPU under TCG and
x64 EDK II. The [first-boot validation](VALIDATION.md) records the firmware
hashes used on that host.

GitHub Actions is disabled for the repository. Native Linux and Windows host runs and physical x86-64 hardware are pending verification.
