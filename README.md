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
Development continues on E: with Windows/WSL and free local x86-64 tests.
GitHub Actions is disabled at the repository level, and the three existing
workflows are also manually disabled, at the owner's request to avoid charges.
Do not enable or dispatch paid runners, purchase services or
make the repository public to obtain free minutes.
Current source includes `ivc new`, manifest-based builds,
terminal project actions and isolated execution. The saved Alpha8 ISO passed
Wayland, X11 and failsafe boots on BIOS and UEFI. Its full installed gate,
with later 0602e62 source packages, passed 242 runtime cases without skips,
38 native desktop checks, 16 disk checks and clean shutdown. All six native
programming/recovery frames were reviewed. Current source extends the
[managed programming sessions](docs/PROJECT-ACCESS.md) with a
[shared resource budget](docs/AGGREGATE-RESOURCES.md), including launch preparation
and recovery/export workers. This later source passes 678 local cases with 37
expected environment skips. Product source `6cdd401` also passes a free local
VirtualBox regression: 265 runtime cases without skips, 41 native desktop
checks, 16 basic system checks and clean shutdown. All six programming/recovery
frames were reviewed, and 20 paired workflows were independently checked.
This uses a recovered test-disk copy; the retained ISO predates the changes
and still needs a replacement image. See the validation record for exact
provenance. Dedicated QEMU and VirtualBox fixtures require actual account,
hypervisor and virtual-disk identities.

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
  service. Review changes keeps selected shell files, folders, renames and
  removals; Review and close stops detached commands before its final snapshot.
  Recovery previews retained versions and unsaved drafts, then exports a copy
  without replacing an existing destination. Private Terminal/Editor launchers
  are the default; desktop-wide confinement remains open work.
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

Use a disposable local amd64 Linux Docker builder with at least 40 GB free.
The privileged container needs chroot/mount access. Start with empty `out`:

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
For free local installation and desktop checks of a retained image, see
[local VM validation](docs/LOCAL-VALIDATION.md). Previous private draft releases
retain historical hosted-run evidence; hosted workflows remain disabled.
The ISO includes an
interactive Debian live installer in a separate boot-menu entry, with no
unattended partition answers. [Installation acceptance matrix](docs/INSTALLATION.md).

The supplied builder now authenticates the installer boot downloads before
live-build uses them and supplies a private read-only cache. Its
`installer-inputs.json` report retains the verification evidence. Changed vendor
download behavior requires review before rebuilding; see
[installer input verification](docs/INSTALLER-INPUTS.md). Full image acceptance
of this integration is still pending.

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
