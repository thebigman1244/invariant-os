# Local VM validation

Development must not incur cloud-service charges. GitHub Actions is disabled
for the repository, and its three workflows are also manually disabled. This
prevents a newly added workflow from starting a runner. Keep the repository private and
use local source, package and VM checks. A local VM consumes the computer's CPU,
memory, storage and electricity; it does not need a paid runner or subscription.

Current source also adds recursive functions to both original languages. The
39 native compiler cases pass locally, including 18 function cases and the
corrected entry/function-label collision. The 45-condition native gate requires
the actual app compiler to execute both recursive examples. The new package,
installed private runtime and replacement ISO retain their separate acceptance
steps. Windows currently lacks the seven-GiB host headroom required by the local
VM controller; leave that guard intact and continue bounded source work.

Compiler project I/O now has actual Linux descriptor and Windows NTFS
directory-handle checks. The old FIFO hang and redirected outside-file overwrite
are reproduced in temporary folders; corrected cases retain outside files.
The Windows targeted group passes 62 cases with 36 expected Linux-only skips,
including in-place junction attacks. The next installed gate requires 306
runtime cases without skips, 45 native conditions and 16 basics. These local
checks do not accept the updated private runtime or a replacement image.

## Local image builds

The corrected `4f2c616` build now completes locally: 3,248,422,912-byte ISO,
successful final-SquashFS runtime verification, empty root/container service
groups and clean VM shutdown without forced poweroff. Its actual minimal Debian
source checks pass 585 cases with 185 expected environment skips. Build duration
is 3151.75 seconds; service accounting excludes daemon-owned Docker children and
does not establish whole-build CPU or peak memory. The successful construction
does not by itself accept export, new-image boots or fresh installation.

Its subsequent read-only export and one actual offline UEFI Wayland boot now
pass, including both languages, bundled private-runtime checks, the real global
Terminal shortcut and picker cancellation, four viewed frames and clean shutdown.
See the [current image record](VALIDATION.md#current-local-iso-and-desktop-boot)
for exact source/hash bindings, the retained failed first audit transfer and
remaining firmware/session coverage. New boot artwork has separate
menu-only BIOS/UEFI visual evidence; it is not yet embedded in this ISO.

The same ISO now completes a fresh UEFI installation and passes original
installed offline first use, with clean shutdown and an independent review that
retains the controller's cursor-framing failure. A snapshot preserves that state
before updates or refresh. The first full installed run passes 265 runtime cases
without skips and all 16 basics, but fails native C-project persistence. Its
negative result is retained. A corrected checkpoint-writer fixture at `db1c902`
now passes 265 runtime cases without skips, 41 native checks, 16 basics and clean
shutdown with seven actual frames reviewed. This updated-source package remains
separate from original ISO acceptance. See the [fresh-install record](VALIDATION.md#fresh-installation-of-the-local-iso)
for exact scope, retained failures and source/package bindings.

The longer native repeat subsequently reached 66 successful fresh sessions,
then failed after KDE's idle lock activated. That failure remains recorded.
The harness now temporarily inhibits locking through an owned D-Bus connection;
it releases that connection without changing lock configuration. The real KDE
handoff/release probe and 698 local source cases pass (37 expected skips).
The current 45-condition native gate and long repetition still need an actual
updated-source run. GitHub Actions remains disabled; these checks run locally.

Run the supplied Debian builder only inside a disposable Linux VM or container
host. Keep its output on the dedicated development drive. The image build
script caps inherited open-file limits at 65,536 and preserves a lower limit.
This bounds APT's descriptor scan when live-build invokes it after unmounting
the chroot's proc filesystem; see the [APT 3.0.3 implementation](https://github.com/Debian/apt/blob/3.0.3/apt-pkg/contrib/fileutl.cc#L872-L892).
The limit applies to the build and its children, not the booted OS's app policy.

The free local `f561ce5` build exposed an inherited limit of 1,073,741,816 at
cache cleanup. Its actual labelled container's six processes were bounded to
65,536 in place, with the container identity and resulting limits recorded.
The same build proceeded into the desktop package stage. It was not restarted;
the running source remains `f561ce5` with that recorded environment adjustment.
The source fix also passes shell syntax/ShellCheck and actual child-process
checks for both a high inherited limit and a lower 1,024-file limit, while
leaving the parent process's limits unchanged.

A completed build still needs checksum/provenance verification, actual ISO
boots, fresh installation and review of its resulting desktop. Build progress
alone is not acceptance of a new image.

That `f561ce5` build subsequently stopped at the managed-runtime image hook:
the live-build chroot root was a directory rather than a mount point, so
unshare could not set its propagation. All container/root service groups were
empty and kernel-confirmed shutdown was clean, without a forced stop. Its
negative result and logs are preserved; it produced no replacement ISO.

Image builds now enter a private mount namespace before live-build starts.
The runtime hook creates a temporary recursive bind in another mount namespace,
enters that root mount and runs the unchanged administrator refresh. It checks
unmount and directory cleanup on success or failure. This preserves the runtime
job supervisor's normal private PID/proc/mount behavior and its refusal paths.
An actual disposable chroot test reproduces the old error, exercises the new
hook with the real job supervisor, checks distinct PID/mount identities and
verifies unchanged parent mounts plus removed temporary roots after both zero
and nonzero exits. The probe replaces refresh's downloads, so the full image
build and boot remain separate requirements.

## Existing candidate

The retained Alpha8 image is from b291faf. Verify its SHA-256 before testing:

    4f4626c4d69fbd191d0b47199c0135f43bc774c7b620d526b23f23ba1cad8845

The image predates private default entries, the fresh-profile shortcut and
the shared resource policy. Testing a newer source package in that image
does not prove those changes are embedded in the original ISO. A new image
and fresh-profile acceptance are still required.

## Linux or Windows with WSL

The installation harness requires Python 3.11+, qemu-system-x86, qemu-utils,
ovmf and xorriso. It selects KVM when available and software emulation otherwise.
Software emulation takes longer; it is still a real x86-64 guest with its own
kernel. No Windows feature, firmware or physical partition changes are needed.

Use a Linux filesystem for the output and prepared payload. The harness uses
Unix sockets, file permissions and read-only sharing. With a checkout on E:,
an ext4 filesystem inside a newly created regular file on E: can provide those
semantics. Format only that new file; never substitute a block device or an
existing filesystem. Mounting the file is host setup, not a guest disk grant.
Run QEMU and the harness as an ordinary user and bound their parent service's
CPU and memory use. Keep credentials and the repository's .git directory out
of the guest.

From a clean checkout, prepare the allowlisted source payload in a new directory:

```bash
GITHUB_SHA=$(git rev-parse HEAD) python3 scripts/prepare-security-source.py /path/on/linux-fs/payload
python3 -u scripts/test-install.py /path/to/verified-candidate.iso \
  --output /path/on/linux-fs/new-install \
  --security-source /path/on/linux-fs/payload \
  --require-managed-runtime --desktop-session wayland --no-export \
  --timeout 14400
```

The harness creates a new 32 GiB virtual disk file and refuses an existing
output directory. The generated installer answers apply only to the VM's
serial-numbered, exactly sized virtual disk. No physical disk is attached.
The test account/password are public disposable fixtures, not user credentials.

The test first uses the image's original tools offline. It then installs the
prepared source package, rebuilds its registered programming runtime and runs
security and native Wayland checks. Retain result.json, progress.json, serial
logs, source-hashes.json, source/package hashes and all screenshots. Current
shared-budget source, including preparation and recovery workers, requires
265 runtime cases without skips, 41 native
checks, 16 installed-system checks, clean shutdown and actual review of six
native frames. Preserve failures and incomplete results explicitly.

The guest's runtime refresh runs in a uniquely named root service with
RuntimeMaxSec=1900, TimeoutStopSec=20 and KillMode=control-group. The host-facing
client also has a deadline; its exit or timeout always stops the owned service
and inspects its state and actual kernel cgroup. The report retains partial
output, service result and empty-cleanup evidence. The guest identity check
precedes every privileged command. This is validation-runner cleanup, not a
change to app budgets or approval/smoke deadlines.

Administrator refresh commands additionally use a private PID namespace and
mount view, a stable supervisor and parent-death signals. A zero-exit command
must reach an empty live-process set during a two-second cleanup grace or it is
refused. Six mandatory runtime cases cover
the namespace/proc view, detached children, command timeout, caller termination,
public CLI parent termination and namespace denial. The public CLI checks its
parent before loading the fixed OS library. A process exiting during procfs
inspection may report either a missing file or a missing process; both are
treated as disappearance, while other inspection errors still refuse completion.
Actual image-builder compatibility remains required. Installed runtime refresh
and inspected empty root-service cleanup pass at `6cdd401`; this lifecycle
layer grants no app permissions and does not sandbox trusted administrator code.

The recovered VirtualBox copy at 792d710 successfully rebuilt its runtime and
verified empty root-service cleanup, then ran all 265 runtime cases without
skips. One process-cleanup test failed on that disappearing-process read race;
the other 264 passed. Clean shutdown passed with the kernel poweroff marker and
no forced stop. Native desktop and benchmark gates were not started. The
failure is retained separately. The corrected `6cdd401` run passes all 265
runtime cases without skips, all 41 native Wayland checks and all 16 basic
checks. All six actual programming/recovery frames were checksum-verified and
reviewed. The 20 paired workflows, source/package identity and actual empty
service/app/preparation/worker cleanup were independently checked. Clean
shutdown passes without a forced stop; the complete controller took 805.187
seconds. This is recovered-copy installed-source acceptance, not a fresh
installation or a new image. The failed original-image offline result remains
unchanged. See [validation](VALIDATION.md#free-local-virtualbox-source-acceptance).

The lifecycle follows the maintained [unshare interface](https://github.com/util-linux/util-linux/blob/master/sys-utils/unshare.1.adoc),
[setpriv parent-death signal interface](https://github.com/util-linux/util-linux/blob/master/sys-utils/setpriv.1.adoc)
and [Linux PID namespace rules](https://man7.org/linux/man-pages/man7/pid_namespaces.7.html).

The installer timeout above does not change application approval deadlines,
resource limits or guest test deadlines. Do not weaken product enforcement
to turn a slow-emulation failure into a pass. Compare paired performance only
within the same guest and identify software emulation in the result; it is
not a hardware performance measurement or dual-boot acceptance.

## VirtualBox guest checks

The guest security, desktop and programming-measurement scripts also recognize
a dedicated VirtualBox test machine. This is guest-check support; an actual
VirtualBox acceptance run is still required. It does not change app confinement,
resource limits, approval deadlines or programming smoke deadlines.

The account must be the ordinary invariant test user on Linux x86-64. The
helper rejects containers and requires matching hypervisor/DMI information,
an actual block device and exactly one 32 GiB hard disk. QEMU retains its
vda disk and INVARIANT_VM_TARGET serial. VirtualBox uses its actual VirtualBox
DMI identity and a SATA sda disk whose udev ATA serial is INVARIANTVMTEST00001.
Only loop, RAM, floppy and optical devices may accompany the one hard disk.
The reported vm_fixture records the provider, raw hypervisor hint and disk
identity; benchmark environment snapshots retain it too.

For a newly created, dedicated test VM, the virtual SATA port's serial is set
with the documented 20-character field:

```powershell
VBoxManage setextradata "NEW-TEST-VM" "VBoxInternal/Devices/ahci/0/Config/Port0/SerialNumber" "INVARIANTVMTEST00001"
```

Use a new file-backed virtual disk and keep the default manufacturer/DMI data.
Do not attach a physical disk or change the identity to pretend to be QEMU.
See [Oracle's disk identity settings](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/AdvancedTopics.html)
and [systemd virtualization detection](https://www.freedesktop.org/software/systemd/man/latest/systemd-detect-virt.html).
The guest checks accept VirtualBox's KVM paravirtualization hint only alongside
its actual VirtualBox DMI and ATA test-disk identity.
