# Invariant OS

Invariant OS is an independent x86-64 operating system in development. Its
current guest contains an original UEFI loader and assembly kernel. The
boot image targets QEMU with x64 UEFI.

- [Build, boot, and test](independent/README.md)
- [Architecture and threat model](independent/docs/ARCHITECTURE.md)
- [Development changelog, validation, and known limits](independent/docs/DEVELOPMENT.md)
- [Migration and recovery](independent/docs/MIGRATION.md)

The active source, test commands, and toolchain live under `independent/`.
The Debian/KDE prototype remains recoverable from the earlier commits and
development branches.
