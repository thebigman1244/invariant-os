# Live-image testing

**0.5 is a development alpha with an experimental interactive installer.**
Complete the installation matrix in `INSTALLATION.md` before a physical install.

A successful build does not prove the image will boot. Check the actual results
and record failures rather than assuming these checks pass.

## First test: a virtual machine

Suggested starting allocation: 4 virtual CPU cores and 8 GiB of RAM. Attach the
ISO as a virtual optical disc. No virtual hard drive is required for this test.
Use NAT networking. Do not attach physical Windows disks, raw partitions or
USB storage, and leave shared folders disabled for the first boot.

Test UEFI without Secure Boot **inside the VM** first. This does not require
changing your PC's firmware or Windows boot configuration. Separately test BIOS
and guest Secure Boot later; neither is certified by this starter project.

Choose **Invariant OS (Wayland)**, the normal live entry. SDDM signs in the
temporary `live` user to native Plasma Wayland. The next entry, **X11 compatibility**,
is an explicit choice for graphics compatibility. **X11 fail-safe graphics** adds
Debian's conservative hardware flags. A failed Wayland startup does not silently
switch sessions. Installed users can choose their session at the login screen.
Do not treat that convenience live account as a
secure persistent user account. No SSH server is included.

Verify that the desktop appears, the mouse/keyboard work, and Invariant Center
opens. Test every Launch shortcut. Open Terminal and run:

```bash
invariant info
invariant doctor
ivc run /usr/share/invariant/examples/hello.iv
ivc run /usr/share/invariant/examples/hello.ivl
```

Open a web page, play a test sound, resize the VM display, and test restart and
shutdown. Confirm the first-run checkbox works across logout/login in the same
live session. A fresh boot without persistence resets the live user's changes.

Record the ISO SHA-256, build number, VM application/version, guest firmware,
assigned resources, graphics mode, boot result, desktop result and any errors.

## Bundled programming environment (alpha7 source)

New builds include a root-maintained managed programming runtime. The
image builder obtains its packages from the signed Debian archives; first use
should need no download or administrator refresh. Current source requires an
actual live check before accepting a new image. Run this as an ordinary user:

```bash
invariant-runtime check --image
```

This opens a temporary managed programming session and checks the native
languages, C/Git, Editor and PTY tools. `image_verified` requires the original
bundled generation; it is an image acceptance check, not an update mechanism.
An administrator refresh after system/tool updates intentionally creates a
different generation. Existing sessions retain their older deployed files.

Installed acceptance disconnects the disposable virtual NIC and checks the
original bundled environment before APT or any test package replacement.
A passing later security harness alone does not establish offline first use.
Draft assets retain `managed-image.json` and `managed-runtime-provenance.json`
with the generation/commit identifiers and signed-archive package inventory;
these are not a final file-level ISO inventory or a signed Invariant release.
Before delivery, the builder extracts and verifies these records from the actual
SquashFS. The outer live-build working root is not the final-image package
inventory. `image-runtime-verification.json` records that artifact check; rejected
builds keep their diagnostic ZIP on the private draft.
Older alpha5 images do not include this feature. Alpha6 built and passed live
Wayland checks, but installed offline first use was refused by its full-status
rule. Alpha7 source retains existing package-record checks while allowing
installer additions/four live-only removals; its new-image/offline acceptance
is still pending.

## Explicit graphics-entry checks

The image workflow accepts `live_session=wayland`, `x11` or `x11-failsafe`.
Fail-safe testing selects the third live entry and requires all of its actual
kernel options, including `noapic` and `nosmp`, alongside the matching X11
desktop, native Qt example run and bundled offscreen programming check. The
serial reader augments the root-owned readiness report with `/proc/cmdline`
from the running guest, with bounded checksum-framed transfer. Menu labels alone
do not establish which options booted. Normal Wayland/X11 checks reject fail-safe
options. This harness can test an already-retained image; an actual fail-safe
boot still needs acceptance.

## Verify the downloaded image

Use the ISO row from `SHA256SUMS`, not the checksum of the download ZIP. On
Windows, PowerShell can calculate the hash without modifying the image:

```powershell
Get-FileHash .\invariant-os-0.5.0-alpha7-amd64.iso -Algorithm SHA256
```

Compare the complete hash with `SHA256SUMS`. This checks file integrity, not
whether you should trust the builder or whether the operating system is safe.

## Physical PC testing comes later

A live system can access attached disks when explicitly instructed. The
separate installer boot entry can modify disks after interactive confirmation.

Do not install, format, resize, mount Windows read-write, change firmware
security settings, or choose a target disk based on this document. Before a
later installation, independently verify backups, recovery-key availability,
actual disk layout and the intended installation target.

The RTX 3070, Wi-Fi chipset, both monitors, high-refresh operation and power
management need real hardware testing. This image has no NVIDIA-specific driver
setup. A VM test cannot certify those features. Windows remains untouched by
the GitHub build and by a VM with no physical-disk passthrough.

## Failure information

The GitHub image workflow includes actual ISO boots through BIOS and UEFI,
attaching no hard disks or network adapters. Download the specific run's
`boot-evidence-RUN-ATTEMPT.zip` from its private draft release for the
JSON results, serial output and desktop captures. Readiness requires both
native language examples to succeed as `live`, the requested compositor,
the matching active login session, an actual display socket and completion of
the startup splash. The host rejects black, cursor-only and small-logo frames.
The extended harness requires the matching native Qt backend and exercises both examples
inside the actual Invariant Terminal and saves another capture. Review those
images; a nonblank framebuffer alone cannot establish desktop usability.
Serial-console session logs are saved after the desktop check. These checks
do not exercise an installed system.

The workflow's `live_session` input defaults to `wayland`. Retest the saved
candidate with `live_session=x11` to select the second boot-menu entry, with
both BIOS and UEFI. These are independent results; neither substitutes for the
other. `scripts/check-boot-menu.py` also inspects the actual generated menus,
kernel/initrd paths, live identity and session options before ISO delivery.

For build failures, use the first actual error in `build.log`, not only the final
exit-code line. For desktop failures, capture the relevant message or a screenshot.
Redact any personal information before posting logs publicly.

## Reference

Debian's live-image basics and VM testing:
https://live-team.pages.debian.net/live-manual/html/live-manual/the-basics.en.html
