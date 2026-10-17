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
permissions are verified. The [project access design](PROJECT-ACCESS.md) records
the next flow and its required conflict, recovery and channel tests; it is not
an implemented permission service. App code can be untrusted; preparatory runtime code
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
than claiming that every host service is absent. The source now adds the
filtered preparation below; its installed acceptance passed at905bb01. Default confinement
still requires every launch route and useful file/persistence permissions,
plus actual cross-instance/host-service attack tests. See the
[upstream socket setup](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run-sockets.c#L209).

## Filtered preparation — installed acceptance passed at905bb01

Before Flatpak starts, a second OS-owned native guard blocks in a separate
user/mount view. The parent verifies its exact executable, owned wrapper/child
identity, arguments, environment, privilege state and actual kernel mounts.
The host PID namespace is retained for systemd scope creation; the application
gets its private PID namespace later. The preparation socket closes before
approval. The app's existing independent guard/profile/budget checks remain.

The input view hides journal, system/local font, icon and font-cache paths
behind empty read-only tmpfs mounts. Home/config/data/cache preparation state
uses a new private writable tmpfs. The app profile requires journal paths to
be absent, font/icon aliases to be empty/private/read-only, and app writable
state to be separate from both host and preparer state. Fonts already supplied
by the maintained runtime remain available. The owned Flatpak process from the
first handshake also identifies the compositor context listener.

Nine real local process cases cover verified real Flatpak startup, altered
arguments/environment, unrelated wrappers, missing private/filter mounts,
unfiltered guards, unusable plain-bind devices and cleanup despite an injected manager failure. These
primitive tests used the local Ubuntu Flatpak client; they do not establish
the maintained Debian application gate. The expanded VM gate requires these
cases and real app-side journal/font/channel refusal probes, with positive
host journal connection controls, both native editor workflows and no skips.

The first installed filtered-preparation gate ran all 67 cases without skips:
66 passed, but the programming workflow failed opening `/dev/null`. A plain
root bind in the new user namespace made inherited device mounts `nodev` even
though the character nodes retained their correct 0666 modes. The preparer
now supplies bubblewrap's private minimal `/dev`; both the parent and app
check real opens of null/zero/random/urandom. It does not bind the host's full
device directory. The [corrected installed run](https://github.com/thebigman1244/invariant-os/actions/runs/38992405566)
passed all68 runtime cases without skips,18 native desktop checks,16 disk checks
and clean shutdown. Both actual private Editor/Terminal PNGs were hash-verified
and visually reviewed. This pass predates the ivc0.3 position-independent emitter.

This route uses kernel mount isolation rather than assuming fine-grained Unix
socket policy support: [Debian's AppArmor reference](https://manpages.debian.org/trixie/apparmor/apparmor.d.5.en.html)
lists those rules as unsupported. AppArmor/host policy work remains open.
Limited system identity/network configuration exposed by Flatpak still needs
review. Arbitrary app-supplied runtimes/startup metadata remain unsupported;
preparation helpers are trusted code from the approved root-owned generation.
