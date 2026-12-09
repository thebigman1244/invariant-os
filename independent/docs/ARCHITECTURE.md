# Invariant OS architecture

This specification covers the independent x86-64 system on the
`independent/uefi-bootstrap` branch. The first executable target is a single-CPU
QEMU virtual machine with q35 virtual hardware and x64 UEFI firmware. The
bootloader and first kernel use x86-64 assembly. The sections on kernel
foundations and user space specify the target design for later milestones.

## Repository boundary

The default branch and its release history contain the Debian/KDE prototype.
Keep both lines of development in the same repository, with the independent
source and workflows under `independent/`. This gives the boot and toolchain
work a separate dependency boundary while preserving the previous experiments,
tags, and history. A future default-branch transition can be considered when
the independent line has its own releases and maintenance workflow.

- `boot/` contains the firmware entry point and handoff code.
- `kernel/` contains the first native kernel and its diagnostics.
- `tools/` contains host-side build and VM utilities.
- `tests/` contains verification of the generated artifacts and VM behavior.
- `docs/` defines subsystem boundaries and contracts.

The independent build takes its guest sources from `independent/`. Its image
contains the EFI application and kernel payload in a FAT32 EFI system
partition. FAT32 is the firmware interchange format. The native filesystem is
a separate future component.

## First boot and ownership

1. QEMU starts x64 UEFI firmware, which loads `EFI/BOOT/BOOTX64.EFI` as an
   x64 PE32+ EFI application from the GPT disk's FAT32 system partition.
2. The loader uses the device handle associated with its loaded image and
   opens the root file `KERNEL.BIN` on that volume. The kernel image is
   position-independent. Its fixed header identifies the format and gives
   the loader the size and entry-offset checks it needs before transferring
   control.
3. The loader reserves the kernel, handoff data, and a 16 KiB stack. It
   obtains the final UEFI memory map and calls `ExitBootServices` with its
   key. Only the current map describes the regions that the kernel inherits.
   The map buffer holds up to 128 KiB. The loader permits three exit
   attempts in total, reacquiring the map when firmware rejects a stale key.
4. After a successful exit, the loader passes the memory-map description to
   the kernel and switches to the reserved stack. Firmware boot service
   pointers are invalid at this point. The first kernel keeps the inherited
   identity mappings and descriptor tables intact. It does not reclaim pages.
5. The kernel checks the handoff record and reports its version, firmware
   revision, CPUID vendor, memory descriptor count, and conventional
   4 KiB page count on the guest COM1 port. It then enters an
   interrupt-disabled halt loop. The serial transcript is the user-facing
   output for this milestone.

The loader owns firmware calls and pre-handoff validation. The kernel owns
post-exit execution and diagnostics. The host owns the emulated hardware and
disk image. These boundaries make the kernel independently verifiable and
give a later allocator a definite starting point for claiming memory. The
handoff is an internal ABI defined by [`boot/abi.inc`](../boot/abi.inc).

`KERNEL.BIN` is at most 64 KiB, including a 16-byte header. The header
contains four little-endian 32-bit fields in order. These are the `IVK1`
magic, format revision 1, total file size, and entry offset from the start of
the file. The entry offset must be at least 16 and less than the file size.
The loader allocates executable loader-code pages for the image and
loader-data pages for the handoff record, map, and stack.

The loader jumps to the entry address with interrupts disabled, direction
flag clear, RSP 16-byte aligned, and RDI pointing to the `IVH1` handoff
record. The public fields are the magic at byte 0, memory map address at
byte 8, map byte count at byte 16, descriptor stride at byte 24, descriptor
version at byte 32, and firmware revision at byte 36. Addresses and lengths
use 64 bits. The magic and two revision fields use 32 bits. The loader's
remaining workspace in the record is private and can change independently
of these fields. The kernel rejects an invalid record or an unsupported map
descriptor revision before reading descriptors.

A successful boot requires separate serial markers from the loader and the
kernel, machine information from the kernel, and a final idle marker. An invalid
or absent kernel file must produce a loader diagnostic and prevent handoff.
Before the first exit attempt, the loader closes open handles, releases its
allocations, and returns an EFI error to firmware on failure. Once it has
attempted to exit boot services, an unrecoverable failure produces an error
and halts. A VM test should distinguish controlled halt from reset or a
stalled boot.
UEFI boot behavior and the file protocol are defined in the
[UEFI 2.10 specification](https://uefi.org/specs/UEFI/2.10/).

## Kernel foundations

### Architecture and privilege

Use a small modular kernel with a microkernel-oriented service model. Keep
scheduling, virtual memory, interrupt delivery, capability tables, and
authorized IPC in ring 0. Move policy-heavy facilities such as filesystems,
device services, networking, and the desktop into ring-3 processes when the
required substrate is ready. The earliest serial and timer support belongs to
the kernel so it stays available during bring-up and panic diagnosis.

A pure microkernel minimizes the privileged code base and gives independent
services meaningful fault boundaries, at the cost of IPC, scheduling
transitions, and a more complex bootstrap. A hybrid kernel can place mature
high-throughput facilities in the same address space and use direct calls,
which helps early development and can reduce latency. It also lets a single
driver defect affect the entire kernel. Starting with a small privileged core
allows early platform work while preserving a clear path to user-mode
services. Move a service into the kernel only if measurements and a review of
the added privilege justify it.

Stage the transition by installing kernel-owned GDT, TSS, and IDT tables
before enabling interrupts or entering user mode. Provide dedicated stacks for
critical exceptions, guard kernel stacks once virtual memory is under kernel
control, and leave ring 3 unable to access privileged instructions or I/O
ports by default. The bootstrap uses one processor. Enable additional CPUs
only after testing per-CPU state, lock ordering, and TLB invalidation.

### Memory model and address spaces

The first boot uses the firmware's mappings. Its memory diagnostic can
inspect the map without claiming pages. For kernel-owned paging, begin with
48-bit canonical virtual addresses and four-level x86-64 tables. The first
layout reserves the following regions. Final mapping sizes depend on target
RAM and the device aperture.

| Range or base | Intended use |
| --- | --- |
| `0x0000_0000_0000_0000` through `0x0000_0000_0000_ffff` | Unmapped low-address guard |
| `0x0000_0000_0001_0000` through `0x0000_7fff_ffff_ffff` | Per-process code, data, heap, stack, and authorized shared mappings |
| `0x0000_8000_0000_0000` through `0xffff_7fff_ffff_ffff` | Noncanonical hole |
| `0xffff_8000_0000_0000` | Supervisor-only direct map of eligible physical RAM |
| `0xffff_c000_0000_0000` | Supervisor-only dynamic mappings for kernel heap, stacks, and device apertures |
| `0xffff_ffff_8000_0000` | Kernel image and static data |

Initialize a physical frame allocator using the descriptor stride reported by
UEFI. Begin with eligible conventional-memory pages and subtract every live
bootstrap allocation. Defer reclamation of former boot-services regions until
the inherited page tables, descriptors, and other firmware-owned state have
been replaced or accounted for. Keep runtime firmware, MMIO, and unknown
regions reserved. Track physical ownership independently of virtual mappings.

Use a bitmap for initial 4 KiB frames because it is simple to inspect and
test. Add contiguous allocation only where page tables or DMA genuinely need
it. Build a kernel heap over framed mappings, starting with fixed-size object
pools for frequently allocated structures. Map the kernel text read-only and
executable, map writable pages non-executable, clear fresh user frames, and
leave stack guards unmapped. Reject overlapping or out-of-range mappings and
test allocation failure as part of normal operation. Defer copy-on-write
until frame reference counts, page-fault handling, and TLB coherence are
verified.

### Processes, threads, and scheduling

A process owns a virtual address space, a capability table, resource quotas,
and its child and exit records. An executable starts with one thread and only
the handles explicitly supplied by its creator. Parentage supports waiting
and reaping. Authority travels through capability handles. Thread state
contains registers, scheduling state, and a guarded kernel stack. All
threads of one process share the process address space and capability table.

Start with a round-robin run queue on one CPU, a timer budget, and explicit
runnable, blocked, and exited states. Exercise preemption, expiration, and
wait/wake under emulator tests before introducing more policies or SMP.
Reclaim mappings and handles after all threads have stopped, then
preserve a bounded exit record for the designated waiter.

### System calls, executables, and IPC

For the initial user ABI, reserve x86-64 `SYSCALL` for transitions. Put
the operation number in RAX and integer arguments in RDI, RSI, RDX, R10, R8,
and R9. Return a signed result in RAX, with negative values reserved for
errors. Declare RCX and R11 clobbered. Start with a conservative verified
return path that validates user address and flag state before restoring it.
Allocate stable operation numbers only for implemented calls and exercise the
published ABI from a ring-3 fixture. The core operation families are process
and thread control, virtual memory, IPC, time, and handle operations.
Filesystem and device APIs are ordinarily service protocols reached through
authorized IPC handles.

Use three format boundaries. Firmware loads the standard PE32+ application.
The stage-one loader consumes the fixed native kernel format. User-space
applications should begin with a validated subset of static ELF64 for
x86-64. ELF64 gives debuggers and compiler tools a common format while
allowing an original loader implementation. Start with fixed-address static
images, disallow overlapping or writable-executable load segments, and leave
dynamic linking and PIE for a later, explicitly versioned extension.

IPC uses bounded queues addressed through endpoint capabilities. Small
messages are copied. Large buffers may be shared through explicit page
mapping capabilities that carry access bounds and rights. Validate content
lengths and capability transfers before publishing a message. Quotas make
one sender's resource use visible. Close endpoints in a way that wakes
blocked peers and reports closure. Test saturation, transfer of reduced
rights, peer termination, and malformed messages.

### Drivers, files, and graphics

Device services receive explicit capabilities for their MMIO ranges, IRQ
notifications, and approved DMA buffers. Establish a common lifecycle of
discover, bind, start, quiesce, and release, with failed binds leaving the
device unowned. Centralize PCI enumeration and DMA mapping so each driver
sees only its assigned device. DMA-capable devices belong to the trusted
computing base until an IOMMU can enforce per-device mappings. Begin with
QEMU serial and timer support, followed by framebuffer, keyboard, mouse,
and virtual block and network devices.

The VFS service resolves names relative to a directory handle. Offer
capabilities for open files and directories, rights-checked read/write,
metadata, enumeration, and administrative mounting. Keep a storage-device
interface below filesystem implementations. Start with an in-memory
filesystem, then verify recovery and atomic file replacement for the native
persistent format against a disposable virtual disk. Reopen the disk after
simulated interrupted writes and require metadata checks to distinguish a
recoverable state from corruption.

Give the compositor sole ownership of the display device and authority to
distribute input events. Clients draw into explicitly shared surface buffers
and present bounded damage regions with dimensions and a scale factor.
Compose in software on the QEMU framebuffer initially. Reserve keyboard
focus, window bounds, and screen-space conversion for the compositor. The
windowed milestone requires independent clients, visible focus, keyboard
operation, correct resizing, and checks at multiple scales. An
application-isolation indicator must derive from trusted lifecycle and policy
state.

## Threat model

Trust the CPU, the QEMU development host and firmware for these early tests,
the boot artifacts provided by the developer, and the kernel after handoff.
The first image carries unsigned code. Header checks detect malformed input
but cannot establish who supplied it. Milestone 1 has no arbitrary guest
application execution or networking. Use disposable VM disk images. Firmware
on the physical host, host boot configuration, disk partitions, and BitLocker
remain outside the test setup.

For later milestones, treat each application, filesystem input, package
input, network peer, and unprivileged driver as potentially hostile. Treat
pointers, message lengths, object IDs, and executable metadata crossing a
trust boundary as untrusted. The key assets are kernel and peer memory,
persistent user data, device authority, IPC integrity, and availability.

| Surface | Security design and acceptance |
| --- | --- |
| Kernel and page tables | A ring-3 process cannot read, execute, or map supervisor pages. Invalid ranges and user copies fail safely. Test faults across page boundaries and enforce no writable-executable mappings. |
| Handle and IPC authority | Capabilities hold rights and object references in kernel-owned tables. Limit delegation to an authorized subset and reject stale or foreign handles. Test closure and transfer with a live peer. |
| Device operations | Grant MMIO, IRQ and buffer authority by device and operation. Require IOMMU isolation before calling an unprivileged DMA driver contained. |
| Shared memory | Treat shared pages as mutable by every authorized writer. Copy untrusted control metadata or validate a stable snapshot. Keep shared pages out of implicit application policy. |
| Resource exhaustion | Account for frames, handles, queued messages, threads, and CPU per process. Test exhaustion with competing processes and verify reclamation after exit. |
| Persistent data | Default to ephemeral private state. Pass narrowly scoped directory handles for approved persistence. Confirm that normal and forced termination reclaim temporary state while preserving approved files. |
| Side channels | Cache behavior, timing, and other shared hardware channels can leak information. Dedicated scheduling or virtualization can be evaluated for a stronger tier. |

The isolation engine builds on this kernel model. Its lifecycle allocates the
process, installs a minimal capability set, starts execution, permits approved
state to persist, stops execution, and reclaims process resources. Its
baseline depends on native address spaces and mediated authority with a
shared kernel.

## Bootstrap chain and verification

Host Clang's integrated assembler targets x86-64 COFF for this first stage.
Host Python code extracts the position-independent guest code, packages the
UEFI application and kernel, and constructs the GPT/FAT32 image. There is no
host linker, operating-system library, or language runtime in the guest
payload. The described PE packager handles the initial EFI image format. A
general-purpose linker remains a separate toolchain milestone.

| External dependency | Current role | Replacement or long-term role |
| --- | --- | --- |
| Host OS and filesystem | Run development tools and store source and artifacts | Build from the native runtime, filesystem, and utilities after self-hosting |
| LLVM Clang integrated assembler | Encode x86-64 assembly into COFF | Build an independent assembler with symbol resolution and relocations, then compare encodings and boot its output |
| Python 3 standard library and host runtime | Bootstrap orchestration, executable/image packaging, and verification | Port reproducible packaging and build steps to native tools as the runtime and compiler mature |
| QEMU with TCG | Emulate x86-64, q35, COM1, and disks | Keep it as a regression environment alongside later physical-hardware testing |
| OVMF / EDK II x64 | Supply test UEFI firmware outside the disk image | Keep standards-compatible UEFI as the platform contract, validate on additional implementations later |
| Git | Source history and branch distribution | Can remain an external collaboration tool. Native build reproducibility depends on source inputs. |

Keep a deterministic clean-build comparison of the same source and tool
versions. Capture the tool versions and firmware identity alongside VM
results. Windows 11 is a target development host. Record Windows verification
when the native build and VM checks have actually run there.

For toolchain independence, first specify the assembly subset, relocations,
and object contracts. Add an original assembler and linker with instruction
and relocation fixtures. Build the first Invariant Language compiler through
lexing, parsing, type checking, IR, instruction selection, allocation, object
emission, and linking. Add optimization only with semantic regression tests.
Move selected components to compiler-built code once their boot and behavior
are cross-verified. Bootstrap the compiler from a documented trusted seed, run
it on Invariant OS, and compare subsequent compiler stages and clean systems.
A compiler that compiles itself demonstrates self-hosting. A complete
independent build also needs native assembly, linking, orchestration, core
utilities, and an auditable seed chain.

## Milestone gates

| Milestone | Acceptance evidence |
| --- | --- |
| 0. Architecture | Record repository boundary, boot design, virtual memory and privilege choices, threat model, testing strategy, and bootstrap dependencies. |
| 1. Independent boot | Build two identical virtual disk images with the recorded toolchain. Boot in QEMU with x64 UEFI, capture kernel version and machine data, and verify idle plus a recoverable loader rejection. |
| 2. Kernel foundations | Install owned descriptor tables and page tables, validate frame and heap invariants under pressure, deliver a timer interrupt, and demonstrate switching between kernel threads. |
| 3. Processes | Enter ring 3, isolate two address spaces, deliver permitted system calls and IPC, reject unauthorized access, and reclaim resources after exit. |
| 4. Toolchain | Compile integer functions from real source, exercise type and syntax errors, verify encodings and relocations, link output, and run it through a real consumer. |
| 5. Drivers and storage | Exercise virtual devices and a persistent format with restart, bounds, integrity, and interrupted-write tests. |
| 6. Native userland | Boot init, launch independent utilities and a shell, and test real file and process operations. |
| 7. Graphics | Render multiple independent clients, route real keyboard and pointer events, and exercise focus, resizing, and scale. |
| 8. Isolation engine | Launch processes with restricted capabilities by default and verify quotas, permission denials, teardown, and preservation of approved files. |
| 9. Networking | Progress from virtual Ethernet to IP, transport, address assignment and name lookup, then secure sessions. Run conformance and malformed-packet tests on isolated networks first. |
| 10. Software ecosystem | Verify package signatures, dependencies, atomic or recoverable installation and removal, and application launch through the native interfaces. |
| 11. Self-hosting | Build native tools and bootable system artifacts inside Invariant OS. Reproduce documented compiler stages and inventory the remaining external dependencies. |
| 12. Hardware readiness | Validate on additional controlled platforms and demonstrate safe installation and recovery on approved test media before any dual-boot evaluation. |

Use unit and property tests for encoding and allocation logic, emulator
integration tests for privilege and device boundaries, parser fuzzing before
processing hostile inputs, and fault injection for storage and resource
recovery. Retain serial output and fail tests on resets, timeouts, and missing
markers. Later benchmarks should record the machine, emulator and firmware
versions, configuration, sample count, and variance for boot, memory, process
creation, context switching, scheduling, system calls, filesystem operations,
graphics, application startup, isolation, and idle CPU use. Comparisons
require an identified baseline under comparable conditions.
