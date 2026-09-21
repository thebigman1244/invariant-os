# Validation record — initial starter

Date: 2026-09-21

## Completed in the authoring environment

- Python syntax compilation: 8 source files passed.
- Shell syntax validation: 5 shell scripts passed (`bash -n` / `sh -n`).
- Workflow YAML parsing, required sections, event and global permission checks: passed.
- Unit tests: 25 passed. These cover information parsing, error cases, action
  filtering/resolution, metadata and selected project constraints.
- `invariant info --json` backend: ran successfully and emitted JSON.
- Desktop package: built successfully using `dpkg-deb --root-owner-group`.
- Package payload inspection: 16 files; expected app/metadata paths present,
  root ownership and executable wrapper modes verified.
- Package does not replace Debian's os-release, bundle font files, or include
  maintainer scripts that execute on package installation.
- No package was installed into the authoring host, and no partitions were changed.

See `source-checks.txt` for the source-check output. Local host diagnostics were
not included in the source repository.

## Blocked or not run

- ShellCheck: unavailable in this environment. Shell syntax checks did run.
- desktop-file-validate: unavailable here. Desktop entry structure was checked
  using Python's INI parser, not the full Freedesktop validator.
- Native GUI smoke test: attempted, but exited before constructing the window
  because the PySide6/Qt dependency is not installed here. GUI behavior and
  appearance have not been runtime-validated.
- Docker image construction and Debian live-build: not executed here. Docker and
  live-build are not installed, and a package-server download attempt failed.
- No bootable ISO was produced in this environment.
- No BIOS, UEFI, Secure Boot, virtual-machine or physical-hardware boot was tested.
- No GitHub workflow was run and no repository was created or uploaded.

The supplied container installs the source validators, and the live-build hook
runs the GUI smoke test inside the target filesystem after dependencies are
installed. Those are checks the future build must pass, not results already
obtained. They still do not replace a real boot test.

## Interpretation

This is a source-validated starter and a successfully packaged custom app layer.
It is not a verified bootable operating-system release, a driver certification,
a daily-driver recommendation or a tested dual-boot installer.
