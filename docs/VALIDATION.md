# Validation record — 0.5.0-alpha1

Date: 2026-10-15. Development starts from `feature/system-0.4`, dc36aa8.
The candidate image is built from `36add91e9befc1cdff06d82e411f4484b8347df3`.
The extended visible-terminal harness is `e15b5521b90bfb405b256d0d358ca74752b29886`.

## Current candidate

Private draft: `candidate-0.5.0-alpha1-36add91-38831496234-1`.
Image: `invariant-os-0.5.0-alpha1-amd64.iso`, 2,774,138,880 bytes.
Both downloaded parts and the complete reconstruction were hash-verified on E:.

```text
SHA256 1547c9b67107ee0b7071d7083b21d36c4e1eb4155cd139a40258861d14bceb8f
```

| Check | Result | Evidence |
| --- | --- | --- |
| Source validation and 253 Python tests | Passed | [Source CI](https://github.com/thebigman1244/invariant-os/actions/runs/38834004164) |
| Debian 13 package and Center/launcher/terminal Qt smoke tests | Passed | Same source CI run |
| ISO build, checksums and private draft delivery | Passed | [Image run](https://github.com/thebigman1244/invariant-os/actions/runs/38831496234) |
| BIOS live boot, X11, native examples and framebuffer | Passed | Image run |
| UEFI live boot, X11, native examples and framebuffer | Passed | Image run |
| Exposed GUI terminal running both native examples, UEFI | Passed; capture visually reviewed | [Extended test](https://github.com/thebigman1244/invariant-os/actions/runs/38833999059) |
| Normal/failsafe live account and session flags | Passed generated-config inspection | GRUB and isolinux files read from the reconstructed ISO |

Per-run `boot-evidence-RUN-ATTEMPT.zip` files contain serial output, guest
session logs, JSON results, emulator logs and PPM captures. The provenance
records the image commit and harness commit separately. Captures need visual
review; nonblank pixels alone do not establish a usable desktop.

Manual review of the final image's primary UEFI session capture confirmed the
rendered Center, Invariant Field wallpaper and branded panel. The extended
terminal capture visibly shows `Hello from Invariant OS`, `42`, and
`Hello from Invariant Low` in the exposed Invariant Terminal window. That
window remains open until the host acknowledges its capture.

Capture timing still has limits under TCG: the primary BIOS session frame
caught Center during its first paint, and one later extended-session frame is
dim. Those frames are retained rather than treated as complete UI validation.
Interactive paint/idle behavior and daily-use reliability need further testing.

## What the software checks cover

- Native ELF execution for both languages, arithmetic edges, control flow,
  memory and Linux syscalls; invalid-source diagnostics and run timeout.
- Real Linux PTY output/exit, UTF-8, input, resizing, working directory,
  Ctrl+C and child-process cleanup. Local Qt integration additionally checked
  actual keyboard events, resizing and independent tab closure.
- An additional 300 generated native arithmetic expressions matched expected
  results. ELF RX/RW segments and non-executable stack were inspected.
- Debian package creation, payload ownership/modes and image hooks that execute
  both packaged native-language examples and construct the native Qt apps.
- Multipart reconstruction, damaged/missing parts, conflicting output
  preservation, filename normalization and manifest path validation.
- Serial login-prompt/control-sequence parsing and blank-frame rejection.
- Tests used RAM-backed POSIX temporary storage at an E: workspace mount point;
  source, dependencies and saved artifacts are on E:.

The live boot VMs use 4 GiB RAM, two virtual CPUs, software TCG emulation,
SeaBIOS or OVMF, no network adapter and no hard disks. These timings are not
measurements of the physical PC's performance. Secure Boot is not enabled.

## Regression found during real ISO testing

The first retained candidate reached the live account and ran both languages,
but visual inspection found a black frame with a pointer. The strengthened
framebuffer gate correctly rejected it. [Serial diagnostics](https://github.com/thebigman1244/invariant-os/actions/runs/38827801289)
identified an unexpected Wayland session and DRM framebuffer failures.

live-config 11 maps `startplasma-x11` to `plasma.desktop`, now the Wayland entry,
and writes the higher-priority `/etc/sddm.conf`. Invariant now disables that
component and alternate xinit setup, while its live-only runtime service selects
`plasmax11.desktop`. Both normal and failsafe entries keep the same live identity.

The intermediate image passed [both firmware paths](https://github.com/thebigman1244/invariant-os/actions/runs/38828864778).
A later test showed the branded Center and wallpaper and ran both examples in
its terminal. The final image also corrects the generated failsafe parameters.
Actions artifact storage was unavailable; private draft multipart delivery was
verified instead, with ISO retention before boot tests.

## Still outside these checks

Installer execution, installed-system reboot/login, Windows/EFI preservation,
cancel/recovery behavior, encryption compatibility, Secure Boot, actual PC
drivers/displays/audio/networking/suspend, updates and long-term daily use.
Failsafe parameters were inspected, but that alternate entry has not been boot-tested.
Complete the [installation matrix](INSTALLATION.md) before a physical install.
The languages and terminal remain early implementations with documented limits.

No physical disk partitions, Windows boot entries or firmware settings have
been changed. QEMU firmware variables are disposable files inside the test job.
