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

Extend the read-only VFS from the one bootstrap object to multiple files
and directory iteration. Keep the validated user-copy and per-task handle
checks in the open path. Implement checked writes to user output buffers
for bulk reads. Verify cross-page buffers when the address layout grows,
alongside invalid mappings, revoked handles, and file length bounds.
Compile a native program into the root volume, then teach init to launch
it through a validated executable loader.

Then implement persistent changes to the volume. First specify a recoverable
metadata update and on-disk version transition. Use the verified Virtio
flush path and separate disposable backing files. Test lost or torn writes
between phases and verify the next boot recovers the previous or new committed
file. Directory nesting, permissions, and broader service startup follow
those guarantees.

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
