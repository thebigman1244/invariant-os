# Invariant OS 0.2 — Workbench update

Status: source update, not a boot-certified operating system release.
Base: the 0.1 GitHub-ready starter, with the user's confirmed `user-setup` fix.

## Implemented in this update

- Seven-page Invariant Center with separate local dark and light themes.
- Curated, searchable app/settings shortcuts. Ctrl+K focuses search while Center
  is active. Search does not index personal files or all installed applications.
- KDE settings links for startup apps, notifications, displays, sound, network,
  global appearance, colors, wallpaper and Plasma's feedback preference. They
  open KDE's existing modules rather than implementing those settings again.
- Saved app workspaces, including Develop and Everyday defaults, editing and
  removal. App groups contain catalog keys, never arbitrary shell commands.
  Opening a workspace submits launch requests; window layout, tabs, documents,
  projects, virtual desktop assignments and complete session restoration are
  NOT implemented. Reopening can create duplicate app windows.
- Read-only storage inspection with a folder breakdown and 25 largest files.
  The default excludes hidden entries. Scans run in a worker thread, with a
  100,000-entry cap, a 20-second traversal budget, a depth limit and cancellation.
  Symlinks, repeated inodes, other-device entries and inaccessible entries are
  skipped; errors and partial scans are reported. Same-device bind mounts are
  not universally recognized as mount boundaries. Blocked filesystem calls can
  delay cancellation and the time limit: choose a local data directory.
- Storage sizes are APPARENT file sizes, not exact allocated blocks. Totals do
  not include filesystem metadata, skipped entries or compressed/deduplicated
  storage adjustments. It is not a forensic inventory or a cleanup engine.
- Local diagnostics, a displayed-report refresh button, dependency availability
  and a copy button. Reports intentionally exclude user names, host names,
  network addresses, serial numbers and storage scan paths. CPU model, software
  versions and runtime statistics remain; review before sharing.
- `invariant storage [folder] [--include-hidden] [--json]` uses the same scanner.
- A regression test requires the previously fixed `user-setup` package.

## Preview before rebuilding

Use the update ZIP's `PREVIEW-IN-VM.sh` from the running Linux VM. It runs the
updated app from the extracted directory as your ordinary user, without sudo,
installation or a new ISO. Preferences are isolated under the CenterPreview02
application name. The app can launch other apps/settings pages at your request.
Changes you explicitly make inside KDE Settings still affect the current session.
Preview mode does not update the installed `invariant` command or desktop entry.
The preview and all live-session data can disappear at shutdown.

## Windows update process

The update bundle contains `APPLY-UPDATE.cmd`, `invariant-0.2.patch`, preview
sources, a README and this validation record. The CMD helper defaults to the
existing `%USERPROFILE%\Projects\invariant-os-source` clone. It can also accept
an explicit project directory as its first argument. It checks for Git, the
project layout, a clean working tree, the user-setup fix and patch applicability.
It creates `feature/desktop-0.2`, applies the patch and stops. It does not commit,
push, run a workflow, delete files or alter Windows boot/partition settings.

Read the diff and commit/push that feature branch. Build it explicitly using:

```bat
gh workflow run build-live.yml --ref feature/desktop-0.2
```

The patch intentionally does not replace the user's package list, Dockerfile,
ISO recipe, login hook or GitHub workflow. The first-build login fix must already
be present. Keep the known-working ISO. Do not merge into main until the new ISO
passes the VM tests below. If the patch rejects modified source, stop and inspect
the exact error; do not force it over local work.

## Verification completed here

- 62 standard-library unit tests passed, including storage and workspace tests.
- Python source compiled and the shell scripts passed syntax checks.
- Workflow YAML was parsed and existing event/permission tests passed.
- The `.deb` built with dpkg-deb and was extracted into an isolated directory;
  new modules, version metadata, executable permissions and absence of an
  os-release replacement were checked. It was NOT installed onto the host.
- CLI `info --json` and `storage tests --json` executed successfully.

## Verification not completed here

- Qt GUI execution/rendering: PySide6 is absent; attempts to install dependencies
  were blocked by this environment's network/DNS access. The app contains a
  `--smoke-test`; the existing image hook runs it while constructing the ISO.
- ShellCheck and desktop-file-validate: absent in this environment. The existing
  strict CI/source checks still require these tools on the build runner.
- Windows CMD helper execution: no Windows CMD runtime available. Its Git patch
  operations are tested separately on an isolated repository copy.
- Complete live ISO build, fresh VM boot, display-manager login, audio, networking,
  KDE settings modules, real-driver behavior and physical-PC testing.

A successful package build or unit-test run is not proof of a bootable ISO.

## VM acceptance checklist

1. Keep the old ISO. Download the artifact for the new feature-branch run.
2. Power off, replace the VM's attached ISO, and boot a fresh session.
3. Confirm the desktop starts without the former live-user login failure.
4. Confirm `invariant info` shows 0.2.0-alpha1 and `invariant doctor` passes.
5. Open Center. Ctrl+K, search 'microphone', then clear the search.
6. Open the Displays and Startup apps settings links. They must reach the proper
   KDE modules, not an error or unrelated settings page.
7. Create a workspace, select two apps, save, close/reopen Center, and verify
   the saved group remains within the same session. Open it and verify requests.
8. Scan a small disposable local test folder; check its totals and largest files.
   Test a second scan and cancel a large scan. Switching pages must remain usable.
9. Change the Center theme to Light, then Dark. The desktop should not be reset.
10. Copy diagnostics and confirm no private file paths were added to the report.

If any test fails, retain the old ISO and report the exact error. Do not move on
to physical installation or disk partitioning.

## Product direction (future work, not delivered)

Prefer measurable user control over a claim of being 'better at everything':
find common settings quickly, understand disk use, open a useful workspace in
one action, understand updates before approving them, and recover from mistakes.
No mandatory cloud login, ad slots or telemetry are added to Invariant Center.
This does not audit or override every bundled application's privacy behavior.

0.3: coherent desktop identity — a packaged Plasma theme, launcher/panel defaults,
wallpaper, welcome/login/boot visuals and correctly packaged derivative metadata.
Do not overwrite a user's custom layout on every login. Retain compatibility
metadata, upstream credits, package copyright files and security repositories.
`ID_LIKE=debian` is intended for derivative compatibility, not a branding flaw.

Later: testable installation/persistence on a blank virtual disk; an update and
recovery design with explicit user control; signed update delivery; permission
visibility for applications; hardware-specific testing and performance baselines.
Do not disable security updates, sandboxing or signature verification for style
or benchmark claims. A new kernel, universal Windows-app compatibility and
fully original drivers are not promises made by this project.

## Technical references

- https://manpages.debian.org/trixie/systemd/os-release.5.en.html
- https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-contents.en.html
- https://packages.debian.org/trixie/amd64/plasma-workspace/filelist
- https://doc.qt.io/qtforpython-6/PySide6/QtCore/QThread.html
- https://git-scm.com/docs/git-apply
- https://cli.github.com/manual/gh_workflow_run
