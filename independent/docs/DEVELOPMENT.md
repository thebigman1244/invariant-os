# Development checkpoint

The independent build boots a single-vCPU QEMU q35 guest from an original
UEFI loader. The guest kernel, boot code, IPC, and the first compiler's
frontend and machine-code generator are original. Clang assembles the
bootstrap. Python runs the host build and compiler. QEMU/TCG and x64 EDK II
firmware provide the verification platform.

## Current checkpoint

Concurrent CPL3 scheduling, native init, versioned storage, and an optional
native console are integrated. The console runs over the emulated UART or
the PS/2 keyboard and GOP display. It can list and read files and run an
isolated volume program. On an explicitly writable generation volume, it can
replace permitted files, create or copy into `state.txt`, and rename or
remove designated state files before exporting a separate image.
The native text editor runs in its own ring-3 task with scoped terminal and
file access. It can view files at absolute paths on typed volumes.
The console lists typed children with `ls /` and `ls /path` and can create
directories on a writable typed copy. Console init can create, replace,
rename, and remove direct regular-file children of the session's writable
directory. It can copy a readable typed file there and transfer a selected
file's write handle to the foreground editor. `grant /directory` changes
the scope from its default `/notes`. The launcher validates and
exports the committed format-3 generation after clean exit.
The host compiler supports signed 64-bit comparisons that yield Boolean
conditions, and both branches of a conditional must leave matching stack
types. The native console runs an IVX1 fixture with nested branches and
verifies that an unselected overflow path is skipped.

See the [machine-readable tracker](development-state.json), [volume format
and file ABI](VOLUME.md), and [continuation instructions](NEXT-STEPS.md).
The section below preserves the earlier bootstrap checkpoint for comparison.

## Changes through the sequential process checkpoint

- Retired the Debian/KDE source and build recipes from this branch. Preserved
  prototype history in Git and on `archive/debian-kde-alpha8`.
- Installed a kernel-owned GDT, TSS, and IDT. The double-fault handler runs
  on a dedicated IST stack. Kernel faults report the vector, error code,
  instruction pointer, and page-fault address before halting.
- Added a 4 KiB frame allocator for conventional memory from 1 MiB to 1 GiB,
  an early single-frame bump heap, and supervisor identity page tables.
  Kernel code is executable and read-only. Ordinary data is writable and
  non-executable. The null page and bootstrap stack guard are unmapped.
- Verified PIT-driven context switches among the boot context and two
  integer-only kernel threads. The bootstrap stops the periodic preemption
  test before entering user space.
- Ran two CPL3 tasks with separate roots and physical backing at the same
  virtual addresses. The user program page is RX, the stack page is RW/NX,
  and the page between them is unmapped. Faulting CPL3 tasks terminate on
  supported architectural exceptions. Kernel faults retain the panic path.
- Enforced an eight-tick PIT budget on each bootstrap task. A non-yielding
  user task is stopped by hardware interrupt and its frames are reclaimed.
- Added a one-endpoint FIFO with distinct transmit and receive capabilities.
  The kernel checks trusted identity, handle and direction before touching
  queue state. The two tasks exchange a value and exercise denied calls.
- Added a typed status-only compiler and the one-page IVX1 format. The
  native loader checks the executable header before entering ring 3.
  Two compiled programs run during boot, and their observed exit statuses
  are checked. The compiler still runs under host Python.

## Bootstrap system calls

System calls use `int 0x80`. Pass the number in RAX. Returning calls preserve
the other general-purpose registers. All current arguments are integers.
There are no user-pointer arguments.

| RAX | Operation | Inputs | Result |
| --- | --- | --- | --- |
| 0 | Identity | None | Kernel-assigned task identity |
| 1 | Exit | RDI status 0–255 | Ends the task or returns -22 for invalid status |
| 2 | Send | RDI handle, RSI unsigned 31-bit value | 0, or a negative error |
| 3 | Receive | RDI handle | Unsigned 31-bit value, or a negative error |

Unknown calls return -38. IPC returns -13 when the caller lacks the
directional capability, -11 when the queue is full or empty, and -22 for
an invalid send value. The fixed endpoint grants handle 1 to the first task
for sending and to the second task for receiving. The compiled tasks
receive neither grant.

## Verification on 2026-12-09

The test environment was macOS 26.5.2 on Apple Silicon, Python 3.14.4,
Apple Clang 17.0.0, and QEMU 11.1.2 with the same EDK II pair used in the
[first-boot record](VALIDATION.md).

From `independent/`:

```sh
python3 -m compileall -q tools tests language
python3 -m unittest discover -s tests
python3 tools/build.py
python3 tests/check.py --jobs 3 --timeout 15 --evidence-dir build/evidence
```

Six compiler unit tests passed. Two fresh builds produced matching loader,
kernel and disk hashes. The protective MBR and both GPTs passed validation.
All 14 VM cases passed:

- Production boots at 256 and 512 MiB, and the synthetic allocator fixture.
- Missing, truncated, oversized, and out-of-bounds-entry kernel input.
- Kernel invalid opcode, null read, read-only write and double fault.
- User supervisor-memory read and user stack execution. Both fault cases
  terminated the first task, continued through the second task and compiler
  smoke tests, reclaimed frames, and reached idle.

The two production boots reached the serial idle marker in about 1.8 seconds
from QEMU launch in the recorded run. Both received nine PIT interrupts
during the scheduler check and retained seven 4 KiB frames in the kernel
allocator at idle. The loader also reserved 87 pages for the bootstrap,
kernel and workspace, giving 376 KiB of directly accounted physical
reservations at idle. This excludes firmware, virtual devices, and emulator
memory. These are development measurements, without a comparison baseline.

## Limits at the sequential process checkpoint

At that checkpoint, process execution was sequential with an eight-tick watchdog.
The fixed page footprint and PIT tick budget apply to the bootstrap
programs. General resource policies and independently schedulable user
threads are pending. The fixed FIFO is an initial capability mechanism. General capability transfer, user-thread preemption, arbitrary
native process creation, and persistent data are pending. The executable
loader currently runs images embedded at build time.

## Subsequent native process and storage work

The current scheduler uses per-task kernel and user stacks, private CR3 roots,
PIT preemption, blocking receives, wait/reap, a bounded CPU budget, and timer
sleep. It enters kernel idle when a pending timer can wake an otherwise
blocked workload. Native init supervises three built-in service types.
The program catalog is fixed, and only init can open files or enumerate directories.
Generation volumes support recoverable slot commits. In disposable writable
guests, init can update an allowed existing file and create `state.txt`.
Ordinary launcher attachments are read-only. The opt-in export mode opens a
writable temporary copy and publishes the validated image after a clean
console exit. Hosted Actions is disabled. Native Windows and physical
hardware remain untested.
