# Installation and dual-boot status

0.5 enables the **interactive Debian Installer in live mode** in the ISO boot
menu. It copies the customized live filesystem, then uses Debian's normal
user and bootloader configuration stages. A plain Debian net installer would
not automatically install the Invariant layer; this is why `live` mode matters.

The default boot-menu entry remains the temporary live desktop. Starting the
live desktop does not start installation. No unattended partitioning or
partition-answer preseed is supplied. There is no custom disk writer or GUI
installer in Center. The desktop does not invoke the installer, avoiding its
separate live/installer kernel matching requirement.

Primary implementation references:

- [Debian Live: installer integration](https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-installer.en.html)
- [trixie live-build options](https://manpages.debian.org/trixie/live-build/lb_config.1.en.html)

## Current development and retained Pi VM

The user found the Pi's x86 emulation too slow for regular interactive use.
Continue source development on E: with Windows/WSL and x86-64 CI; a Pi desktop
session is not required for each iteration. Keep the Pi's working disk, settings
and backup while validating new images on separate disposable disks.
Before replacing a working installation or testing upgrades, shut it down and
save a copy of its QCOW2 disk and matching UEFI variables. A live disk copy is
not a consistent backup.

The last validated alpha1 ISO installs with main, security and updates repositories
configured automatically and passes all 16 installed-system checks without a
repair. The complete test also passed a clean guest shutdown; see the current
[validation record](VALIDATION.md#current-candidate).
Continue testing complete programming sessions: create/edit source, compile and
run both languages, use the terminal and standard development tools, save
projects and confirm that projects and settings persist after restarting.

Private graphical access from Windows now uses Raspberry Pi Connect screen
sharing. The Pi runs a small headless Wayland session with a fullscreen viewer
of the guest. See the operating instructions below. Clipboard transfer to the
guest, everyday editor use and long sessions still need usability testing.
Dual boot and publication wait until the user decides this testing stage is ready.

## Eventual target for the current Windows PC

Keep development source and image artifacts on E:. The preferred eventual OS
target is an additional dedicated SSD with GPT, its own EFI System Partition
and an ext4 Linux filesystem. Keep Windows on its existing SSD and retain the
existing data drives. This gives the programming environment SSD performance
and keeps each operating system's boot files on its own disk.

Use the firmware boot menu to choose between the two systems initially. The
exact target device and partition sizes depend on the SSD available at install
time and must be checked against its identity and the VM installation results.
This is a proposed layout, not an installation that has been performed.

## Acceptance tests still required before a physical install

| Scenario | Required result | Status |
| --- | --- | --- |
| Blank virtual disk, UEFI/GPT | Install, create user, reboot without ISO, login, native compiler and terminal work | Passed all 16 fresh checks and clean shutdown on e9f98e2 with automatic APT setup. Separate Pi VM passed X11 password login after its older image's APT repair |
| Blank virtual disk, BIOS | Install and boot from disk | Pending |
| Two virtual disks | Install onto the chosen disk; other disk unchanged | Pending |
| Existing Windows/EFI | Preserve Windows, EFI files and bootability; both systems boot | Pending |
| Existing BitLocker/device encryption | Document recovery-key handling and Windows access | Pending |
| Cancel before write confirmation | Disks unchanged | Pending |
| Installed login | No temporary live auto-login; new user and sudo work | Passed serial/X11 password login, sudo and live-account removal |
| Installed graphical terminal | Qt/PTY input/output and both native examples on the installed X11 session | Passed on Pi VM after disabling compositing |
| Private remote desktop from Windows | Normal password login, mouse/keyboard, terminal and connection recovery | Passed through Pi Connect; VM survives a Connect service restart |
| Saved project and settings | Source/binaries persist and run after a clean shutdown and cold start | Passed for both starter programs and the remembered X11/compositing settings on the Pi |
| Recovery | Existing OS and EFI recover after interrupted installation | Pending |
| Actual PC | Graphics, network, audio, displays, suspend and updates pass | Pending |
| Secure Boot | Boot and installed driver signing verified separately | Pending |

Automated diskless boot checks do not satisfy these installation tests. The
installer is experimental until those outcomes are recorded. Physical dual
boot requires inspecting the actual partition/EFI/encryption layout and
preparing backups and recovery media before approving any disk changes.
No physical partitions or boot settings are changed by this source work.

The earlier `36add91` candidate needs an installed APT source repair. Its
live-build data excluded the installer mirror component, so the installed
system had only disabled CD-ROM entries. The Pi VM has been repaired and can
fetch signed Debian indexes. The rebuilt `e9f98e2` ISO includes the missing
component and passed all fresh installed-system checks without a source repair.
See the [validation record](VALIDATION.md#current-candidate) for the complete
installation/shutdown result and image/harness provenance.

## Repeatable VM installation test

`scripts/test-install.py` runs the actual Debian live installer from the
unchanged ISO, creates one new 32 GiB QCOW2 disk and boots that disk in a second
QEMU process with no ISO, direct kernel or initrd attached. The output directory
must not exist; existing disks are refused. Generated test-only preseed answers
check the virtual disk's serial number, capacity and single-disk identity before
allowing partitioning. These answers are never included in the distributed ISO.

On a 64-bit Linux host, install `qemu-system-x86`, `qemu-utils`, `ovmf` and
`xorriso`, then run the harness as an ordinary user with Python 3.11 or newer:

```sh
python3 scripts/test-install.py /path/to/invariant-os-0.5.0-alpha1-amd64.iso \
  --output /path/to/a-new-test-directory --timeout 7200 --no-export
```

The harness uses OVMF UEFI, 3 GiB RAM, two virtual CPUs and a NAT network adapter.
An ARM64 host such as a Pi 5 uses x86 software emulation even if its own
`/dev/kvm` is available. Matching x86-64 hosts can use KVM. No physical disk is
attached and no guest network port is forwarded to the host.

The VM-only login is `invariant` with password `invariant-vm`; it is not a
personal credential. Checks cover a normal user and password-based sudo, an
ext4 disk root, GPT/UEFI, removal of the live account and live auto-login,
native examples in both languages, an offscreen Qt terminal smoke test,
C compilation, Python venv creation, development tools and an authenticated
APT index refresh with enabled main, security and updates binary repositories.
The test powers off
afterward. Keep `result.json`, logs and the greeter capture for review. These
checks do not authenticate a graphical desktop session.

Without `--no-export`, a successful test also creates a VirtualBox VDI. The
manual image workflow exposes `test_install=true` for the same installation
test, with `install_timeout_seconds=7200` by default. A software-emulated run
exceeded the former 40-minute limit during final initramfs generation. Current
development uses free local tests; repository-level GitHub Actions is disabled.
The retained Alpha8 image omits the zstd command, so initramfs-tools reports a
gzip fallback when rebuilding the installed boot files. The next-image package
list explicitly includes zstd because APT recommends are disabled. The image
hook checks the installed package and runs its compression/decompression binary
on a small known input. This change still requires a new image and installed boot verification; no timing improvement
has been measured. Local QEMU uses KVM when available and TCG otherwise.

Per-run progress and evidence are retained on the private draft candidate.
Set `export_vdi=true` to additionally split a successful compressed VDI into
checked download parts; that export is off by default for Pi-focused testing. Use
`scripts/restore-vm.py` to verify those parts and restore a new VDI file.

## Operating the provisioned Pi test VM

The current Pi test workspace is `~/invariant-os-vm`. Its local control helper
uses the verified disk-only QEMU command and keeps the same QCOW2 disk and UEFI
variables across starts. It refuses to start before the installation checks
pass or when another Invariant instance is already running.

From the Pi's Raspberry Pi Connect remote shell:

```sh
cd ~/invariant-os-vm
python3 vm-control.py status
python3 vm-control.py start
python3 vm-control.py console
```

Log into the guest as `invariant` with the VM-only password `invariant-vm`.
Press Ctrl+] to detach from the guest console and return to the Pi shell.
To request a normal guest shutdown, run `python3 vm-control.py stop` from the
Pi shell and wait for `status` to report that it has stopped.

For the graphical desktop, open Raspberry Pi Connect on Windows, choose
`Jarvis-home` → **Connect via** → **Screen sharing**, then log in as `invariant`
with the VM-only password `invariant-vm`. If the browser says the session ended,
use **Reconnect**. The serial console remains available through **Remote shell**.

The host uses full Connect 2.13 with WayVNC, labwc and virt-viewer from the
official package repositories. The headless Wayland output is 1280×800 at 30 Hz.
The viewer connects to QEMU's SPICE Unix socket inside a mode-0700 runtime
directory; no TCP VNC, SPICE or RDP listener is exposed. Connect carries the
authenticated browser connection. The guest remains a separate Debian 13 VM.

`invariant-vm-desktop.service` is an enabled host user service for the viewer
session. `vm-control.py start` starts QEMU in its own transient user service,
`invariant-vm-qemu.service`. A Connect service restart was tested: the QEMU PID,
logged-in desktop and terminal programs survived. The viewer waits while the
guest is stopped and follows the runtime metadata after a new start.

The amd64 guest runs under TCG software emulation on the ARM64 Pi, with
substantially slower execution than a matching x86-64 host with hardware
virtualization. Normal typing was verified; an unrealistically fast automated
keyboard burst lost characters. Browser clipboard buttons are not yet a
verified Windows-to-guest clipboard workflow.

The previous `browser-vault-vm.service` was stopped to free RAM, retaining its
disk and configuration. After the Invariant VM has fully stopped, restore it
with `sudo systemctl start browser-vault-vm.service`. The two VM memory
allocations do not fit together on this 8 GiB Pi.

The VM uses the remembered Plasma X11 session with KWin compositing disabled
for reliable display under TCG. Its user shortcut service has a 120-second
startup limit in `~/.config/systemd/user/plasma-kglobalaccel.service.d/50-invariant-vm.conf`;
the upstream 5-second limit was too short under emulation. These are VM user
settings, not changes to the ISO's general graphics defaults.

An installed desktop startup also aborted because the activity manager was
not ready. The VM's per-user `plasma-plasmashell.service` override now wants and
starts after `plasma-kactivitymanagerd.service`; both have a 180-second startup
limit. A cold start then displayed the Invariant wallpaper and apps without a
manual shell restart. The VM's KScreen service also has a 180-second startup
limit; its upstream 5-second limit timed out under emulation. After restarting
that service, the guest user manager reported no failed units.

The VM has a starter project at `~/Projects/InvariantHello`: source in both
languages, compiled native binaries, build instructions and `SHA256SUMS`.
Use Kate to edit the source and Invariant Terminal to build and run it.
Both are open in that project after the cold-start persistence check. Source
and binary hashes matched, and both saved native programs ran successfully.

A cleanly stopped, independent backup of the working VM is retained on the Pi
at `~/invariant-os-vm/backups/desktop-788fdc5-20261016`. The QCOW2 disk and matching
UEFI variables were copied and their source/copy SHA-256 hashes compared before
restarting the VM. `backup.json` records the hashes and source/package commits.
The disk and firmware variables form a pair; keep both for recovery.
The additional KScreen timeout override was applied after this backup.
