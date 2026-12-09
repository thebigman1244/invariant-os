# Resume Invariant OS development

Work on `independent/migration` in
[`thebigman1244/invariant-os`](https://github.com/thebigman1244/invariant-os).
Fetch before editing and compare the local branch with the remote. Preserve
uncommitted changes and the historical Debian/KDE branches.

Start from the checks recorded in [development-state.json](development-state.json).
From `independent/`:

```sh
python3 -m compileall -q tools tests language
python3 -m unittest discover -s tests
python3 tools/build.py
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

## Next dependency

The kernel can replace an existing file on a writable two-generation
volume and recover the previous snapshot if the latest commit is incomplete.
The normal launcher attaches volumes read-only. The next dependency is to
grant an explicit write capability and define how open handles behave when
the active generation changes. Test revoked or pinned handles, failed
commits, protected write sources, and repeated updates. Then add persistent
file creation, directory changes, and a general permission policy.

The current read-only VFS opens multiple files by name, enumerates the
root, checks whole user buffers for bulk output, and runs a validated
`service.ivx` through native init. Keep the normal, malformed-image and
fault-containment VM cases when advancing the format.

The scheduler is single-CPU, runs integer state, and serves a static table
of test services. Production service management needs restart policies,
non-fixed identities, permission grants, and general executable discovery.
Additional architectural faults need a consistent containment policy before
accepting external user executables.

After the file and service lifecycle is stable, implement input and display
drivers, an original framebuffer compositor, networking in an isolated VM,
native applications, package updates, installation and recovery. Move the
language toolchain onto Invariant after native files and executable launching
can support it. The existing status-only compiler remains a host tool.

Only commit and push changes after their relevant checks have run. Record
the code commit verified by the tests in the tracker. The following
documentation-only commit can reference that exact SHA.
