# Debian/KDE migration

The independent UEFI bootstrap was recovered at commit
`a3cda49445a4297a2ae9e8c49fd558c1d8d32772` with the verified Git bundle.
The migration branch uses that commit as its parent. Its source and test
entry points remain under `independent/`.

The historical default tip is `77f0cdaa54b7be1f0eef8535c4ebbc6933db0dd0`.
The newer Debian 0.5.0-alpha8 development tree is recoverable from
`700aac2004419640a0feeaf0a843c5ae1529e128` on
`codex/developer-foundation`. The GitHub recovery branch
`archive/debian-kde-alpha8` also identifies that commit. GitHub reported
no published releases at migration inspection. The prototype's validation
history records checks with different coverage, including separately
tracked installed-image acceptance.

| Classification | Paths and treatment |
| --- | --- |
| Required | `independent/` remains the native build and guest source tree. |
| Reusable | `LICENSE` and `.gitattributes` stay in the active tree. |
| Obsolete | `app/`, `live/`, `packaging/`, `scripts/`, root `tests/` and `docs/`, `Dockerfile`, `.dockerignore`, `START-HERE.md`, and `release.json` belong to the prototype and were retired from this branch. |
| Replaced | The root README, root ignore rules, and Debian Actions jobs now describe and build the independent system. |

GitHub integrates the migration through a pull request. Local clean builds
and QEMU regression tests provide validation while hosted Actions is disabled.
Existing branches retain their history.
