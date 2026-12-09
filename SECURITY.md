# Security policy

Invariant OS 0.2.0 is an experimental development build. Test with disposable virtual disk images in QEMU. The supported test target and known limits are documented in [Testing Invariant OS](independent/docs/TESTING.md) and [Invariant OS architecture](independent/docs/ARCHITECTURE.md#trust-boundaries-and-limits).

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/thebigman1244/invariant-os/security/advisories/new) if the repository offers it. If the form is unavailable, open an [issue](https://github.com/thebigman1244/invariant-os/issues/new) asking the maintainer for a private contact. Keep vulnerability details and sensitive logs out of the public issue.

In the private report, include the affected commit, host and QEMU versions, the subsystem involved, and enough context to reproduce the behavior safely. Remove secrets and personal information from any attached logs or disk images.
