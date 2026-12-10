# Invariant OS

Invariant OS is an experimental x86-64 operating system with its own UEFI
loader, assembly kernel, filesystem, and native executable format. It explores
application isolation using ordinary processes with private address spaces and
explicit capabilities. Its long-term goal is to build native applications and
the operating system itself using an original, self-hosted toolchain.

## Development status

The current development build is **0.2.0**. The
[development tracker](independent/docs/development-state.json) records the
verified code commit and test evidence.

- **Verified in QEMU.** Independent UEFI boot, preemptive ring-3 tasks,
  capability-scoped IPC, recoverable storage commits, native executable
  loading, and a console with PS/2 keyboard, framebuffer, and UART support.
  The console can list files, run IVX1 and IVX2 programs, and open an isolated line
  editor with single-step undo and support for 16 KiB files on V5. On
  a writable volume copy, it can create, copy, rename, or remove
  designated state files and export the committed
  changes. On typed volumes, it can browse by absolute path, create
  directories, and mutate regular files in one session-selected directory
  before exporting. Opt-in V5 supports files and IVX2 programs up to 16 KiB
  within a shared 60 KiB data area. Detached V6 volumes support scoped reads
  and opt-in streamed replacement of files up to 64 KiB. IVX1 and V3 files
  retain the 4 KiB limit. The default
  write scope is `/notes`. A separate QEMU test profile verifies two
  native applications presenting isolated pixel surfaces and receiving
  focused pointer input. A separate desktop boot mode has a graphical
  launcher and up to two native app windows. Invariant OS's UEFI installer
  writes a prepared system image to a blank virtual disk. The installed
  system boots from that disk, and saved edits and copied programs persist
  across a cold reboot.
- **Limited coverage.** Verification runs on macOS with QEMU q35 and OVMF.
  Graphics testing covers the emulated GOP framebuffer, the graphical
  console's PS/2 pointer, and desktop pointer and keyboard input.
  Writable storage tests use disposable images and a scoped init policy.
  Separate QEMU profiles verify raw Ethernet, ARP resolution, IPv4 ICMP
  echo, and a one-use UDP grant for a native task on a loopback-only link.
  Ordinary boots leave networking disabled.
- **In development.** File management commands and broader filesystem permissions.
- **Planned.** General window placement, IP networking, package management,
  installation on physical hardware, native development tools, and self-hosting.

## Architecture

| Component | Implementation |
| --- | --- |
| Boot | An x64 UEFI application reads the separate kernel from a GPT/FAT32 image, obtains the firmware memory map, exits boot services, and passes control to the kernel. |
| Kernel | The original assembly kernel owns CPU tables, exception handling, physical frames, page tables, interrupts, preemptive scheduling, and resource reclamation. |
| Processes and IPC | Native init supervises ring-3 tasks. Each task has a private address space, and kernel checks enforce endpoint and handle permissions. |
| Storage | A separate Virtio disk or the root partition on a provisioned Virtio boot disk holds the Invariant volume. Its two-generation layout preserves a previous valid snapshot across an interrupted commit. |
| Executables | The loader validates IVX1 and IVX2 headers and maps native x86-64 code and a private writable stack. IVX2 declares a bounded number of private data pages. |
| Tools | The host compiler emits IVX1 from typed status tasks. The host and guest assemblers emit IVX1, IVX2, or relocatable IVXO. The linkers combine IVXO objects into IVX1. |

See the [architecture and threat model](independent/docs/ARCHITECTURE.md) and
[volume format and system calls](independent/docs/VOLUME.md). The
[typed directory volume spec](independent/docs/DIRECTORY-VOLUME.md) covers
the directory format and path rules.

## Screenshot

![Invariant OS native console in a running 1280 by 800 QEMU guest](assets/screenshots/native-console-qemu.png)

The capture shows the native console listing and reading an Invariant volume,
then running an isolated IVX1 program. The screenshot came from the guest
framebuffer through QEMU, with the captured text checked in the local suite.
Both captures are stored under `assets/screenshots/`.

![Invariant OS native editor with a replaced line and a mouse pointer in QEMU](assets/screenshots/native-editor-qemu.png)

The editor capture shows a line replaced in `state.txt` before saving,
with the native console pointer visible.

## Build and run

The verified host is macOS. Install Python 3.10 or newer, Clang with its
x86-64 integrated assembler, and `qemu-system-x86_64` with a matched x64
OVMF firmware code image and variable template. The guest boots independently
of the host OS. Python and Clang remain bootstrap dependencies.

From the repository root:

```sh
cd independent
python3 tools/build.py
python3 tools/run_qemu.py
```

The default build writes `build/invariant-os.img`, `build/BOOTX64.EFI`, and
`build/KERNEL.BIN`. It runs the development checks and reports results over
the serial terminal. For the interactive graphical console:

```sh
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img --display
```

The normal runner operates on virtual disk images. If firmware discovery fails,
pass the matching pair with `--firmware-code` and `--firmware-vars`. See the
[build guide and troubleshooting](independent/README.md). Ordinary volume attachments
are read-only. Use the [writable console workflow](independent/README.md#save-console-changes)
to make and export a disposable copy. See the
[native text editor](independent/README.md#native-text-editor) for editing commands.

Install to one bootable raw image and export native console changes with
the [virtual disk installation workflow](independent/docs/INSTALLATION.md).

The desktop discovers volume apps and ships native Counter and Status
applications. Open two apps side by side using the
[desktop setup and controls](independent/docs/DESKTOP.md).

## Native programming language

The [guest compiler](independent/language/README.md#compile-inside-invariant-os)
compiles status tasks inside Invariant OS with up to 4 KiB each for source
and output. The guest and hosted compilers support typed functions,
checked integer arithmetic, Boolean comparisons, typed branches, loops,
and bounded byte access in a private data page. Console launches can
grant a task up to two read-only inputs and one replace-only output. The
[native assembler and linker](independent/language/ASSEMBLER.md#assemble-and-link-modules-in-the-guest)
build and link modules inside the guest. The
[native newline normalizer](independent/language/README.md#output-files)
reads a source file and commits normalized output inside the guest.
`let name` declares an immutable local. `var name` declares a mutable
local that `set name` can replace with a value of the same type.
The compiler checks stack types across loop iterations and rejects recursive
function calls. See the [language guide](independent/language/README.md).

From `independent/`, compile a function call that returns 73 and put it
on a console volume:

```sh
python3 tools/build.py --console
cat > build/functions.iv <<'IV'
fn sum_pair i64 i64 -> i64 {
    add return
}

task status {
    70 let base
    get base 3 call sum_pair to_status exit
}
IV
python3 language/compiler.py build/functions.iv build/app.ivx
python3 tools/mkvolume.py build/sample.img build/app.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --display --volume build/sample.img
```

Enter `run app.ivx`. The console reports `Exit status 0x0049`. See the
[language and IVX1 reference](independent/language/README.md).

### Assemble an IVX1 task

From `independent/`, assemble and boot the supplied x86-64 example:

```sh
python3 tools/build.py --console
python3 language/assembler.py language/examples/status.asm build/status.ivx
python3 tools/mkvolume.py build/status-volume.img build/status.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/status-volume.img
```

Enter `run status.ivx` to see `Exit status 0x0049`. The assembler runs
on host Python and handles register operands, named constants, memory
operands, and direct label branches. The native assembler supports the
same forms inside Invariant OS. On V5 it can also assemble the original
UEFI loader and wrap it as an EFI application with a native tool. QEMU
boots that file with the console kernel and with a guest-built firmware
handoff probe. The default build still uses Clang for the full kernel.
See the [native EFI workflow](independent/language/ASSEMBLER.md#wrap-efi-inside-invariant-os).
The guest can also assemble the original native executable validator
and serial routines as separate objects, package them, and link a
bootable IVK1. See the
[kernel bundle workflow](independent/language/ASSEMBLER.md#link-a-kernel-module-bundle-in-the-guest).
[Typed kernel relocations](independent/language/ASSEMBLER.md#relocate-kernel-addresses-and-sizes)
also let a guest-built kernel module refer to code addresses and sizes
defined in other modules. The guest uses those relocations to build and
boot the original launch catalog with all eight active program payloads
generated from source inside Invariant OS under both volume policies.
[Launch catalog workflow](independent/language/ASSEMBLER.md#build-and-boot-the-launch-catalog-in-the-guest)
The [guest install workflow](independent/docs/INSTALLATION.md#install-a-payload-built-in-the-guest)
packages the same guest-built EFI and probe, then installs them onto a
standalone virtual disk. The
[privileged memory workflow](independent/language/ASSEMBLER.md#build-the-privileged-memory-probe)
also assembles and installs the original paging, heap and framebuffer
routines from V6. Its QEMU probe checks private mappings and renders the
original calibration.

Use `assembler.py --object` to assemble separate modules, then pass their
IVXO object files to `language/linker.py`. The linked example calls a
function in another module and returns 73 in either input order. See the
[linked example commands](independent/language/ASSEMBLER.md#assemble-and-link-multiple-modules).

## Security and isolation

Tasks launch with private code and stack mappings. Volume programs also
receive one to nine zeroed, writable, non-executable data pages. A fixed kernel
catalog ties trusted built-in roles to exact executable spans. Programs
loaded from a volume enter without a trusted role. The kernel validates
handle ownership, permissions,
and user buffer ranges. The scheduler contains supported user faults,
enforces a timer budget for ordinary tasks, and reclaims pages and handles at
exit. Current coverage is single-CPU with a limited syscall and device surface.
See [security scope](SECURITY.md). A separate development image can deny
volume launches at startup, from the desktop, and from the console,
including commands with scoped file arguments. The planned owner-authorized mode
will bind installation-specific package approval to the exact executable and
its authorized capabilities. Strict mode will require fresh authorization for
each launch. The planned Invariant Authority app depends on verified boot
and a protected approval and authentication path.
The kernel will still check each application instance’s capability grants.
Guest build tools can write executables through scoped file grants. The planned
mode will require a separate approval decision for the compiled artifact.
See the [owner-authorized execution design](independent/docs/OWNER-AUTHORIZED-EXECUTION.md).

## Testing

From `independent/`:

```sh
python3 -m compileall -q tools tests language
python3 -m unittest discover -s tests
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

The local suite checks byte-identical builds, firmware boot, process
isolation, volume recovery, cold-reboot persistence, framebuffer pixels, and
interactive console behavior. Hosted GitHub Actions is currently disabled.
See the [testing guide](independent/docs/TESTING.md).

## Roadmap and contributions

The [next-steps document](independent/docs/NEXT-STEPS.md) tracks work on
storage, native applications, graphics, networking, installation, and the
self-hosted toolchain. It also tracks the prerequisites for
owner-authorized execution, including launch-time capability commit,
authenticated policy storage, and verified boot. See the
[changelog](CHANGELOG.md) and [contributing guide](CONTRIBUTING.md).

Invariant OS is licensed under the [MIT License](LICENSE). The earlier
Debian/KDE prototype is preserved in the
[historical branch](https://github.com/thebigman1244/invariant-os/tree/archive/debian-kde-alpha8).
