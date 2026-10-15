# Validation record — 0.5.0-alpha1

Date: 2026-10-15. Development starts from `feature/system-0.4`, dc36aa8.
Earlier GitHub ISO builds of that branch succeeded; those are not evidence
for the new 0.5 candidate or physical installation.

## Completed locally

- Source syntax and workflow structure checks.
- 239 Python tests on Linux x86-64, including execution of the new compiler's
  ELF output for both languages, arithmetic edges, control flow, memory and
  Linux syscalls; invalid-source diagnostics and run timeout.
- Real PTY tests: child output/exit, UTF-8, input, terminal sizing, working
  directory, Ctrl+C and child-process cleanup.
- Debian package built and its payload/ownership/executable modes inspected.
- Terminal Qt/PTY smoke test passed locally and its rendered window inspected.
- Five delivery tests cover multipart reconstruction, corrupted/missing parts,
  conflicting output preservation and manifest path validation.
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
evidence in a private draft release. A new build must verify that delivery path.

## Still outside these checks

Physical boot, Secure Boot, hardware/driver certification, installer execution,
installed-system reboot, Windows/EFI preservation, encryption compatibility,
update/recovery and long-term daily use. See [INSTALLATION.md](INSTALLATION.md).

No physical disk partitions, Windows boot entries or firmware settings have
been changed. The automated live boot harness attaches no hard disks.
