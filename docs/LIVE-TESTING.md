# Live-image testing

**This prototype has no disk installer. Do not partition your PC for it.**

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

Choose the normal live entry. SDDM is configured to sign in the temporary `live`
user to the Plasma X11 session. Do not treat that convenience account as a
secure persistent user account. No SSH server is included.

Verify that the desktop appears, the mouse/keyboard work, and Invariant Center
opens. Test every Launch shortcut. Open Terminal and run:

```bash
invariant info
invariant doctor
```

Open a web page, play a test sound, resize the VM display, and test restart and
shutdown. Confirm the first-run checkbox works across logout/login in the same
live session. A fresh boot without persistence resets the live user's changes.

Record the ISO SHA-256, build number, VM application/version, guest firmware,
assigned resources, graphics mode, boot result, desktop result and any errors.

## Verify the downloaded image

Use the ISO row from `SHA256SUMS`, not the checksum of the download ZIP. On
Windows, PowerShell can calculate the hash without modifying the image:

```powershell
Get-FileHash .\invariant-os-0.1.0-alpha1-amd64.iso -Algorithm SHA256
```

Compare the complete hash with `SHA256SUMS`. This checks file integrity, not
whether you should trust the builder or whether the operating system is safe.

## Physical PC testing comes later

A live system can still access attached disks when explicitly instructed. Having
no installer is not a guarantee that every action you take is harmless.

Do not install, format, resize, mount Windows read-write, change firmware
security settings, or choose a target disk based on this document. Before a
later installation, independently verify backups, recovery-key availability,
actual disk layout and the intended installation target.

The RTX 3070, Wi-Fi chipset, both monitors, high-refresh operation and power
management need real hardware testing. This image has no NVIDIA-specific driver
setup. A VM test cannot certify those features. Windows remains untouched by
the GitHub build and by a VM with no physical-disk passthrough.

## Failure information

For build failures, use the first actual error in `build.log`, not only the final
exit-code line. For desktop failures, capture the relevant message or a screenshot.
Redact any personal information before posting logs publicly.

## Reference

Debian's live-image basics and VM testing:
https://live-team.pages.debian.net/live-manual/html/live-manual/the-basics.en.html
