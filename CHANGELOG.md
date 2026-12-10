# Changelog

## Invariant OS 0.2.0 development

- The guest builds the scheduled-task registry, scheduler, and interrupt
  handlers from the original kernel sources. The installed probe exercises
  PID reservation and publication, timer preemption, IPC wakeups, fault
  isolation, and frame reclamation.

- The V6 native disk packager accepts a dense 18 KiB kernel with a 4 KiB EFI
  application. The guest packages its 10,000-byte process probe, and the
  native installer writes a disk that cold-boots and verifies the original
  user-mode fault and cleanup.

- The guest assembles and links the original PIT scheduler, early process
  loader, syscall, fault, and IPC code. QEMU boots four guest-built images
  covering normal exit, a denied supervisor-page read, a non-executable
  stack, and PIT timeout. Each run restores the syscall gate and reclaims
  the process-owned frames.

- Added kernel assembler and linker support for external jump and
  conditional-branch relocations. The guest builds the original CPU
  setup and fault code, generates all 256 interrupt slots, and installs
  a combined CPU and memory probe that cold-boots in QEMU.
- Extended the planned owner-authorized execution design with launch
  commit and rollback requirements for per-instance grants.

- Added a kernel assembler profile for privileged instruction forms and
  16 KiB IVKO v2 objects. The guest now assembles, links, and installs
  the original frame allocator, paging, heap, and framebuffer probe.
- Extended V6 native disk packaging to 4 KiB EFI and 8 KiB kernel inputs,
  and added V6 payload recovery to the installer command.

- Added V6 publication to the native compiler and a scoped include-pack
  writer. Both launch catalog profiles compile the status and overflow
  programs and supply them to the assembler inside the guest.

- Built the original process probe and init, receiver, sender, and fault
  services in the guest. Both launch catalog profiles now link these
  source-built payloads, and QEMU runs the exact guest-built bytes
  through the original scheduler.

- Added IVKO V2 assembly and linking for imported address calculations
  and signed cross-module size expressions. Mixed IVKO V1 and V2
  archives retain the same scoped V6 workflow.

- Added native IVKB packaging and multi-module kernel linking. The V6
  guest assembles the original validator and serial routines separately,
  creates the archive, and links a four-module IVK1 that boots in QEMU.

- Added native IVKO assembly and linking for a kernel unit. The guest
  assembles the original native executable validator and links it into a
  boot probe that QEMU runs.

- Added opt-in detached V6 streamed replacement and a native copy tool.
  QEMU verifies exact 64 KiB writes, cold reopen, and recovery from
  interruption before the commit footer.

- Added detached read-only V6 mounts, a V6 directory-tree formatter, and
  scoped reads of files up to 64 KiB. QEMU verifies both generations,
  exact reads, and fallback from corruption.

- Added native packaging of guest-built boot artifacts for the UEFI installer.
  QEMU writes the exact 64 MiB target, then boots it without installer media.

- Added a hosted detached V6 codec with exact 64 KiB files and dual-generation
  recovery tests. Guest mount and streaming work are pending.

- Added native PE32+ wrapping of the guest-assembled UEFI loader. QEMU boots
  the exact exported EFI with the full console kernel and with a guest-built
  IVK1 firmware handoff probe.

- Added scoped raw binary includes and terminal-label size expressions.
  QEMU embeds the kernel's compiled IVX programs across a page boundary and
  verifies that rejected assembly preserves saved output.

- Added one scoped `.include` per assembly source. The V5 guest tool matches the path to an explicitly granted read handle before assembling the dependency with the main file.

- The native editor opens, edits, and atomically saves V5 text files up to 16 KiB, including tab-indented assembly source.

- The guest assembler accepts 16 KiB of IVX2 source on V5 and spreads source, output, and metadata across nine private data pages.

- Both standalone assemblers support `.ascii` and `.asciz` lists with escaped text. QEMU exercises the console's original usage, newline, and erase strings.

- Added numeric data directives and 32-bit local label differences to both standalone assemblers. The guest can build the relative offset tables used by the console.

- The guest assembler can publish 16 KiB IVX2 programs in one V5 transaction and supports `.zero` for bounded standalone image layout. The kernel stages up to four readable slices before replacing the file.

- Added opt-in V5 directory volumes with 16 KiB files, 60 KiB of shared storage, and native installation. The kernel runs four-page IVX2 programs from V5 using the existing launch gate.

- Updated the planned owner-authorized execution design for multi-page images and single-use launch authorization.

- Added shifts with immediate or CL counts and sign- and zero-extending moves to both assemblers and linkers.

- Added module-local `.L` labels, register and memory `inc` and `dec`, and near sign and parity branches to the hosted and guest toolchains.

- Added RIP-relative memory-immediate instructions. The hosted and guest linkers use the decoded instruction end for both local and external targets, preserving the IVXO v1 record format.

- Added byte and word general-purpose register operands, including legacy high-byte registers when the instruction uses no REX prefix.

- Added byte and word memory-immediate instructions to both assemblers and linkers. The guest test checks the original Virtio ring initialization stores.

- Added immediate stores, arithmetic, bitwise operations, comparisons, and tests on dword and qword memory operands. Both linkers validate the address encoding and immediate as one instruction.

- Added register-immediate arithmetic, bitwise operations, comparisons, and tests to both assemblers and linkers. The copy and sum examples use immediate register updates.

- Added grouped arithmetic, shifts, and bitwise operations to host and guest assembly constants. The guest regression uses expressions copied from the actual filesystem layout and keyboard flags.

- Added named assembly constants with checked signed expressions to both assemblers. The page-copy and indexed-sum examples use them for file syscalls, buffer addresses, and sizes.

- Extended QEMU volume-deny coverage to all scoped console launch forms and checked that repeated denials leave the writable volume byte-identical.

- Added RIP-relative labels for native loads, comparisons, stores, and address calculation. Both linkers resolve external references through the IVXO rel32 table.

- Added optional scaled indexes to the host and guest assemblers and checked their encodings in both linkers. The bundled record-summing program uses indexed loads over scoped binary input.

- Added base-plus-displacement loads, stores, comparisons, and address calculation to the host and guest assemblers. Both linkers validate the new object encodings.

- Added scoped atomic replacement from two page-contained buffers on V4. The host and guest assemblers accept `.ivx2` and can emit standalone executables up to 8 KiB.

- Added typed functions to the guest compiler. Guest compilation handles forward calls, typed arguments and results, local frames, and bounded call graphs.

- Expanded V4 files and volume-launched IVX2 executables to 8 KiB. The console copies and reads large V4 files while the editor rejects documents beyond its 4 KiB editing limit.

- Added IVX2 volume programs with up to five private data pages. The guest compiler uses three to accept 4 KiB source files and emit up to 4 KiB of IVX1.

- Added a guest compiler for core Invariant Language tasks and verified a program that compiles and transforms a file inside the guest.

- Added native IVXO object assembly and a two-module guest linker with separately scoped input grants.

- Added a native two-pass x86-64 assembler that reads a selected source and writes standalone IVX1 inside the guest.

- Added replace-only native output grants, the `output_write` language operation, and a native newline normalizer.

- Added scoped source files for console-launched native tasks and an Invariant Language operation to read them into the private byte page.

- Added checked byte loads and stores for the private data page in native Invariant Language programs.

- Added mutable typed locals and stack-checked native loops to Invariant Language.

- Added an opt-in typed volume with 32 KiB of file data, dual-generation recovery, and support in the native UEFI installer.
- Extended the owner-authorized execution design to cover desktop launches, authenticated policy storage, and the trusted input and display path.

- Added desktop Alt+Tab and Shift+Alt+Tab shortcuts with an orange focus stripe and capture-aware pointer routing.
- Added two concurrent desktop app windows with separate process IDs, owned input focus, and independent cleanup.
- Added desktop app discovery and a native Status app with live session time.
- Added an opt-in desktop boot mode with a launcher, one owned IVX1 app window, and focused pointer and keyboard input on QEMU.

- Added private writable, non-executable data pages for volume programs and the native editor. The editor can open, edit, undo, and save documents up to 4,096 bytes on typed volumes.

- Added stable internal catalog slots for kernel-embedded executable spans. Admission resolves the built-in role before task allocation, and volume programs start without a built-in role.

- Added contiguous multi-sector typed files and full-page IVX1 launch. Typed copy and replacement use the existing inactive-slot commit, and the editor reports files above its 512-byte limit.

- Added a native UEFI installer for a fresh, marked QEMU disk. The host publishes the installed disk after a clean guest exit and a full byte comparison with the prepared image.

- Added host-side provisioning of a fixed-layout virtual disk with UEFI boot files and an Invariant root partition. The native console can commit changes on a private writable copy and export that disk after a clean exit.

- Added typed function declarations, calls and results, with compile-time checking of the complete native call stack.
- Added click focus and owner-scoped pointer events to the profile-31 surface scene. The focused press owner receives release even when the pointer leaves its tile.

- Added a one-use UDP exchange grant for a specific ring-3 task in QEMU profile 30. The fixed peer and bounded buffers stay under kernel control.

- Added a common kernel launch gate and a development build that denies volume executables at startup and in the console.

- Added one-step undo for buffered append, replace, and delete in the native editor.
- Added immutable typed local bindings through `let` and `get`. Tasks without locals keep their previous IVX1 bytes.
- Added an isolated IPv4 UDP exchange after ARP, with six separate malformed or mismatched reply checks.

- Added checked ARP resolution before an isolated IPv4 echo. The QEMU fixture verifies the guest uses the learned peer address and rejects an inconsistent sender.
- Added relocatable IVXO objects and a host linker. The linked example runs as IVX1 in both module orders.

- Added an isolated IPv4 ICMP echo probe with static peers and separate rejection tests for invalid IPv4 and ICMP checksums.
- Added an isolated Virtio Ethernet round-trip test with exact transmit and receive frames on QEMU loopback.

- Added `grant /directory` to select one writable directory for a typed-volume console session. `/notes` remains the default.
- Added an opt-in QEMU test scene for app-owned pixel surfaces, with clipping, ownership checks, and cleanup on exit or fault.

- Added atomic, binary-safe copy from a readable typed file to a new regular file directly under `/notes`, including empty files.
- Added atomic rename and removal of typed regular files directly under `/notes`. Rename preserves file identity and data and rejects an existing destination.
- Added scoped creation and replacement for typed regular files directly under `/notes`. The native editor can save an empty file and retain unsaved text after an unconfirmed save.

- Added an independent x86-64 UEFI boot path, original assembly kernel, and reproducible GPT/FAT32 boot image.
- Added kernel-owned paging and CPU tables, timer-preempted ring-3 tasks, capability-checked IPC, and native init with a fixed service catalog.
- Added a host assembler that turns a bounded Intel-style x86-64 subset into IVX1, with native console execution verified in QEMU.
- Added the IVX1 executable format and a host compiler for status-only Invariant Language tasks. The subset includes checked arithmetic, signed comparisons, and typed `if`/`else` blocks.
- Added a Virtio block driver, root volume enumeration and reads, and a recoverable two-generation volume format. Disposable guest fixtures verify replacement and creation of permitted state across a fresh boot.
- Added a PS/2 pointer to the graphical console. It appears on motion, clips at the framebuffer edges, and restores text pixels as it moves.
- Added an init-only PS/2 mouse poll ABI in QEMU test profile 24. The profile verifies relative movement and button transitions alongside keyboard input.
- Added an optional native console with serial and graphical output, PS/2 keyboard input in QEMU, and commands to list files, view text, and run IVX1 programs.
- Added console commands to replace permitted text files and create `state.txt`. The runner can export a verified generation to a new image after a clean console exit while preserving its source image.
- Added a native line editor that runs in a separate ring-3 task with foreground terminal access and handles scoped to the selected file.
- Added `cp <source> state.txt` for exact binary copies into a new state file on a writable generation volume.
- Added atomic rename between `state.txt` and `state-backup.txt` and removal of either name. Rename requires a new destination.
- Added a host tree formatter and a guest read-only mount for typed directory volumes.
- Added typed directory listing through `ls /` and `ls /path`, and absolute paths for reading files and viewing them in the native editor. Plain filenames and bare `ls` still address regular files at the root.
- Added typed-volume export after a clean console exit. The runner checks both candidate snapshots, preserves the source image and format, and publishes only to a new destination. Ordinary typed attachments are read-only.
- Added atomic directory creation on explicitly writable typed volumes. The console can create a directory with `mkdir /path` and export the committed generation after a clean exit.

The [testing guide](independent/docs/TESTING.md) records the verified development target. The [migration record](independent/docs/MIGRATION.md) identifies the previous Debian/KDE prototype and its preserved history.
