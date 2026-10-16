# Desktop isolation work

The default compatibility session is currently X11. Offline console isolation
has a real kernel test gate, but ordinary desktop applications still have
normal user access. The complete release requirement is a useful Wayland
desktop with reviewed app permissions, portals, instance lifetimes and resource
budgets, including every launch path. No desktop-wide isolation claim is made.

## Native session gate

The maintainer-only image workflow accepts `desktop_session=wayland` together
with `test_install=true` and `test_security=true`. It installs the exact candidate
onto a new disposable virtual disk, boots without the ISO, uses a VirtIO graphics
device, then checks:

- A real Plasma/KWin Wayland login and its owned display socket.
- The file-chooser portal's version interface on the session bus. This alone
  does not prove a complete file grant/revocation workflow.
- The installed Center and Terminal using Qt's native Wayland platform, with
  exposed windows and both native languages running through isolated PTYs.
- A nonblank QEMU framebuffer, retained for visual review.
- Restoration of the temporary SDDM test override, then normal poweroff.

The test is restricted to the generated `invariant` VM account and the exactly
32 GiB disk with serial `INVARIANT_VM_TARGET`. It does not accept a host disk.
The public test password and temporary graphical autologin belong only to that
disposable VM. The normal installed ISO configuration is not changed by the
test source. Source payloads are read-only and hash-verified.

## Maintained backend fixes

The image gate requires both Flatpak and libflatpak0 to include the reviewed
fix for [CVE-2026-90616](https://security-tracker.debian.org/tracker/CVE-2026-90616):
Debian 13's `1.16.6-1~deb13u3` backport or a fixed upstream release starting at
1.18.1. Numerically newer but vulnerable 1.17.x and 1.18.0 versions are refused.
This version check covers that known advisory, not every vulnerability or the
permissions of any installed app.

## Remaining desktop acceptance

A native entry-guard prototype is in `native/launch-guard.c`. It uses Linux
system calls directly and has no library loader, interpreter, constructors,
executable stack or writable executable segments. Actual tests check that app
code and app-supplied loader code remain stopped until authorization, denial
fails closed, the control socket closes before exec, and an unresponsive
controller cannot leave the guard waiting indefinitely. It is not installed or
connected to desktop launching yet. The host-side attestation and GUI runtime/
permission integration are still required; this helper alone is not a sandbox.

Native Wayland readiness is a prerequisite. Next gates must exercise isolated
editor/browser/archive/document use, explicit file selection and revocation,
separate instance data, blocked host/session-service access, cross-instance
attacks, useful network choices, restart behavior and measured app performance.
Flatpak installation or an exported desktop launcher alone is insufficient.
