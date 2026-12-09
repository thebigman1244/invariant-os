# Invariant OS

The original x86-64 UEFI bootstrap on this branch has its own
[build and boot guide](independent/README.md). The rest of this README
describes the Debian/KDE prototype.

**0.1.0-alpha1 — live-only prototype**

A Debian 13 / KDE Plasma desktop project with a custom native control center.
The source archive is a starter project with a build recipe, **not a bootable ISO**.
A successful ISO build and a real VM boot test are required before claiming
that this release boots. See `docs/VALIDATION.md` for the checks actually run.

Start with **[START-HERE.md](START-HERE.md)**.

## Implemented in this source

- Debian live-build recipe targeting amd64 and including BIOS/UEFI boot components.
- Invariant Center: Overview, curated searchable shortcuts, Hardware and About.
- `invariant info`, `invariant doctor`, and `invariant center` commands.
- KDE Breeze Dark defaults and a configurable welcome screen at sign-in.
- A separate `invariant-desktop` Debian package, built without installing anything
  into the developer's host OS.
- Source checks, unit tests, GUI-construction smoke-test hook, package manifest,
  image checksums and build logging.
- A manually triggered GitHub Actions image build.

The first desktop uses KDE's existing panel, launcher, wallpaper and settings.
Invariant Center is custom; the entire desktop shell has **not** been rewritten.
The Launch page searches its eight curated shortcuts, not every installed app.
Existing KDE applications still provide the terminal, file manager and settings.

## Deliberately not implemented

No disk installer, unattended partitioning, NVIDIA-specific driver integration,
gaming tuning, bespoke compositor, rollback system or Invariant update server.
No bundled accounts, passwords, cloud tokens, AI service or remote shell server.
The live user is a temporary convenience account, not a hardened login system.

## Layout

```text
.github/workflows/  Source checks and the manual ISO workflow
app/               Native Qt Center, read-only backend, CLI and style sheet
live/              Debian live-build configuration and image hooks
packaging/root/    Invariant desktop integration and KDE defaults
scripts/           Validation, .deb packaging and container build scripts
tests/             Unit tests for parsing, launch catalog and project constraints
docs/              Architecture, testing, validation and next milestones
release.json       Project release metadata
Dockerfile         Debian 13 build environment
```

## Local source and package checks

Inside a Debian/Linux development environment:

```bash
python3 scripts/check.py
python3 scripts/make-deb.py --output /tmp/invariant-package-test
```

The second command creates a `.deb`; it does not install it. Use a new or empty
output path when re-running it because it refuses to replace an existing package.
For all optional source validators, install `python3-yaml`, `shellcheck` and
`desktop-file-utils`, then run `python3 scripts/check.py --strict-tools`.

To develop only the Center in an existing Debian 13 desktop, install Debian's
`python3-pyside6.qtwidgets`, then run `/usr/bin/python3 app/center.py`. Programs
missing from the host will report an error when their shortcuts are clicked.

## Local image build (optional, advanced)

Use a **disposable amd64 Linux VM with Docker** and at least 40 GB free as a
planning allowance. Do not run a privileged build container on a machine hosting
sensitive workloads. These commands assume an empty project `out` directory:

```bash
docker build --pull -t invariant-builder .
mkdir -p out
docker run --rm --privileged \
  --mount "type=bind,source=${PWD}/out,target=/out" \
  invariant-builder
```

`live-build` needs privileges for chroot/mount operations; the container is a
build tool, not a security boundary. Only `out` is explicitly bind-mounted.
The recipe contains no host-disk installer or partitioning commands. Windows
Docker/WSL building is not tested by this project; use GitHub or a disposable
Linux builder instead of assuming it works identically.

## Build and update model

The Debian codename is fixed to `trixie`, but package versions and the Docker
image digest are not snapshot-pinned. This is an automated, repeatable recipe,
not a claim of bit-for-bit reproducible builds. Each completed build records its
source commit and full package versions. GitHub action major-version tags are
also mutable; pin reviewed commit hashes before treating the pipeline as a
production release system.

Debian owns `/etc/os-release`; this prototype deliberately leaves it intact.
Invariant metadata lives in `/etc/invariant-release` and the application's own
`release.json`. Some system tools will therefore correctly identify Debian.

Debian's normal repositories remain the source for base packages. The included
`.deb` makes our custom layer replaceable, but there is no signed Invariant APT
repository yet. Changes made inside a non-persistent live session are temporary.

## License and distribution

Original files use the MIT license in `LICENSE`; upstream packages keep their
own licenses. Firmware may include non-free components. Retain upstream notices
and review source-distribution obligations before a public binary release. Do
not label this an official Debian, KDE or NVIDIA product. The working name has
not received trademark clearance.

## Primary references

- Debian Live Manual: https://live-team.pages.debian.net/live-manual/
- live-build configuration: https://manpages.debian.org/trixie/live-build/lb_config.1.en.html
- KDE package: https://packages.debian.org/trixie/kde-plasma-desktop
- Qt for Python: https://doc.qt.io/qtforpython-6/
- Manual workflows: https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow
- GitHub Actions billing: https://docs.github.com/en/actions/concepts/billing-and-usage
