# App launch boundary

The goal is useful fresh app instances with narrow, explicit access. Separate
namespaces share read-only runtime pages; they do not require a VM per app.
Actual launch, memory, CPU, I/O and responsiveness budgets still need measurement.

The current source has these components:

1. `launch_peer` validates the one-time channel, kernel credentials and pidfd.
2. `guard_identity` pins the fixed OS-owned static helper and its manifest,
   rejects copied/replaced/changed files and matches the peer's executing inode.
3. `instance_profile` pins the expected app/runtime directories and checks the
   first offline profile: deployment IDs/paths/commits, private namespaces,
   dropped privileges, OOM eligibility, read-only mounts, launch-only bindings,
   private writable directories and the checked host bus/device paths.
4. `flatpak_scope` applies and reads the actual kernel resource limits while the
   guard is blocked, then confirms the scope is empty during cleanup.

No individual check approves execution. The caller must close the acceptor,
recheck the pinned peer/profile/budgets, send one approval, close the connection
and own cleanup through app exit. Failure never retries as a host process.
The controlled Flatpak fixture exercises this sequence. Ordinary desktop
entry points have not yet been converted to this flow.

Expected deployment data must come from trusted preflight, not from the
instance's own metadata. Flatpak 1.16.6 can run a runtime helper before the app
entry guard in its [startup implementation](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run.c#L3066).
Runtime approval therefore has to happen before starting Flatpak. A matching
commit string alone is insufficient: custom runtime/app paths and extensions
can select other files. The first profile rejects these and verifies actual
mount identities. The local probe runtime remains a fixture.

The source now adds an experimental [managed Debian programming runtime](MANAGED-RUNTIME.md):
fresh signed-APT construction, root-owned generations, atomic registration,
stale-input invalidation, restricted runtime search and a guarded Wayland
Terminal launcher. Actual runtime construction and GUI execution have their own
VM acceptance gate; source fixtures do not substitute for it. Ordinary desktop
entries remain unchanged until useful project/persistence flows and their
permissions are verified. App code can be untrusted; preparatory runtime code
cannot be an arbitrary app-supplied runtime.

GUI profiles need native Wayland, useful per-launch project/file access and
accurate persistence choices. Existing per-app document grants cannot silently
be treated as per-launch grants. Network profiles need tested separation from
host/LAN services, explicit development-service access and the VPN/leak gates.
Every ordinary launch route must use its reviewed profile; privileged system
tools need an explicit role. These are still open in the
[full release ledger](RELEASE-READINESS.md).

Flatpak also adds integration mounts outside the explicit permission metadata.
Its reviewed 1.16.6 socket setup binds the host journal sockets when they exist,
including in sandbox mode. A read-only socket mount still permits socket
messages. Font/icon and limited system-configuration mounts also need review.
The current profile result therefore names its checked bus/device paths rather
than claiming that every host service is absent. Default confinement remains
blocked on restricting or explicitly approving these implicit paths, with
actual cross-instance/host-service attack tests. See the
[upstream socket setup](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run-sockets.c#L209).
