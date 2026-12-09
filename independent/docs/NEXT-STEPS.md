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

Implement persistent file updates with a recoverable metadata commit.
Specify an on-disk version with independent current and previous metadata
records. Keep the existing read-only format mountable. Use the verified
Virtio flush path and separate disposable backing files. Test lost or torn
writes between each phase and verify the next boot recovers the previous
or new committed file. Add directory nesting, permissions, and broader
service startup after the update protocol has those guarantees.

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
