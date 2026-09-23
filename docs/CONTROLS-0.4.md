# Invariant OS 0.4 — Software & System Controls

Version: 0.4.0-alpha1. Live-only Debian 13 / KDE prototype, September 23, 2026.
This source release does not add an installer, persistent storage, automatic ISO
upgrades, a package repository, a mandatory account, advertising or telemetry to
Invariant Center. Keep your working previous ISO; validate the new image in a VM.

## Implemented controls

### Software

Center reads visible desktop application launchers and provides a local name and
description filter. It deliberately labels this as launcher inventory, not every
installed package, a trust verdict or proof the application still works. No Exec
field from inventory is executed. Browse/install and installed-app buttons open
KDE Discover. Discover, PackageKit and its Flatpak backend handle authorization,
dependencies, transaction progress and errors in their own window. Center does
not elevate itself or start automatic installs. Existing native packages remain.

### Startup

Read XDG .desktop application autostart entries. Disable or enable supported
entries using personal overrides in $XDG_CONFIG_HOME/autostart (normally
~/.config/autostart), not edits to /etc. A confirmation explains next-login
semantics. Disable does not stop an application or uninstall it. Additional
OnlyShowIn, NotShowIn, TryExec and desktop conditions are reported where understood.
Use system default removes an existing personal override only when a corresponding
system entry exists. This may enable or disable that application depending on the
system default. Common authentication, shell, power and Invariant initialization
components are protected from this basic editor. KDE's startup settings remain
available for unsupported entries.

Before each change a private-permission JSON backup of the prior personal bytes
is written below ~/.config/invariant/autostart-backups (or the XDG equivalent).
These are plaintext, not encrypted, and can contain original command paths. Undo
works in last-in-first-out order while this Center process stays open; external
edits make an undo refuse rather than overwrite newer work. Backups remain after
undo. Session-kit export does not include startup files or these backups. Broken,
linked, malformed and non-Application entries are not edited here; a minimal
Hidden-only mask written by another program may require KDE's settings editor.
Neither startup services nor shell scripts nor restored-window sessions are
controlled by this page. Root and app-preview mode disable mutations.

### Updates

The explicit local-cache button uses python3-apt in a separate process and does
not refresh repositories, mark packages or commit transactions. It shows cached
candidate versions, source labels, read time, interrupted package state and
broken dependency counts when available. Read time is NOT the last successful
online refresh time. Zero candidates is NOT an up-to-date verdict. Holds, source
policy and dependency resolution can affect what is actually installable. This
list excludes Flatpak, firmware and new Invariant ISO releases. Missing tools,
errors and timeouts are visible, not converted to a successful empty result.

Open Discover's Updates page for online checks and package transactions. The
results remain in Discover; Center does not claim to have installed an update.
Package updates do not merge GitHub commits or replace your booted Invariant ISO.
No new third-party Flatpak remote is added automatically. Sources opens Discover
Settings; using a source requires a deliberate user action and trusting it.

### Activity

CPU is a two-sample estimate from /proc/stat; the first sample is unknown, not a
false 0%. Memory uses MemAvailable, which accounts for reclaimable memory. Swap
absence is distinguished from an unreadable value. Show home and root filesystem
space separately; a live overlay can be RAM-backed, and both paths may refer to
the same filesystem. Do not add the capacities. Resource warnings are thresholds,
not a diagnosis or proof a browser/driver is healthy. Sampling occurs every two
seconds only while the page is visible and not paused. No background history,
network telemetry, process termination or automatic cleanup is added. Inside a VM
these readings describe the guest's allocation, not the Windows host. Detailed
process inspection opens the existing Plasma System Monitor.

### Flatpak permissions

List apps and configured remotes in the default user and default system Flatpak
installations. Local reads do not contact remotes. Explicitly custom-named system
installations are outside this inventory. Partial/unavailable scopes are labeled.
Open KDE's Flatpak settings module for actual permission changes. These controls
do not constrain native Debian applications, all browser website permissions or
already-exposed data. Broad permissions can weaken sandbox isolation. Portals
have their own access rules; restart affected applications after changes. No
sandbox, signature, certificate check or confirmation safeguard is disabled.

## Responsiveness and limits

Desktop/APT/Flatpak metadata uses cancelable QProcess children with a 35-second
deadline and a two-MiB output limit. Application inventory has entry and time
limits. Startup inputs are bounded regular files; linked write targets and paths
outside the configured per-user location are refused. These limits are not a
claim of a comprehensive security audit. Keep authorization dialogs and use only
software sources you trust.

## What remains temporary

In this live image, applications, downloads and changed settings normally vanish
on a fresh boot unless persistence is separately configured. Installing a large
application can exhaust writable space or RAM. Export notes/session kits to a
host-visible folder. Startup backups and Flatpak installs are not in session kits.
Do not add important work only to the guest. Persistent installation to a test
VM's disposable virtual disk is a separate future milestone.

## Commands inside the VM

- invariant software
- invariant startup
- invariant updates
- invariant activity
- invariant permissions

All open named Center pages. The corresponding invariant-center --page command
also works. Existing invariant info, doctor, launch and center commands remain.
No commands in this list install or remove a package.

## First-boot acceptance test (not yet performed for this source release)

1. Boot a fresh 0.4 ISO, not a saved VM state. Confirm 0.4.0-alpha1 in Center and
   that prior wallpaper, launcher, notes and session-kit tools are intact.
2. Software: read/filter local launchers, open Discover and load its catalog.
   A missing or empty online source is not a successful app-installation test.
3. Activity: stay on page for two samples, then open the browser. Check guest RAM
   and CPU without assuming they identify the cause of a freeze. Navigate away
   and back; sampling should pause when hidden.
4. Startup: use only a nonessential app entry. Disable it, then Undo. Confirm the
   prior setting returns. Do not disable authentication or power components.
5. Updates: local-cache read must state no online check, even with zero candidates.
   Open Discover Updates separately and review its actual result.
6. Permissions: no apps/remotes can be normal. Verify unavailable/partial scopes
   are shown explicitly and the KDE module opens. Do not add a remote just to
   make the list nonempty.
7. Close and reopen Center; recheck notes, theme and launchers. These checks still
   do not constitute driver, installer, update-recovery or physical-hardware QA.

## Build and regression checks

Check source now has a second, Debian 13 offscreen GUI smoke-test job. It uses an
unprivileged disposable Docker container, a read-only source mount and real Qt;
only that container installs its test dependencies. It exercises window creation,
controls, temporary-file startup undo and local metadata processes, not KDE
D-Bus, a real display session or package installations. This job is supplied but
was not executed in the authoring environment. Both source and GUI jobs should
pass on your feature branch before manually requesting the ISO build. Existing
image hooks repeat the GUI checks and confirm the required packages. Full ISO
construction and a fresh boot remain necessary. See the delivery VALIDATION.md
for the exact checks that were actually run.

The existing build-live.yml, Dockerfile, live boot config, 010 login hook, 020 VM
hook, browser policy, X11 compositing preset and desktop.list.chroot are unchanged
relative to 0.3. A new controls package list is used instead of editing your
manual user-setup correction. 030's release assertion changes from 0.3 to 0.4.

## Upstream references

- XDG autostart: https://specifications.freedesktop.org/autostart/latest/
- Discover: https://packages.debian.org/trixie/plasma-discover
- Flatpak backend: https://packages.debian.org/trixie/plasma-discover-backend-flatpak
- Permissions module: https://packages.debian.org/trixie/kde-config-flatpak
- APT cache: https://apt-team.pages.debian.net/python-apt/library/apt.cache.html
- Linux proc: https://docs.kernel.org/filesystems/proc.html
- Flatpak sandbox: https://docs.flatpak.org/en/latest/sandbox-permissions.html
- CLI reference: https://docs.flatpak.org/en/latest/flatpak-command-reference.html
- Branch build: https://cli.github.com/manual/gh_workflow_run
