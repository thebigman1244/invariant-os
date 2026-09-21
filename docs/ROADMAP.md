# Roadmap with exit criteria

## 0.1 — live prototype (current source)

First exit criteria: a recorded successful ISO build, UEFI and BIOS VM boots,
working desktop login, all eight shortcuts, Center settings and clean shutdown.
Source checks alone do not satisfy this milestone.

## 0.2 — desktop identity

Choose the final layout and palette. Build a maintained Plasma look-and-feel
package, wallpaper, panel defaults and launcher customization. Add tests for
new-user defaults and upgrades that preserve an existing user's choices.

## 0.3 — hardware validation

Test the actual AMD desktop, RTX 3070, networking, sound, both displays and
high-refresh operation. Choose the NVIDIA driver path from current Debian/NVIDIA
documentation. Separately validate Secure Boot, suspend/resume and updates.
Do not claim higher game performance without matched measurements.

## 0.4 — useful custom features

Prioritize an actual need: a project launcher, development environment profiles,
or a game launcher integration. Build one end-to-end feature at a time. Adding
links to existing tools is useful, but is not the same as implementing those tools.

## 0.5 — controlled installation

Add and test an installer in disposable VMs first. Cover a blank drive, a second
drive, EFI reuse, encrypted Windows detection, interrupted installation and
recovery. No unattended destructive defaults. Test backup/recovery procedures.
Inspect the real PC's layout before advising any partition changes.

## Before a public supported release

Pin and audit the release toolchain, preserve source/license compliance, add
signed updates and image verification, test upgrades and recovery, publish
known limitations, and establish a maintenance process. Name/domain/trademark
clearance remains separate from a search for identically named distributions.
