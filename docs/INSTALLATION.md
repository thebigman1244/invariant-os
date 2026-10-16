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

## Proposed target for the current Windows PC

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
| Blank virtual disk, UEFI/GPT | Install, create user, reboot without ISO, login, native compiler and terminal work | Pending |
| Blank virtual disk, BIOS | Install and boot from disk | Pending |
| Two virtual disks | Install onto the chosen disk; other disk unchanged | Pending |
| Existing Windows/EFI | Preserve Windows, EFI files and bootability; both systems boot | Pending |
| Existing BitLocker/device encryption | Document recovery-key handling and Windows access | Pending |
| Cancel before write confirmation | Disks unchanged | Pending |
| Installed login | No temporary live auto-login; new user and sudo work | Pending |
| Recovery | Existing OS and EFI recover after interrupted installation | Pending |
| Actual PC | Graphics, network, audio, displays, suspend and updates pass | Pending |
| Secure Boot | Boot and installed driver signing verified separately | Pending |

Automated diskless boot checks do not satisfy these installation tests. The
installer is experimental until those outcomes are recorded. Physical dual
boot requires inspecting the actual partition/EFI/encryption layout and
preparing backups and recovery media before approving any disk changes.
No physical partitions or boot settings are changed by this source work.
