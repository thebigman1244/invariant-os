# Invariant OS

**0.5 development source — Debian 13 programming desktop and experimental installer**

Invariant OS builds on Debian 13 (trixie), Linux and KDE Plasma. Its custom
layer includes Invariant Center, a launcher, workspaces, system controls,
Invariant Terminal, two experimental programming languages and a native compiler.
The long-term goal is a useful programming OS that can be installed alongside
Windows, with an increasingly original toolchain and desktop.

Current release work includes a cleaner interface and fresh isolated program
instances using Linux namespaces and syscall restrictions. Try `ivc run --isolated`
or `invariant sandbox PROGRAM`. Whole-instance memory, task and CPU limits are
checked before execution. Desktop-wide isolation,
verified system policy and VPN leak tests remain open. See the
[security model](SECURITY.md) and full [release requirements](docs/RELEASE-READINESS.md).

Start with [START-HERE.md](START-HERE.md). See [validation](docs/VALIDATION.md)
for completed checks and [installation status](docs/INSTALLATION.md) before
considering an install. The installer and new developer features are alpha.
Development continues on E: with Windows/WSL and x86-64 CI.
Current source includes `ivc new`, manifest-based builds,
terminal project actions and isolated execution. The saved alpha5 ISO passed
BIOS/UEFI default Wayland and explicit X11 boots. Its fresh installed guest,
with newer source packages, passed 114 runtime cases without skips, 19 native
desktop checks, 16 disk checks and clean shutdown. Current source adds an
experimental [Open Project and persistent Editor route](docs/PROJECT-ACCESS.md)
using the [managed Debian runtime](docs/MANAGED-RUNTIME.md). Its installed
project-flow gate passed 155 runtime cases without skips, 21 native desktop
checks and clean shutdown, including fresh-session reopening for both original
languages and C/Git. The retained ISO predates
these source changes. See the validation record for exact provenance.

## Development features

- **Invariant** (`.iv`): i64 variables, expressions, loops, conditionals and printing.
- **Invariant Low** (`.ivl`): stack instructions, memory access and Linux syscalls.
- **ivc**: original frontends, checked IR, x86-64 machine-code generation and ELF
  writing. Generated executables need no C compiler, assembler, linker or runtime
  interpreter. The compiler itself uses Python. [Language guide](docs/LANGUAGES.md).
- **Invariant Terminal**: original Qt UI with tabs, Linux PTYs, keyboard handling,
  selection, color and scrollback. Bash and pyte provide the shell and VT parser.
- **Projects**: `ivc new hello`, then `ivc check`, `ivc build` and `ivc run`.
  Terminal's Project menu connects the built-in Invariant Editor with separate
  check/build/run tabs. The editor highlights both languages, searches files,
  guards saves against outside changes and respects unsaved work at exit.
- **Open Project**: the trusted picker opens a selected folder in a fresh offline
  programming session. Editor saves are kept through an authenticated file
  service; other shell changes remain temporary. Default desktop confinement
  and complete shell persistence remain open work.
- GCC/G++, Clang, GDB, CMake/Ninja, Python venv/pip, Rust/Cargo, Node/npm and Git.
- Existing Center, launcher, software/startup/activity controls, notes and session kits.

Debian supplies the kernel, drivers, package management and interactive installer;
KDE supplies the desktop shell and applications. These upstream components have
not been rewritten. See [component boundaries and terminal limits](docs/DEVELOPMENT-0.5.md).

## Source checks

Use Linux with Python 3.11+; native execution tests require Linux x86-64.

```bash
python3 scripts/check.py
python3 scripts/make-deb.py --output out/package-check
python3 app/ivcompiler.py run examples/fibonacci.iv
```

For strict validation install python3-yaml, shellcheck and desktop-file-utils.
The Qt smoke tests need python3-pyside6.qtwidgets, python3-apt and python3-pyte.
Use a Linux filesystem for temporary test/package files; NTFS-mounted folders
do not provide the POSIX FIFO/permission semantics used by several tests.

## Build the ISO

Run **Build Invariant OS ISO** manually in GitHub Actions on the desired branch.
The workflow builds the package and ISO, then boots the actual image through
BIOS and UEFI in diskless QEMU VMs. It saves ISO parts, checksums, provenance,
package versions, a compressed build log and boot evidence in a **private draft
release**. Download its assets into one folder and run `python assemble-iso.py`.
The helper verifies every part and the complete reconstructed image. Splitting
keeps each asset below [GitHub's 2 GiB release-asset limit](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas). Optional Actions
artifact uploads are off by default because this account reached its storage
quota; upload failures do not skip boot tests. Failed boot checks still retain
the candidate for diagnosis. A saved image alone is not a successful release.

To retest a saved draft ISO without rebuilding it, dispatch the same workflow
with its `candidate_tag` input. New boot evidence is attached to that draft and
records both the image's build commit and the boot harness's commit.
The firmware and timeout inputs support short BIOS-only or UEFI-only diagnostics.

Alternatively, use a disposable amd64 Linux Docker builder with at least 40 GB
free. The privileged container needs chroot/mount access. Start with empty `out`:

```bash
docker build --pull -t invariant-builder .
mkdir -p out
docker run --rm --privileged \
  --mount "type=bind,source=${PWD}/out,target=/out" invariant-builder
python3 scripts/test-boot.py out/*.iso --output out/boot-tests
```

QEMU boot checks require qemu-system-x86 and ovmf. Local Windows/WSL live-build
is not validated. The privileged build needs a disposable Linux machine; the
build script does not target host partitions, but container privileges are not
a disk-isolation guarantee. The diskless QEMU tests attach no hard disks.
The ISO includes an
interactive Debian live installer in a separate boot-menu entry, with no
unattended partition answers. [Installation acceptance matrix](docs/INSTALLATION.md).

## Release model

The Debian suite is fixed to trixie; package versions, Docker image digests and
GitHub action major tags are not snapshot-pinned. This is a scripted build,
not a bit-for-bit reproducible or supported production release. Provenance and
full package versions accompany builds. Debian owns `/etc/os-release`;
Invariant metadata is in `/etc/invariant-release` and `release.json`.

There is no signed Invariant update repository, rollback system, hardware
certification or finished self-hosting language toolchain. Live-session changes
are temporary unless explicitly saved elsewhere. [Roadmap](docs/ROADMAP.md).

Original project code uses MIT; upstream packages retain their own licenses.
Firmware can include non-free components. Preserve upstream notices and source
distribution obligations for binary redistribution. This is an unofficial
Debian/KDE derivative; the working name has not received trademark clearance.
