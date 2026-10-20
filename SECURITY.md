# Security model and reporting

Invariant is a private development build, not a supported secure release.
The full gates are in [RELEASE-READINESS.md](docs/RELEASE-READINESS.md).
No build is described as virus-proof. Opening another window is not isolation.

## Fresh offline execution

`invariant sandbox PROGRAM [ARGS...]` and `ivc run --isolated` create a new
console-program instance using Debian's Bubblewrap and libseccomp. Terminal's
Project menu exposes the same operation as **Run isolated**. Missing enforcement
stops execution; the command never retries on the host.

The instance receives a sealed, read-only snapshot of one executable, read-only
system files under `/usr` (excluding `/usr/local`), a private `/proc` and minimal
devices. Home, temporary storage and shared memory are fresh 32 MiB memory
filesystems. `/run` and device metadata are read-only. Host home, project
directories, credentials, environment variables, desktop/display/agent sockets
and network are not shared. Standard input/output/error remain connected to
the caller. Libraries and interpreters under `/usr` are visible and executable.

User, process, network, IPC, mount and hostname namespaces separate the instance.
Capabilities are dropped, privilege gain and nested user namespaces are disabled,
and a native-architecture syscall filter rejects tracing, cross-process memory,
BPF, perf, kernel keyrings, filesystem/namespace administration, io_uring,
kernel/module loading and selected other privileged interfaces. Alternate syscall
ABIs are rejected. A new session prevents controlling-terminal injection.

Each instance requires a transient systemd user scope on cgroup v2: all its
processes together receive at most 1 GiB of memory, no swap, 64 tasks and 200%
CPU (two CPU cores' worth of time). Memory exhaustion kills the entire instance.
A trusted bootstrap checks the actual kernel controls before starting the app;
missing controllers or a missing local user manager refuse execution. These
limits also cover private memory filesystems and child processes. Additional
hard per-process address-space, CPU, file-size, descriptor and
core-dump limits apply. A wall-clock deadline kills the whole scope and verifies
that its cgroup has no live processes before returning.

Programmatic output capture has a combined 4 MiB stdout/stderr limit in the
trusted launcher. Exceeding it terminates the whole instance, confirms cleanup
and returns status 125 with a bounded diagnostic. This also bounds output from
concurrent writers; a child memory limit alone would not bound the launcher's
buffers. Terminal streaming uses a separate bounded parser: incomplete controls
are limited to 4,096 characters and oversized controls are discarded through
their terminator. Display cells retain at most 32 code points, cursor saves at
most 64 entries, and pending input at most 1 MiB (device replies stop at 64 KiB).
Malformed complete controls reset the parser without clearing the display.
Each GUI read is at most 4 KiB with a bounded batch and elapsed-time budget;
this is cooperative scheduling, not a hard CPU deadline. Broader terminal
compatibility and fuzzing remain in the release ledger. These streaming changes
are newer than the retained alpha4 image.

Task counts are limited per instance, not with a small per-user `RLIMIT_NPROC`:
that older limit could prevent an instance from starting when unrelated host
apps already had many threads. A real 300-thread host-load regression checks
that launching and forking still work while the instance cgroup cap remains.

The expanded Debian guest gate caught an asynchronous descendant cleanup bug
in the previous process-group implementation. The new scope implementation
passed all 24 console cases in a fresh installed Debian 13 guest at `f9b31bc`, including
combined memory/task exhaustion, synchronous cleanup, refusal of an unbudgeted
scope, bounded concurrent output and preserved application exit codes. This
evidence uses hash-verified source mounted read-only into the saved alpha4 image;
the retained image predates the later output/controller changes.

The post-Flatpak scope controller also passed six real kernel tests and a
guarded Flatpak execution in that guest. It verifies creation-time whole-group
OOM policy, applies memory/swap/task/CPU limits to the exact peer's scope and
reads the kernel controls before approval. The fixture closes its broker
listener before executing the probe and verifies scope cleanup afterward.
This is source/fixture evidence: the guard is still supplied by the test app,
and the temporary per-test-app OOM policy is not evidence of a shipped global
policy. Independently trusted guard packaging, full launch authorization and
default desktop integration remain required.

New package builds include the independent static guard at
`/opt/invariant/libexec/launch-guard`, its root-owned integrity/layout manifest,
and the peer/scope modules. The desktop package is now correctly marked
`amd64`, because it contains native x86-64 code. The guard has ordinary 0755
permissions and no setuid bit or file capabilities. Archive inspection checks
root ownership, modes, integrity and ELF protections; a separate disposable
Debian install check verifies the actual installed paths. This is a trust
foundation, not app authorization: the parent must pin and attest that exact
helper, verify the whole sandbox profile and refuse unsafe launch paths. The
retained alpha4 ISO predates this package change.

Alpha5 adds the parent-side `guard_identity` verifier. It walks fixed OS paths
using directory descriptors without following symlinks, requires root ownership
and non-writable ancestors, pins both ordinary files, bounds reads and checks
the manifest, content hash and native ELF protections. Final checks re-open the
fixed paths, compare the pinned inodes/metadata and re-hash both files; timestamp
equality alone does not establish unchanged content. The authenticated kernel
peer must execute that exact OS-owned inode, so an app-supplied copy with the
same hash is refused. Descriptors are not inherited and close on failure.

This identity check never sends approval. Whole-instance permission/namespace
attestation, trusted runtime preflight and the default app-launch flow remain
required. The real Flatpak fixture now binds the OS guard directory read-only
and verifies that exact guard before and after resource setup. It requires the
installed OS-wide Flatpak OOM policy, with no temporary per-test-app override.
It still uses a test runtime; alpha5 image validation is
required before claiming this combination works in an installed system.

The newer offline instance verifier checks approved app/runtime identities,
actual read-only mount inodes, private user/PID/mount/network/IPC namespaces,
NoNewPrivs, seccomp, zero capability sets, OOM eligibility, private writable
directories and narrow launch-only bindings. It refuses extra home, raw bus or
host-network permissions. A real OS guard outside a sandbox is refused too.
This newer source still needs the actual Flatpak guest gate. Expected runtime
data must come from trusted preflight; the verifier is not a runtime trust store
or a default GUI launcher. See the [launch boundary](docs/APP-ISOLATION.md).

These mechanisms share the host kernel. They are not a virtual machine, do not
remove kernel vulnerabilities, and do not protect an already compromised
launcher/system. Terminal control-sequence handling and deliberately shared
input/output remain attack surfaces. `ivc run` without `--isolated` and ordinary
desktop shortcuts still have normal user access in this milestone. No host
directories can be added to this first profile; sharing/portals need a separate
reviewed implementation. GUI applications are not supported by this profile.

## Desktop and system work still required

The retained alpha4 image defaults to native Wayland and offers explicitly
chosen X11 compatibility and fail-safe entries. Default Wayland and explicit
X11 both passed BIOS/UEFI live tests; the installed native Wayland desktop also
passed its separate gate. Desktop-wide confinement requires
reviewed app permissions, portal access and tests of every launch entry point.
Installing Flatpak does not establish that an app's permissions are narrow or
that every app is confined. Installing AppArmor, firewall, update or VPN tools
likewise does not establish policy enforcement: active state and end-to-end tests
must agree. No VPN provider, account or keys are bundled. Connection support is
separate from verified full tunneling, DNS/IPv6 leak prevention and a kill switch.

## Evidence

`tests/test_sandbox.py` executes payloads and checks inaccessible host files,
fresh storage, separated namespaces, blocked access to a host TCP listener,
NoNewPrivs/capabilities, filtered syscalls and alternate ABI execution, sealed
program snapshots, resource limits, descriptor closure and descendant cleanup.
The maintainer-dispatched image workflow with `test_install=true` and
`test_security=true` requires these tests in an installed Debian 13 VM with
AppArmor present. An unavailable backend or kernel boundary fails that job.
Private draft image access stays in this manually dispatched write-token job;
automatic PR workflows have read-only tokens. Runtime cases may be skipped by
source-only tests on unsupported hosts; a skip is not security evidence.

`tests/test_flatpak_runtime.py` separately exercises a disposable local app
bundle with deliberately broad defaults. The first actual guest proved fresh
writable storage and blocked host file/socket/network access, but the overall
gate failed an incorrect empty-bus-variable assertion. Stronger checks exercise
the filtered bus's actual host-control permissions and the blocked guard's
kernel identity. These are prerequisites, not a claim that ordinary desktop
apps use this profile. No test runtime is shipped as a supported app runtime.

Implementation references: [Bubblewrap security](https://github.com/containers/bubblewrap#sandbox-security),
[Debian bwrap manual](https://manpages.debian.org/trixie/bubblewrap/bwrap.1.en.html),
[libseccomp policy export](https://manpages.debian.org/trixie/libseccomp-dev/seccomp_export_bpf.3.en.html),
[systemd resource controls](https://www.freedesktop.org/software/systemd/man/257/systemd.resource-control.html),
[kernel cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html),
[Flatpak permissions and portals](https://docs.flatpak.org/en/latest/sandbox-permissions.html).

## Maintenance before publication

Keep vulnerability reports and exploit details private while the repository is
private. A verified reporting channel, supported-version policy, patch/response
process, signing-key ownership and incident recovery procedure must exist before
publication. No public contact address or support promise has been established.
