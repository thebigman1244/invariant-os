# Shared programming resources

Current source requires private Terminal sessions, their launch preparation and
all project/recovery/export file workers to share an OS-defined resource group
for the account. This supplements each instance's existing controls. The desktop
and trusted host UI/controllers stay outside the group.

The initial policy is:

| Resource | Shared limit |
| --- | --- |
| Memory | 60% of installed physical memory |
| Swap | 0 |
| Forked processes and threads | 256 across member scopes |
| CPU scheduling weight | 80, relative to sibling groups |
| Group OOM behavior | Each app scope retains whole-instance termination; the parent does not kill every session together |

Individual app limits remain 1 GiB memory, no swap, 64 tasks and a 200% CPU
quota. File workers retain their separate 256 MiB, 16-task and 100% CPU limits.
Launch preparation has a separate 512 MiB, no-swap, 32-task and 100% CPU scope.
The shared CPU weight allocates relative priority under contention; it is not
a fixed percentage cap and does not add a new CPU quota. These are initial
programming budgets, not accepted budgets for every application or project.

## Approval and ownership

The public factory reads only fixed root-owned unit/policy files, walking
directories without following symlinks. It checks exact content and ownership.
The local user manager must load the expected root fragment without overrides.
The controller then verifies the actual cgroup-v2 memory, swap, task, CPU weight
and OOM controls, the account hierarchy and the group's pinned identity.

The specific Terminal Flatpak scope gets its parent at creation through an
OS-owned scope drop-in. Flatpak 1.16.6 supplies only PIDs in its
[transient-unit request](https://github.com/flatpak/flatpak/blob/1.16.6/common/flatpak-run.c),
allowing that policy to apply before the entry guard runs. Every scope still
needs its own authenticated process/profile verification and kernel limits.
Before Flatpak runs, its filtered preparation view starts inside an owned scope
in the same shared group. A resource bootstrap clears inherited environment;
bubblewrap recreates only the approved whitelist. The blocked native guard's
actual membership and limits are checked before approval. Flatpak may then move
its process into the distinct app scope; app verification and limits still apply.
Cleanup confirms both the owned preparation scope and app scope are empty.
File workers join through their owned scope lease and verify their parent
before the file-operation gate. A worker without an explicitly supplied verified
group must prepare the fixed OS policy itself. Recovery and export therefore use
the same shared budget even when opened outside a managed programming session.
Actual process membership and individual/shared kernel controls are rechecked
before every file request. A failed check closes the owned worker without
performing that request or stopping sibling workers.

A missing, changed, shadowed or unenforced shared policy refuses the private
launch. There is no host-terminal fallback. Cleanup terminates only the owned
instance/worker scopes, preserving unrelated sessions and the shared group.

## Evidence and remaining work

Twelve actual local Linux cases exercise the production controller with disposable
root-owned test policy: pinned policy and native execution, user-owned/symlink
refusal, a matching user fragment refused by origin, changed kernel limits,
wrong membership, a misplaced blocked guard denied before its marker runs,
file-worker lease membership, combined memory exhaustion and a combined fork
limit, the actual manager/kernel result for the percentage-based policy, and
policy-change refusal without leaking descriptors or starting an IO process.
Two sibling scopes share a 160 MiB test parent; one whole scope dies
under combined memory pressure while the other survives. A separate 32-task
parent stops both fork loops before their individual 64-task limits.

The later worker change also passes actual local recovery preview/export and
Qt-window checks. Tests verify a default-policy refusal occurs before worker
code is opened or a scope starts, changed shared limits refuse a copy while a
sibling survives, and the recovery UI releases its controls after refusal.
The complete local suite passes 652 cases with 37 expected environment skips;
the project-worker class now uses the prepared root fixture instead of skipping.

The later preparation tests use actual Linux systemd, bubblewrap, the root-owned
native guard and the host Flatpak version command. They verify the separate
preparation budget/shared parent before execution, rejection of altered limits
before Flatpak runs, and complete cleanup through the production owner. The
benchmark and default-entry checks now require preparation-budget/cleanup proof.
This is not installed maintained-Flatpak application acceptance.

Installed maintained-Flatpak membership, full project/draft/recovery behavior
and paired programming performance remain required for this source change.
The previous accepted Alpha8 installation predates this shared-budget code.
The native gate checks real app membership; the programming benchmark retains
the shared-policy proof for every managed sample.

This policy covers the private programming entry, its preparation and
project/recovery/export workers. Other application/CLI/service routes,
aggregate admission for trusted launchers, other accounts, broader host policy,
I/O pressure, resource-error UI and representative compatibility/performance
budgets remain open. A parent task limit constrains forks and threads; privileged
organizational migration can temporarily attach additional existing processes.
This is not whole-desktop or whole-host resource-exhaustion acceptance.
