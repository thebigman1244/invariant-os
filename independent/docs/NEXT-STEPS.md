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

The native console accepts PS/2 or UART input and displays output in the
QEMU window and on serial. Its `run` command starts a validated IVX1 child
from the selected root volume. The built-in line editor now runs as a
separate task with scoped terminal and file access.

The console can now create or replace designated state on an explicitly
writable volume copy and export it after a clean exit. It can also copy a
readable file into a new `state.txt`, rename between the two designated
state names, or remove either state file. Ordinary attachments are read-only.

Typed directory volumes support read-only nested lookup and enumeration
from the native console. Next, verify a typed commit path before enabling
guest writes. Define the permission policy for directory creation and typed
mutations, then verify authorization, bounds, rollback, and cold-reboot
persistence. The launcher already validates and exports byte-identical typed
images. Verify advancing typed generations through that workflow and preserve
flat-volume reads and writes.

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
