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
  The console can list files, run IVX1 programs, and open an isolated line
  editor. On a writable volume copy, it can create, copy, rename, or remove
  designated state files and export the committed changes. The guest also
  mounts typed directory volumes read-only. The console can browse the tree
  and open files by absolute path. The runner can export a verified copy
  of a typed volume after a clean exit.
- **Limited coverage.** Verification runs on macOS with QEMU q35 and OVMF.
  Graphics testing covers the emulated GOP framebuffer. Writable storage
  tests use disposable images and a narrowly scoped init policy.
- **In development.** File management commands and broader filesystem permissions.
- **Planned.** Graphical desktop, mouse input, networking, package management,
  virtual-disk installation, native development tools, and self-hosting.

## Architecture

| Component | Implementation |
| --- | --- |
| Boot | An x64 UEFI application reads the separate kernel from a GPT/FAT32 image, obtains the firmware memory map, exits boot services, and passes control to the kernel. |
| Kernel | The original assembly kernel owns CPU tables, exception handling, physical frames, page tables, interrupts, preemptive scheduling, and resource reclamation. |
| Processes and IPC | Native init supervises ring-3 tasks. Each task has a private address space, and kernel checks enforce endpoint and handle permissions. |
| Storage | A secondary Virtio block disk holds the original root-volume format. Its two-generation layout preserves a previous valid snapshot across an interrupted commit. |
| Executables | The loader validates IVX1 headers and maps native x86-64 code and a private writable stack. |
| Language | The host compiler parses and type-checks status-only tasks, then directly emits native machine code. |

See the [architecture and threat model](independent/docs/ARCHITECTURE.md) and
[volume format and system calls](independent/docs/VOLUME.md). The
[typed directory volume spec](independent/docs/DIRECTORY-VOLUME.md) covers
the read-only directory format and path rules.

## Screenshot

![Invariant OS native console in a running 1280 by 800 QEMU guest](assets/screenshots/native-console-qemu.png)

The capture shows the native console listing and reading an Invariant volume,
then running an isolated IVX1 program. The screenshot came from the guest
framebuffer through QEMU, with the captured text checked in the local suite.
Both captures are stored under `assets/screenshots/`.

![Invariant OS native editor showing a replaced line in QEMU](assets/screenshots/native-editor-qemu.png)

The editor capture shows a line replaced in `state.txt` before saving.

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

## Native programming language

The first Invariant Language subset supports signed 64-bit literals, checked
postfix arithmetic, conversion to a byte-sized exit status, and task exit.
For example, the checked-in sample evaluates to 73:

```text
task status { 70 3 add to_status exit }
```

Compile the sample, put it on a root volume, and attach the volume to the console:

```sh
python3 language/compiler.py userland/volume-status.iv build/app.ivx
python3 tools/mkvolume.py build/sample.img build/app.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --display --volume build/sample.img
```

Enter `run app.ivx`. The console reports `Exit status 0x0049`. See the
[language and IVX1 reference](independent/language/README.md).

## Security and isolation

Tasks launch with private code and stack mappings and receive only their
assigned capabilities. The kernel validates handle ownership, permissions,
and user buffer ranges. The scheduler contains supported user faults,
enforces a timer budget for ordinary tasks, and reclaims pages and handles at
exit. Current coverage is single-CPU with a limited syscall and device surface.
See [security scope](SECURITY.md).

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
self-hosted toolchain. See the [changelog](CHANGELOG.md) and
[contributing guide](CONTRIBUTING.md).

Invariant OS is licensed under the [MIT License](LICENSE). The earlier
Debian/KDE prototype is preserved in the
[historical branch](https://github.com/thebigman1244/invariant-os/tree/archive/debian-kde-alpha8).
