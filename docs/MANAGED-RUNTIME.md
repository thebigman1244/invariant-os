# Managed programming session — experimental

Managed Open Project sessions use a fresh offline Terminal and Editor, a private
working copy and an authenticated durable-save service. Review changes keeps
selected terminal work; Review and close stops commands before the final scan.
Recover Files previews sealed retained copies and unsaved Editor drafts, then
exports under a new name. See [project access](PROJECT-ACCESS.md) for the complete
workflow and limits. Ordinary desktop launch routes still have normal user access;
default confinement, networking, update UI and wider compatibility remain open.

The current source routes Invariant Terminal, Invariant Editor and the fresh
profile's programming panel pins through the project picker and managed launch.
Choose an existing folder, then editing or read-only access. The Editor opens
the Invariant project's source automatically; other folders open an untitled
document. Editor Save and Review changes use the same project service.
Cancellation starts no private session. Missing or stale registration refuses
the launch without opening a host terminal.

System Terminal is a separate maintenance entry, visibly labelled in its window.
System Editor (Kate) remains a separate host tool in the launcher. The Debian
Konsole/Kate menu entries, terminal keyboard shortcut, MIME handlers, browsers,
and other applications still need route and policy work. This source change
does not establish whole-desktop confinement. Alpha8 at b291faf predates this
default-entry conversion; tests of a later package must be recorded separately.

Fresh-profile Ctrl+Alt+T is configured in the user skeleton to select Invariant
Terminal and disable Konsole's conflicting binding. It uses Plasma 6's nested
services groups with a single shortcut value. Existing user bindings are not
rewritten, and the application desktop entry does not declare a global shortcut.
Target KDE configuration parsing is checked in the packaged Debian test.
Actual key delivery and project selection still require new-image native
desktop acceptance. General default-terminal command execution, MIME handlers
and system/application services remain separate outstanding routes.

The [installed draft gate](https://github.com/thebigman1244/invariant-os/actions/runs/39056120084)
passed at `c23e7c7`, attempt 2: 234 runtime tests without skips, 35 native checks,
16 disk checks and clean shutdown. It covers real frontend SIGKILL and kernel
group-OOM, exact draft export, unchanged source and fresh-instance state in native
Wayland and offscreen modes. All six actual desktop frames were checksum-verified
and viewed. This tests a current package inside the older installed alpha5 image.

Alpha6 source builds the runtime into a new image, pins its exact generation in
`/usr/share/invariant/managed-image.json` and requires an ordinary-user
`invariant-runtime check --image` during live readiness. Installed acceptance
turns the virtual NIC off before checking the image's original environment,
without APT or replacement test packages. The alpha6 image is built and its live Wayland checks pass through BIOS/UEFI;
its original installed first use refused the installer package changes. Alpha7
source addresses that issue; see [validation](VALIDATION.md).

An administrator runs `sudo invariant-runtime refresh` **inside Invariant OS**.
The image builder uses the same fixed refresh operation before packaging. The
command creates a new Debian 13 root using mmdebstrap and APT, with main,
updates and security repositories and the Debian archive keyring. Signature and
release-expiry verification remain enabled. Package downloads have up to three
retries for transient transport failures. It imports neither the host's `/usr`
nor its administrator configuration. The runtime includes Python/Qt,
Kate, GCC/G++, Make, Git and ripgrep. Package versions, source entries and the
three signed release-record hashes accompany the runtime; Debian licenses and
copyright files remain included.

Only selected configuration from the clean root, such as fonts and Debian
alternatives, becomes runtime `/etc` data. Accounts, machine identity, home
directories and network credentials are not imported. Elevated executable bits
and file capabilities are removed. The application contains the installed
Invariant Terminal/compiler sources and shell entry points.

Each generation has its own root-owned Flatpak installation and an empty
user/configuration search location. This installation is not registered with
the desktop Flatpak system helper. The parent constructs the environment and
pins both deployment commits explicitly; inherited runtime paths, loader hooks,
Python paths, Qt plugins, startup scripts and unknown host secrets are excluded.
It also uses a fresh preparatory home so Flatpak's implicit user-font lookup
cannot expose the real home's `.fonts`. System font/icon mounts and the limited
system identity/network configuration that Flatpak normally exposes still need
the wider host-data/privacy audit; this is not a claim of zero host metadata.
Flatpak's documented system/user/configuration directory settings isolate its
search before runtime helpers can execute. Actual mounted deployment identities
must still match during the blocked-guard checks.

The current source additionally creates a filtered preparation namespace before
Flatpak executes: journal and host font/icon/cache directories become empty
read-only mounts, while preparatory home/config/data/cache use private tmpfs.
An independently authenticated OS guard checks this view before releasing the
trusted Flatpak client. The app guard then checks the final profile, absence
of those integrations and resource budget. The current installed acceptance exercises both preparation and final app views.
Limited system identity/network configuration remains a separate privacy review.

The root registration is published atomically after successful construction.
Preflight reads fixed OS paths, rejects writable/non-root paths and symlinks,
and checks installed Invariant source hashes. Format 2 also pins full canonical
records of all host packages present at refresh, except the four reviewed live-
session-only `all` packages. An unrelated added host package is not imported into
the isolated runtime. Changing/removing a registered package or changing the
programming tools blocks new launches until refresh. This preserves input checks
while allowing the installer's boot/console/VM-support additions and removal of
live-session packages. Privileged host package installation remains a separate
trusted operation. Old format 1 registrations keep their exact full-status rule.
An in-progress package change or failed build cannot register a partial result.
After successful deployment and input validation, the new generation's clean
chroot and app/runtime build copies are removed before registration. The
installed files and export repository remain. This reclaims temporary build
storage; it does not collect old runtimes or failed refreshes.
Old generations remain available to existing processes; pruning, update
notifications and the policy for already-running apps are still maintenance
work. The current refresh is a manual administrator operation.

`invariant-run terminal` requires an ordinary native Wayland session supporting
per-app compositor security contexts. Flatpak creates a private listener and
transfers it to the compositor. The parent requires its read-only mounted inode,
private host path and kernel creator credentials/pidfd to match the owned trusted
Flatpak child; the runtime-directory alias must point at that exact mount. It
does not fall back to the general desktop socket.
The listener may have Flatpak's normal mode 0755: on Linux a pathname stream
socket requires write permission to connect. The check requires owner write
permission and refuses group/other write permission; read/search socket bits
do not authorize a connection. The outer user runtime directory remains 0700.
The launch-only read-only
helper/channel bindings are the other explicit grants. It checks private
namespaces and writable storage, dropped privileges,
exact deployment/permission metadata, read-only mounts and actual kernel
resource limits before releasing the native guard. The acceptor closes first;
the guard closes its accepted channel before executing the app. The parent
rechecks registration immediately before approval and owns cleanup through exit.
Failures do not retry on the host.

A session without an explicitly selected project has no host project grant. The
managed profile has no network, X11, raw host bus or GPU-device access. Its private
files disappear at exit; editable project sessions keep only acknowledged saves
and retained recovery copies through their separate confined workers. The Terminal can create and
build temporary projects. Its built-in Invariant Editor shares the programming
session and needs no host session bus. The expanded programming gate opens,
edits, saves and runs a private project in each original language through the
actual editor/project actions and PTY. It also captures the native editor
window. Kate remains packaged, with its isolated workflow still unvalidated. Existing
"Run isolated" requests for a second nested boundary still fail if the inner
backend is unavailable; they do not silently become ordinary execution.

The VM gate builds the runtime from signed Debian repositories, installs the
current source package onto the disposable candidate installation and tests
both offscreen and native Wayland Terminal execution. Its programming check
creates/checks/builds/runs both original languages, compiles and runs C, and
initializes Git. The source package is a separately hashed update: the retained
ISO does not retroactively contain these changes. Root-owned fixture tests cover
stale inputs, replacement, unsafe permissions, traversal/duplicate records,
search injection and preservation of the previous registration after failure.
Fixture passes alone do not establish the actual APT/runtime/GUI gate.

## Earlier acceptance stages

The following records describe earlier source stages; their pending references
are superseded by the current installed acceptance above.

The first expanded VM run built the actual 1.3 GB runtime from signed APT inputs
and ran the managed offscreen programming check successfully. Its overall gate
failed a package-name assertion that omitted Debian's architecture suffix, and
refused the native display because the original check expected the general
desktop socket rather than the private context listener. Both are being tested
with the explicit context binding above. Actual PNG evidence now comes from
the app's private temporary directory via a bounded parent read, without a host
filesystem grant, and includes a checksum. Full runtime package/release
provenance is retained in the VM result.

The next completed run rebuilt the runtime and passed all three managed-runtime
cases, including the offscreen programming workflow, but the full gate still
failed: 58/59 runtime cases passed and native Wayland refused Flatpak's 0755
listener mode. The connection-permission check above addresses that mode.
The memory teardown assertion now retains the matching process's identity and
kernel state on failure; the failure has not yet been explained or dismissed.

The [installed gate at 8c2581f](https://github.com/thebigman1244/invariant-os/actions/runs/38986419492)
then passed all 59 runtime cases with no skips, all 16 native desktop checks,
all 16 installation checks and clean shutdown. The actual managed Wayland
Terminal's private-context identity and kernel budget were verified before
approval; both languages, C and Git ran successfully, and the scope was empty
after exit. Its PNG checksum was verified and the image reviewed. This pass
predates the built-in editor and build-scratch cleanup; those changes require
their expanded installed gate. The earlier memory assertion failure remains
retained with its original report; the assertion was not relaxed.

The [expanded gate at b09a1e0](https://github.com/thebigman1244/invariant-os/actions/runs/38987846598)
then passed all 59 runtime cases without skips, all 17 native desktop checks,
all 16 installation checks and clean shutdown. It built/registered the actual
runtime after scratch cleanup and completed real native Editor edit/save/PTY
run workflows for both languages. Both private Editor and Terminal PNGs were
checksum-verified and reviewed. The runtime scope was empty afterward. Earlier
failed reports, including the Qt6.8 menu lifetime failure, remain retained.

References: [Debian mmdebstrap](https://manpages.debian.org/trixie/mmdebstrap/mmdebstrap.1.en.html),
[Flatpak command reference](https://docs.flatpak.org/en/latest/flatpak-command-reference.html),
[reviewed runtime selection/startup source](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run.c).
The context listener implementation is in
[Flatpak's Wayland setup](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run-wayland.c);
[Linux Unix socket credentials](https://man7.org/linux/man-pages/man7/unix.7.html)
describe why its creator identity survives descriptor transfer.

## Python import caches

Immutable export resets source file mtimes. The runtime builder recompiles the
clean APT root's standard-library and distribution modules with the target
interpreter in checked-hash mode before export. Each generated normal cache
header is checked against its source; compiler version, magic, roots and counts
are recorded in runtime provenance. Python validates source contents when using
these [hash caches](https://peps.python.org/pep-0552/). The caches contain shared
root-owned library code; each app keeps fresh private user state.

The mandatory installed test checks source hashes and cache headers after actual
export at epoch mtimes. Source tests require read-only imports to work without
recompilation and require changed source to invalidate its old cache even when
size and mtime match. Cache construction errors prevent publication of the new
generation. Actual performance acceptance uses the installed paired workflow
collector; a fixture alone is not evidence of an application speedup.
