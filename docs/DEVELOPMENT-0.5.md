# Development alpha 0.5

Built on `feature/system-0.4` (dc36aa8), retaining its Center, workspaces,
launcher, session kits, software inventory, activity and startup controls.
The source branch `main` was still at the original 0.1 prototype.

## Original Invariant components

- Invariant and Invariant Low languages, native `ivc` compiler, ELF writer and
  small syscall-based runtime. See [LANGUAGES.md](LANGUAGES.md).
- Invariant Terminal's Qt UI, tabs, cell rendering, keyboard, selection,
  scrollback controls, clipboard handling and Linux PTY/process lifecycle.
- Invariant Editor's original Qt source window, language highlighting, find,
  UTF-8 file handling and atomic saves with external-change detection.
- The existing Center, launcher, desktop preset and system control modules.
- Diskless BIOS/UEFI ISO boot harness and guest readiness reporting.

## Upstream components

Debian 13 supplies Linux, firmware, package management, GNU userspace and the
interactive Debian Installer. KDE supplies Plasma, KWin, SDDM, Kate and Konsole.
Qt/PySide6 supplies GUI widgets. pyte supplies VT escape-sequence parsing and the
terminal screen model. Bash provides shell syntax, pipelines, job control and
completion. The compiler implementation runs in Python, but its output does not.
Upstream packages retain their own licenses, including pyte's LGPL license.

ivc 0.4 adds functions in both languages with arguments, returned i64 values,
recursion and per-call local storage. The checked internal calling convention is
documented in [function ABI 1](LANGUAGE-ABI.md). Both recursive examples run with
`ivc run /usr/share/invariant/examples/functions.iv` (or `.ivl`). This is current
source work; a rebuilt ISO and installed private-runtime acceptance are required.

## Terminal alpha

Current source opens the private project picker from the Terminal launcher,
Center, panel or invariant terminal command. Choose a folder and editing or
read-only access. The --directory option selects a project folder; --edit grants
approved saves. Invariant Editor is available directly from the launcher.
System Terminal is the separate, labelled host maintenance tool. The image
construction check uses it before the managed runtime is built. See
[project access](PROJECT-ACCESS.md) for save/review/recovery behavior and limits.

Launch `invariant-terminal` or `invariant terminal`, or choose it in Center.
`--directory PATH` sets the initial working directory. Keyboard shortcuts:

- Ctrl+Shift+T/W: new/close tab; Ctrl+Shift+C/V: copy/paste.
- Drag to select terminal text; Shift+PageUp/PageDown pages through scrollback.
- Ctrl+C is delivered to the terminal foreground process as an interrupt.
- Multiline/control-character paste asks before sending executable input.

The **Project** menu opens an `invariant.toml` folder, edits its entry in
Invariant Editor, and checks, builds or runs it. Each command gets its own PTY tab and retains its
output after exit; it does not type commands into an existing shell. Build and
run shortcuts are Ctrl+Shift+B and Ctrl+Shift+R. Projects are declarative,
single-entry programs in either language; see [the workflow](LANGUAGES.md#projects-ivc-02--os-source-alpha2).

Ctrl+Shift+E opens the project's source in Invariant Editor. Ctrl+S saves;
Ctrl+Shift+S saves another version; Ctrl+F and F3/Shift+F3 search the file.
The editor highlights both original languages and preserves UTF-8 and CRLF
line endings. Files are limited to 2 MiB; binary files, FIFOs and document
symlinks are refused. Saves use a same-directory temporary file and an atomic
replacement; detected outside edits/replacements/deletion are refused so a
second version can be saved. A new name is published without replacing a
concurrent creator. Existing-file conflict checks are optimistic, not a
filesystem transaction against arbitrary concurrent writers.

Closing Terminal or its last tab respects unsaved editor cancellation. Editor
windows opened from Terminal share that programming session's access. The
experimental managed route's **Open Project** entry selects a host folder
before launching its fresh offline session. Choose editing or read-only access.
The app receives a private working copy; Editor Save keeps its modified marker
until the host confirms a durable save, and preserves newer edits and conflicts.
Shell-created changes remain temporary. The complete installed project-flow
gate passed high/low and C/Git fresh-session reopening; see
[project access](PROJECT-ACCESS.md) for scope and evidence.
The image-build smoke check runs Terminal as an ordinary account with a
temporary private home.
Ordinary desktop launches retain ordinary user access. Kate remains packaged
as an additional editor; its isolated workflow is a separate open gate.

The terminal requests the system fixed-pitch font with a monospace fallback.
Cell metrics use its widget's paint device and update with font changes,
including the screen dimensions sent to the PTY. DejaVu core fonts are an
explicit package dependency so a minimal installation has a monospace option.

The terminal uses real Linux PTYs. It supports color, cursor movement, UTF-8,
resizing and up to 2000 lines of scrollback. It is an early terminal, with
incomplete advanced xterm behavior: no terminal mouse protocol, complete IME,
alternate-screen fidelity, hyperlinks, graphics protocol, or exhaustive Unicode
shaping. Konsole remains available. Closing a tab closes its PTY and hangs up
its shell; the direct shell child is reaped, including a stuck child.

## Development packages

The image includes GCC/G++, Clang, GDB, Make, CMake, Ninja, pkg-config, Python
venv/pip, Rust/Cargo, Node/npm, Git, ripgrep, ShellCheck and strace. Versions
come from Debian trixie. There are no project-specific dependency caches or
downloaded npm/PyPI/Cargo dependencies bundled in the image.

## ISO checks

The image workflow first runs source checks and all unit/integration tests,
builds the Debian package and constructs the native GUIs inside Debian 13.
The image hooks execute sample programs in both languages and the terminal
Qt/PTY smoke test before image creation.

`scripts/test-boot.py image.iso --output out/boot-tests` boots the actual CD
image through SeaBIOS and OVMF, using QEMU with no hard disks and no network.
The guest readiness service runs only in virtualized live boots. It requires
both packaged native language examples to produce exact expected output as
the temporary live user, and a running `plasmashell` owned by that user.
The host first checks painting after 45 seconds, retries for up to three minutes
within the boot timeout, and rejects black/cursor-only
framebuffers. A nonblank frame still needs visual review: process startup
alone does not prove a usable desktop. After measuring the screen, the harness
can log into the disposable live account over its local serial socket to save
session and display-manager logs. This does not expose a network login service.
It also runs both language examples inside the actual GUI terminal on the live
display and records terminal and later session captures for visual review.
Results, serial output, emulator logs and desktop PPM screenshots are saved
as evidence in a private draft release alongside the split ISO assets. The
reassembly helper verifies part and image hashes. Actions artifact uploads are
optional, so account storage quota cannot prevent boot checks or delivery.
SquashFS uses zstd to reduce iteration and live decompression overhead.
This does not test Secure Boot, installation, hardware drivers,
or interactive application use. Build success and boot success are separate.

Live auto-login is generated only under `/run` by a service conditional on
`boot=live`. Installed boots never generate that file. Debian's installer has
its own user and bootloader configuration stages; installation still needs
the separate acceptance matrix in [INSTALLATION.md](INSTALLATION.md).
The boot command disables only live-config's `sddm` and alternate `xinit`
components, leaving account setup and other live configuration enabled.
live-config writes the higher-priority `/etc/sddm.conf`. Invariant instead
selects native Wayland (`plasma.desktop`) in its runtime file by default.
Both bootloaders have a separate X11 compatibility entry selecting
`invariant.session=x11` (`plasmax11.desktop`), plus an X11 fail-safe entry with
Debian's conservative hardware flags. Unsupported or duplicate session options
are refused. All entries keep the same temporary live identity. The verifier
requires the requested compositor, active logind session, display socket and
completed startup splash. Wayland is a prerequisite for desktop containment;
it does not itself restrict host file, network or session-bus access by apps.
