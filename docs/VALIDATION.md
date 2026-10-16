# Validation record — 0.5.0-alpha1

Date: 2026-10-15. Development starts from `feature/system-0.4`, dc36aa8.
Earlier GitHub ISO builds of that branch succeeded; those are not evidence
for the new 0.5 candidate or physical installation.

## Completed locally

- Source syntax and workflow structure checks.
- 252 Python tests on Linux x86-64, including execution of the new compiler's
  ELF output for both languages, arithmetic edges, control flow, memory and
  Linux syscalls; invalid-source diagnostics and run timeout.
- Real PTY tests: child output/exit, UTF-8, input, terminal sizing, working
  directory, Ctrl+C and child-process cleanup.
- Debian package built and its payload/ownership/executable modes inspected.
- Terminal Qt/PTY smoke test passed locally and its rendered window inspected.
- Delivery tests cover multipart reconstruction, corrupted/missing parts,
  conflicting output preservation and manifest path validation.
- 300 additional generated native arithmetic expressions matched their expected
  results. Actual Qt keyboard integration checked Ctrl+C, resizing and tab closure.
- Tests use RAM-backed POSIX temporary storage at an E: workspace mount point;
  repository, dependency environment and saved artifacts are on E:.

## Release evidence

The [source and Debian 13 GUI run for 4a0a416](https://github.com/thebigman1244/invariant-os/actions/runs/38818734345)
passed strict source checks, package creation, the Plasma preset mock checks,
and real Qt smoke tests for Center, launcher and terminal inside Debian 13.

The exact candidate build must separately record Debian 13 Qt smoke tests,
package creation, live-build completion, checksums and BIOS/UEFI boot results.
The build workflow uploads ISO/package/provenance and separate boot evidence.
Do not treat this document as a substitute for a particular run's result.

The [first 0.5 ISO build](https://github.com/thebigman1244/invariant-os/actions/runs/38818954896)
completed live-build and verified the 2.4 GiB image and Debian package checksums.
Upload failed because the account's Actions artifact storage quota was full;
the original step ordering then skipped boot tests. No candidate was retained
from that ephemeral runner. The workflow now makes Actions uploads optional,
runs boot checks independently of them, and retains split ISO assets plus
evidence in a private draft release.

The [retained candidate build](https://github.com/thebigman1244/invariant-os/actions/runs/38824099710)
completed and saved its ISO and supporting files before boot tests. The image's
source is `944147d31779bb002a70b6e63b95111f921b70de`. Its reconstructed ISO is
2,774,138,880 bytes, with SHA-256:

```text
d0fb177b565aea53ca65bf7dbac00bec654323b4fd02ae9807398c3378ba34f6
```

Both firmware paths reached the live user and ran both native language examples.
The original process-based check passed, but visual inspection found black
screens with a pointer. Stronger [UEFI](https://github.com/thebigman1244/invariant-os/actions/runs/38826795602)
and [BIOS](https://github.com/thebigman1244/invariant-os/actions/runs/38826830690)
checks at harness `f3648b1` correctly rejected those blank screens after waiting
45 seconds. This image is retained for diagnosis; those results do **not**
establish a usable graphical desktop. The draft contains per-run boot evidence
and records image/harness commits separately.

[Guest serial diagnostics](https://github.com/thebigman1244/invariant-os/actions/runs/38827801289)
identified the unexpected Wayland session and DRM framebuffer failures.
live-config 11's SDDM component maps `startplasma-x11` to `plasma.desktop`,
which is now the Wayland entry; its `/etc/sddm.conf` overrides drop-ins.
The fix disables that component and the alternate xinit path while Invariant's
live-only runtime service selects the correct X11 entry. A rebuilt UEFI test
confirmed X11 and a rendered panel. Both examples also ran inside the actual
terminal, but a shell control sequence hid its success marker from the host
parser. Regression tests now cover that observed serial output. The final
rebuild also gives the failsafe boot entry the same live identity/session flags.
Full BIOS/UEFI results and visual review are still required for that image.

## Still outside these checks

Physical boot, Secure Boot, hardware/driver certification, installer execution,
installed-system reboot, Windows/EFI preservation, encryption compatibility,
update/recovery and long-term daily use. See [INSTALLATION.md](INSTALLATION.md).

No physical disk partitions, Windows boot entries or firmware settings have
been changed. The automated live boot harness attaches no hard disks.
