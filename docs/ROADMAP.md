# Roadmap and exit criteria

## Development order

Use the Pi-hosted VM for ongoing testing. Keep builds and source on E: and
retain the working VM disk when trying a new image. The amd64 guest uses
software emulation on the ARM64 Pi, so distinguish emulation delays from
problems that also reproduce on an x86-64 VM.

1. Rebuild with the installer mirror fix and complete a fresh installation
   without manual repairs. Verify installed-disk boot, login, updates, terminal
   and both languages, then retain the image hash and installation evidence.
2. Make the VM useful for regular programming: reliable desktop access, a
   repeatable create/edit/build/run workflow, persistent projects and settings,
   and a saved disk copy before testing upgrades.
3. Develop the languages and terminal in small iterations, with working native
   examples and regression checks for each addition. Test those changes in the
   Pi VM and record usability problems during real work.
4. When the user decides the VM is ready, complete the remaining installation
   matrix and actual-PC checks before choosing a physical dual-boot target.
5. When the user approves publication, complete the release and maintenance
   work below, then publish a version with its checksums and known limitations.

The current repository and image candidates remain private during these stages.
Passing automated checks supports the decision to test further; it does not
replace the user's decision to move to dual boot or a public release.

## Current: 0.5 development alpha

Debian 13/KDE base, existing Center and controls, original native compiler for
Invariant and Invariant Low, original terminal frontend with a Linux PTY, common
development toolchains and an interactive Debian live installer recipe.

Exit criteria: all source and Qt checks pass; package and ISO build; actual ISO
boots through both BIOS and UEFI; packaged language examples run as the live
user; desktop login and terminal are usable. Record source commit, checksums,
logs and boot evidence. Passing source tests alone does not satisfy this stage.

## Installation milestone

Complete the [installation matrix](INSTALLATION.md) on disposable virtual disks:
blank UEFI and BIOS installs, chosen-disk isolation, installed user login without
live auto-login, EFI/Windows preservation, cancel/recovery behavior and updates.
Keep ordinary development in the Pi VM while these checks progress. After the
user chooses to move toward dual boot, inspect the actual PC and test its
graphics, networking, audio, displays, suspend and Secure Boot requirements
before an approved physical install.

## Language/toolchain milestone

Define and version both language specifications. Add function calls, structs,
arrays/slices, explicit low-level allocation, a small standard library and
modules. Add source locations to the IR and usable debug information. Expand
native differential/fuzz testing and specify ABI interoperability. Add tools
for projects, formatting, diagnostics and editor integration. Self-host the
compiler only after the language can express and validate it.

## Terminal and programming workflow milestone

Add robust alternate-screen behavior, application cursor modes, terminal mouse,
complete Unicode/IME handling, persistent preferences and better scrollback.
Validate interactive editors, SSH, debuggers and build tools. Add a project
workspace UI that connects the terminal, editor and native compiler.

## Desktop and reliability milestone

Improve the maintained Plasma integration, accessibility and multi-monitor
behavior, preserve user settings on upgrades, and test a signed update channel
with rollback/recovery. Measure resource use and performance with repeatable
workloads before making performance claims.

## Longer-term original systems work

Keep the practical Debian/Linux development desktop usable while replacing
components one at a time behind documented interfaces. A research kernel or
bare-metal language target is a separate track requiring its own drivers,
memory/process model and compatibility design. It does not replace the Linux
kernel in the current Debian-based image.

Before a supported public release: pin/audit the build chain, preserve source
and license obligations, test upgrades and recovery, publish known limitations
and establish maintenance. Name/domain/trademark clearance is separate work.
