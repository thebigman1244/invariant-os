# Invariant OS 0.2.1-alpha1: Workbench + VM compatibility

This is a LIVE-ONLY prototype. No installer, disk partitioner, bootloader
installation or persistence is added. Keep important work outside the live VM.

## Included

The 0.2 Workbench application: searchable app/settings shortcuts, editable app
workspaces, bounded read-only storage scans, local diagnostics, and light/dark
Center themes. Workspaces launch applications; they do not restore tabs or files.

This build additionally includes:
- Firefox ESR hardware acceleration disabled through the local Mozilla policy
  /etc/firefox/policies/policies.json. This is not remote management. Firefox may
  display a managed-browser notice because it reads this locally packaged policy.
- X11 KWin compositing disabled by default in /etc/skel/.config/kwinrc. Expect
  fewer desktop effects and possible tearing; Wayland is not covered by this
  setting. The existing live X11 session selection is preserved.
- Explicit user-setup, libgl1-mesa-dri, Ark and unzip packages. The first preserves
  the earlier live-login fix; the latter tools support local ZIP extraction.
- Browser recovery, Archives, and this offline guide in Center's Apps & settings.
  Browser recovery starts Firefox's built-in Troubleshoot Mode; close Firefox
  first and use its Open option, not Refresh, to avoid a profile reset.
- A build hook checking packages and config files before ISO publication.

## What this does NOT establish

A frozen browser is a symptom, not a diagnosis. Graphics paths, memory pressure,
CPU contention, a problematic page, profiles, virtual disk/ISO I/O, and host
virtualization settings can produce different failures. These conservative
settings target graphics-related failures; they cannot add RAM to the VM, repair
the host, prove the browser is stable or guarantee faster video/3D rendering.
Software rendering may increase CPU use. Preserve your previous bootable ISO.

The ISO workflow builds the packages available from the configured Debian
repositories at build time. No immutable snapshot or bit-for-bit reproducible
build claim is made. Package versions are recorded in packages.tsv.

## What remains enabled / unchanged

Firefox's sandbox, process isolation, certificate checking, and security features
are not disabled by this patch. The APT security/update sources, live login hook,
bootloader choices, Secure Boot configuration, workflows, and upstream license
notices are preserved. We add no network listener, telemetry uploader or account
requirement of our own. Bundled applications retain their own privacy behavior.

## Verify the new live boot

Boot the newly built 0.2.1 ISO from a powered-off VM (not a resumed saved state).
Check `invariant info` or the Center sidebar shows 0.2.1-alpha1. Open Firefox,
browse a simple page, then a normal page you use. Verify the browser and desktop
remain responsive. This actual VM check is still required after a successful
build. Center's diagnostics remain local until explicitly copied and shared.

## Future hardware/performance builds

These are VM-first defaults, not a performance preset for native PC use.
For a future hardware build, remove the HardwareAcceleration policy or choose
true in the source JSON, and change the KWin Enabled setting to true. Adjust
this build's preset assertions in tests/test_vm_compat.py and the 020 hook too.
Do not work around an assertion by removing all validation or security checks.

For a temporary live-session graphics experiment, use normal Firefox/KDE settings
where available; policy-locked Firefox settings require changing the policy and
restarting Firefox. Do not edit personal Windows files to accomplish this.

## References

Mozilla hardware-acceleration troubleshooting:
https://support.mozilla.org/en-US/kb/troubleshoot-extensions-themes-to-fix-problems
Mozilla administrator documentation:
https://firefox-admin-docs.mozilla.org/
Mozilla policy reference:
https://firefox-admin-docs.mozilla.org/reference/policies/
Debian packages:
https://packages.debian.org/trixie/libgl1-mesa-dri
https://packages.debian.org/trixie/ark
https://packages.debian.org/trixie/unzip

No actual freeze cause is claimed to have been diagnosed from this source patch.
