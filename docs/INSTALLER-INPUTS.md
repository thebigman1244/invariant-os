# Installer inputs in the ISO builder

The supplied Debian Docker builder verifies the installer downloads before
live-build uses them. This covers the text/graphical installer kernels and
initrds, plus the four archive components' `binary-amd64/Release` files.
APT's normal repository verification remains responsible for package downloads.

`scripts/verified-installer-build.py` downloads Debian's trixie `InRelease`
over HTTPS and verifies it with the installed, protected Debian archive keyring.
It requires both trixie primary signatures:

- Archive: `04B54C3CDCA79751B16BC6B5225629DF75B188BD`.
- Stable release: `41587F7DB8C774BCCF131416762F67A0B2C39DE4`.

The keyring comes from Debian's package in the builder. The
[Debian FTP team's key record](https://ftp-master.debian.org/keys.html)
documents the fingerprints and stable-release signing policy. The
[Debian installer manual](https://www.debian.org/releases/trixie/amd64/ch04s02.en.html)
documents the installer download directory.

The verified Release must identify Debian trixie stable with amd64 and the
configured components. Its date must be at least 2026-09-12, must not be in the
future, and must satisfy `Valid-Until` when present. Its SHA-256 and size bind the
installer `SHA256SUMS` manifest and component Release files. The manifest then
binds all four boot-file hashes. Downloads have size and socket-timeout bounds.
Unknown configuration, changed build-tool behavior or failed verification stops
the build; no unverified retry path is supplied.

The cache contract is pinned to the actual installer script from live-build
`1:20250505+deb13u1`, SHA-256
`20a23b6625e3cbd7f38f28fc36d78dd664ec3ca1d82041e221d2ce90c78afd0b`.
Updating this pin requires reviewing the vendor's download/copy behavior and
repeating the cache checks. A version number alone does not replace that review.
The current supported configuration is the repository's Debian trixie amd64
hybrid ISO with text and graphical live installers and the four archive areas.

After verification, a private 256 MiB tmpfs supplies the vendor cache and is
remounted read-only. An actual root write probe must fail with `EROFS`.
The separate filesystem makes the reviewed vendor copy inputs instead of
hardlinking them into mutable installer output. A missing cache file cannot
be downloaded into the read-only cache. The mount is removed after either
successful or failed execution, inside the existing private mount namespace.

`installer-inputs.json` retains the signed Release, public keyring, signature
status, checksum manifest, component metadata and download hashes. It reports
verification before use and cache cleanup. `build-info.json` records its hash
and refuses a missing/failed report. Candidate packaging includes the report.

The fixed date floor does not establish that a signed release is the newest
available one. In particular, a stable Release without `Valid-Until` still has
replay limits to address. The builder's own base image, keyring and source remain
trust inputs. This is not final ISO signing, a complete input/file inventory,
license acceptance, reproducibility, or an authenticated Invariant update and
rollback system. Complete image-build and boot acceptance remain separate gates.

Actual component evidence and retained negative probes are in
[the validation record](VALIDATION.md#installer-verification-before-use).
