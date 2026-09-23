# Invariant OS 0.3.0-alpha1 — Desktop & session kit

This is a live-only testing image, not an installer or a complete custom shell.
It includes the previous 0.2 Workbench features and 0.2.1 VM compatibility settings.

## Included

- Original Invariant Field wallpaper at 3840 × 2160, editable SVG source, and an
  Invariant application/menu icon. No third-party wallpaper is redistributed.
- Invariant Dark KDE application palette and matching Center colors.
- A fresh-profile panel preset: bottom edge, 48-pixel height, Invariant menu icon,
  and pinned Center, Quick Launcher, Firefox, Dolphin, Konsole and Kate entries.
  This configures KDE's existing panel; it is not a newly written taskbar.
- Invariant Quick Launcher: native searchable catalog of apps, settings and saved
  workspaces. Type a search, select with arrows, press Enter; Escape closes it.
  Find it in the application menu/panel, run `invariant launch`, or press
  Ctrl+Space while Center is active. No new desktop-wide shortcut is installed.
  This searches our curated catalog, not every installed app or every file.
- Center's Notes & backup page: a plain-text scratchpad with debounced local save,
  explicit text export and a portable JSON session kit.
- Session-kit import/export for notes, Center theme, show-on-login preference and
  saved application groups. Imports are bounded and validated; workspace targets
  must already exist in the fixed application catalog. Import never executes text.
- A local pre-import backup of the replaced Center settings. Import that JSON to
  restore them. This is NOT system rollback, browser backup or disk backup.
- One active Center per preferences file to prevent conflicting note edits.
  A second request asks the existing Center to focus/open Notes; activation may
  take a few seconds. Preview settings use a separate namespace.

## What carries between images

Nothing is automatically persistent in this live image. Local autosave is useful
within the current session, but it is still lost at shutdown without persistence.

Use Notes & backup → Export session kit. Choose a host shared folder or other
storage outside the temporary live filesystem. A folder merely named Downloads
inside the live VM is NOT enough. Verify you can access the exported file on the
host before shutting down. On the next image, choose Import session kit.

A kit is plain-text JSON and includes your notes. Do not put secrets in notes or
publish a kit containing private information. There is no cloud sync or account.
The kit does not include installed software, documents, panel layout, browser
history, logins, extensions, network credentials or external workspaces.

Notes are capped at 100,000 characters. Kits are capped at 1 MiB, 20 saved groups
and 8 supported app targets per group. Invalid input is rejected rather than
partially imported. The exported file format is schema 1 and is versioned.

## Desktop application behavior

The one-time preset is gated by a marker copied from `/etc/skel` into a *fresh*
profile. Existing user profiles do not acquire the marker merely by installing
the desktop package. Normal logins do not repeatedly reset customized settings.
The initializer backs up existing first-login Plasma config files before its
first attempted update. It uses a bounded, non-root D-Bus request and does not
remove panels or widgets. Failure cannot block login; colors and artwork remain
installed and can still be selected manually.

The preset does not enable compositing or Firefox GPU acceleration. A live boot
is still required to verify its appearance, plugin behavior and browser stability
in your VM. No performance increase or freeze fix is claimed by this release.

## Compatibility and identity

Login stays `live` / `live` with the existing automatic-login setup. `user-setup`
remains explicitly included. Debian repositories, APT signature checks, browser
sandboxing and upstream credits are retained. `/etc/os-release` is not replaced.
The Debian base is still deliberately visible in system compatibility information.

The changes are desktop/application defaults, not a new kernel, a new package
manager, a signed update service, recovery environment or dual-boot installer.
No Windows partitioning or boot configuration changes are part of this patch.

## Test the resulting image

Fresh-boot the 0.3.0 ISO, rather than resuming a VM saved state from an earlier ISO.
Check Center reports 0.3.0-alpha1. Check the wallpaper and pinned shortcuts.
Run `invariant doctor`. Try the launcher, settings, browser and a small storage scan.
Write test notes, export to a host-visible folder, change the notes and import the
kit. Confirm the imported notes and that a pre-import backup was created. Import
that backup to check restoration. Never use irreplaceable data for the first test.

## Developer checks

`python3 scripts/check.py` runs source compilation, tests and available validators.
`python3 scripts/make-deb.py --output /tmp/invariant-package-check` creates the
package without installing it. The live-image hooks run Center's offscreen widget,
search, notes and import/export smoke tests plus Quick Launcher's smoke test inside
the Debian build filesystem. Neither test is a VM boot or a browser runtime test.

The delivery includes a separate VALIDATION.md recording what was actually run in
the authoring environment and which tools could not be installed there.

## Primary implementation references

- Plasma scripting and D-Bus: https://develop.kde.org/docs/plasma/scripting/
- Panel, widget and wallpaper API: https://develop.kde.org/docs/plasma/scripting/api/
- Debian qdbus-qt6: https://packages.debian.org/trixie/qdbus-qt6
- Applying patches: https://git-scm.com/docs/git-apply
- Branch-specific builds: https://cli.github.com/manual/gh_workflow_run
- Artifact download: https://cli.github.com/manual/gh_run_download
