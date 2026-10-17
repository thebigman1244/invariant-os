# Project access and persistence — experimental programming sessions

In the current source, the ordinary Invariant Terminal and Invariant Editor
launchers use the private project route. Bare invariant-terminal opens the
folder/access picker; its --editor option opens the chosen project's source
in the Editor. Explicit command-line selection accepts --project or --directory,
with read-only access unless --edit is supplied. The separate
invariant-system-terminal is a host maintenance tool. Private launches require
native Wayland and refuse unavailable confinement. The panel preset changes
only fresh profiles; existing custom panels remain.

The managed Terminal can now take an explicitly selected project. The app gets
a private working copy; Editor Save requests a durable host save through its
authenticated service. Open Project provides a trusted folder picker with
editing/read-only choices. The command line also accepts
`invariant-run terminal --project /absolute/folder --edit`.
The editor, recovery, live review, final review/close and unsaved-draft routes
passed [installed native desktop acceptance](https://github.com/thebigman1244/invariant-os/actions/runs/39056120084)
at `c23e7c7`, attempt 2: 234 runtime cases without skips, 35 native desktop
checks, 16 disk checks and clean shutdown. The 18 fresh app sessions included
high/low and C/Git projects, real frontend SIGKILL and kernel group-OOM, four
durable unsaved-draft acknowledgments and independent fresh-instance recovery.
Normal workflows confirmed 42 durable saves, 24 tree operations and six final
checkpoints. All six actual desktop frames were checksum-verified and reviewed.
The 538.2-second whole harness duration is not a startup benchmark.
These current-package tests use an older installed image; the source still
needs a new ISO with its bundled programming runtime.
**Project > Review changes** keeps selected terminal-created work as described
below. Ordinary desktop
tools still have normal user access; default confinement remains open work.

## Implemented storage core

The source now has `project_store.py`, an ordinary-user storage core with pinned
directory descriptors, bounded regular-file reads, mount-identity checks,
private workspace copying and revision-based saves. Read-only access creates
no host state. New files use atomic no-replace publication; replacing a file
uses atomic exchange so the actual displaced inode remains in protected
recovery storage, including a writer racing the final check. Such a race is
reported as a conflict; this is not a transactional compare-and-swap.

Normal successful saves synchronize their data and directories before returning
a receipt. In-session retry identifiers cannot publish the same request twice
or be reused for different contents. Recovery files have a private parent and
a self-contained Git ignore rule. Project/recovery limits fail closed without
acknowledging a save or deleting an unreviewed version. The root grant follows
the selected directory inode if the host renames it, rather than a replacement
symlink at its former path.

Twenty-nine real local cases cover filesystem races, stale
revisions, same-filesystem bind mounts, special files, quotas, crash windows,
disk errors, hardlink preservation, Git behavior and an actual namespace-backed
workspace copy. Process-crash checks preserve both versions; they are not
power-loss certification. Prepared recovery records are candidates, not an
authenticated history or proof that an interrupted request completed.
The descriptor constructor keeps its own reference after the picker closes its
handle or the selected folder is renamed. Reserved recovery names, including
case variants, cannot be requested or exported into a working copy.
Save verification hashes old/displaced/current contents in bounded chunks
instead of retaining three full-file copies. A 4 MiB save check kept additional
traced Python allocations below 1 MiB; that is not a process-RAM or desktop
performance result. The installed VM gate now imports the actual OS-owned
storage module, checks its source hash, and requires these cases without skips.
The [installed storage gate](https://github.com/thebigman1244/invariant-os/actions/runs/39009229625)
passed all 114 runtime cases without skips, including all 27 storage cases,
alongside 19 native desktop checks and clean shutdown. It still does not prove
a persistent desktop workflow.

The core does not provide automatic retention/pruning, durable replay across broker restarts or automatic shell-file
sync. A trusted launcher must separately
attest the destination namespace/mount; a different filesystem alone is not
that proof. Storage-only tests do not establish default confinement; the
separate desktop acceptance above covers the managed programming route.

## Keeping terminal work

In an editable managed project, use **Project > Review changes** to select the
files and folders to keep. The original workspace baseline is captured before
untrusted terminal children start. The review runs off the UI thread and shows
additions, edits, file permission changes, unique matching rename pairs, removals
and empty-folder changes. Ambiguous moves remain separate additions/removals.
Links, special files and file/folder type replacements are displayed as unsupported.

File previews come from sealed snapshots. Keeping a preview sends those exact
bytes through the same authenticated service; later private edits remain unkept.
The service creates needed parent folders first, saves additions before removing
old names, then removes empty folders. Selecting a removed parent folder includes
its removed descendants. Every confirmed operation advances its own baseline;
the batch is not an all-or-nothing transaction. A failure stops the remaining
batch without retrying unknown completion. Existing host changes still conflict
against the retained revision.

Files and empty folders are moved to unique recovery names with no replacement,
then synchronized and checked before acknowledgment. Raced entries are retained,
including unexpected folders and their children. Retained verified empty folders
do not block later saves. The recovery browser currently labels folder versions
as unsupported; folder restore and pruning still need work. Readable regular files
up to 16 MiB can be kept, with ordinary permission bits and owner read access;
privilege bits are refused. Editor text retains its 2 MiB limit.

Closing an editable session offers **Review and close**, cancellation or an
explicit decision to close without keeping more. Review and close first asks
the host to stop commands, including detached children, then scans the stable
private workspace. The frontend and its pinned system supervisors remain alive.
The host captures those process references at the blocked startup boundary,
before any PTY command exists; requests cannot supply a PID, scope or command.
It confirms the kernel's frozen state, kills only other members of that owned
scope, attempts to resume the frontend in every cleanup path, and confirms the
command processes exited. A separate manager operation backs up direct resume;
neither a manager response nor a signal alone counts as completion.
A refused or unconfirmed checkpoint leaves the project open and disables the
final close action. Returning to the project does not restart stopped commands.
Closing with remaining changes needs a separate explicit discard choice.

The ordinary Project > Review changes action remains a live review while
commands run. A review must finish or cancel before the saving connection closes.
The unsaved-draft service described below passed installed crash/OOM and native
recovery acceptance. The earlier final-close
source has ten real Linux freezer/
pidfd cases and authenticated transport/UI refusal checks; the expanded installed
checkpoint gate above passed. Its cases include actual
PTY-created nested files/binaries/renames/deletions and authenticated Qt saves.
Installed acceptance includes 12 workspace-review cases, 10 tree-storage/worker
cases, 18 transport cases and 13 Editor/review cases. Each first managed instance
kept a nested binary, renamed a file with executable bits, removed a file and an
empty folder, then stopped and saved a detached writer; each second instance
reopened that actual kept tree and the exact stopped-writer bytes. Build outputs
were deliberately left unselected and stayed private. Outside files stayed
unchanged, and both worker and app scopes were confirmed empty.

## Unsaved Editor drafts — installed crash acceptance passed

In an editable managed project, typing starts a recovery copy after a short
pause. A matching durable draft receipt shows **Recovery copy saved**. The file
remains modified until normal **Save** succeeds; draft receipts never advance
the saved-project baseline or close an unsaved-change prompt. Typing during a
pending receipt keeps the newer text pending and coalesces it into the next copy.
Explicit project saves have their own bounded queue and priority over waiting
drafts. A refused or unconfirmed draft keeps the text modified and stops automatic
retry for that document. Read-only projects remain read-only.

The existing confined IO worker holds the selected grant. A host-generated launch
namespace determines opaque draft slots; the frontend supplies bounded relative
labels, sequences and exactly one fully sealed memory file. A draft cannot carry
project revisions, permissions, a chosen host slot or another launch namespace.
Text is limited to 2 MiB per document, with 64 documents and 32 MiB of current
drafts per session, plus the existing global recovery limits. Repeated updates
replace one slot rather than consuming a retained version on every keystroke.

Staged contents and prepared records are synchronized before publication. Updates
retain and inspect the actual displaced inode before retiring a previously
acknowledged copy. A raced version is retained, and an uncertain published update
blocks further automatic mutation of that slot. The most recent acknowledged
sequence can be replayed only with the same request and contents; older sequences
cannot replace it. This is not durable replay across worker restarts.

**Recover Files** distinguishes **Unsaved draft** candidates from earlier file
versions. It previews sealed bytes and saves a copy under a new name; an existing
destination is refused. Metadata is a display hint, never a path to resolve or
authenticated completed history. New app instances leave older draft slots alone
and do not import them into their fresh home or working copy. Draft pruning and
history controls remain open.

Local checks exercise repeated coalescing, restart visibility, replay/sequence/
quota limits, symlinks/FIFOs, write/sync failures and actual displaced-file races.
Real workers keep, preview and export a draft through separate narrow grants.
Real Qt tests cover typing/debounce, delayed receipts/newer edits, Save priority,
pending close, connection loss and recovery-window preview/export. The installed gate additionally proves recovery after actual managed frontend
SIGKILL and kernel group-OOM in native Wayland and offscreen sessions. Fresh
instances leave the older drafts retained and open the unchanged saved source.
The retained ISO is unchanged; image acceptance is separate.

## Recovering a retained copy

The **Recover Files** desktop entry opens a trusted project picker. The command
line also accepts `invariant-recover --project /absolute/folder`. Select a
retained copy to preview it, then use **Save a copy** to choose a new file name.
An existing destination is never replaced. The preview is an immutable snapshot;
the exported bytes match it even if an outside writer changes the retained file
after preview. Original project files and retained copies are kept.

The recovery reader has only a read-only project grant; a separate short-lived
export worker receives only the chosen destination folder and sealed preview.
Both use the same attested namespace, syscall and resource-scope controls as
project IO. Links, folders and special files are listed as unsupported rather
than followed. Recovery records provide plain-text labels only: their paths
are never resolved. Records can describe an interrupted save, so the list is
not authenticated history or proof that a save completed.

The current preview limit is 16 MiB per file, with the first 64 KiB displayed as
text. Catalog review is bounded to 512 entries and 256 MiB. New-copy publication
requires filesystem support for anonymous temporary files and hard links; an
unsupported destination fails without an overwrite fallback. No automatic
pruning, deletion or durable replay across worker restarts is provided. Unsaved
Editor recovery is supplied separately by the draft service described above.
If publication succeeds but its final directory synchronization fails, the UI
reports unconfirmed completion and keeps the retained copy; inspect the chosen
destination before trying a different name.

A normal editor connection loss now closes file authority while leaving the
editor and its unconfirmed draft open. An unknown-completion save is never
retried automatically. Malformed requests and failed identity/scope checks still
stop the affected managed session.

Installed acceptance includes all 12 recovery cases and five actual Qt/worker
Editor cases, including publication followed by a lost receipt. The native
recovery window saved the exact preview after an outside mutation, refused an
existing destination, retained both originals and confirmed worker cleanup.
An earlier attempt exposed a cleanup race: sending SIGKILL and reaping the
wrapper did not itself confirm a pinned guard's exit. Cleanup now waits on the
process references, and an actual delayed-signal regression verifies that it
cannot return early. Failed evidence is retained alongside the corrected run.

## Isolated worker and persistent editor route

`project_worker_host.py` now owns a separate project IO worker. Its code is
snapshotted from fixed, root-owned OS modules into read-only mounts; project
code is never imported. The worker has separate user, mount, PID, network, IPC
and hostname namespaces, no capabilities, no privilege changes, and a syscall
policy denying process creation, new sockets, execution, process injection and
namespace/mount changes. It uses only an inherited private message pair with
its trusted host controller. This pair is not the public frontend endpoint.

The worker remains blocked before scanning or changing the selected project.
The parent pins its kernel process reference and checks the actual command,
environment, namespace identities, mount permissions, directory identities,
inherited handles and resource scope before releasing it. The scope enforces
256 MiB memory, zero swap, 16 tasks and one CPU worth of time. These are worker
limits; aggregate app/worker budgets and real workload performance remain open.

The selected directory is bound only inside this trusted IO worker. Original
inherited directory handles are closed before approval; `/project` is reopened
through its new bind root, so `..` cannot walk into the host parent. The app
will receive only the copied workspace and authenticated broker service.
Sealed upload handles are forwarded without loading their contents into the
host controller. Requests have deadlines; a failed or unresponsive worker is
stopped with its whole scope, and kernel state must confirm the scope is empty.
An interrupted save has unknown completion until inspected and is never
reported as successfully saved without its durable receipt.

Twelve real local worker cases passed, including copy/save/close/fresh-worker
reopen, outside-change conflicts, read-only refusal, renamed selections,
special-file rejection, enforced syscall restrictions, wrong namespace and
writable-root refusal before project access, and deadline cleanup. This is
worker acceptance on the development Linux host, not installed Debian or
desktop editor acceptance. The installed payload now requires the actual
OS-owned worker modules to match source and runs these tests without skips.
The complete installed route passed its 155-case runtime and 21-check native
desktop gate. All six native project sessions preserved acknowledged source,
used fresh home state, kept builds private and emptied their owned scopes.

The preparation view now supports a separate empty, private 128 MiB workspace
filesystem. Its identity, access and capacity are checked while the guard is
blocked. The parent pins both its directory and preparation namespace context;
the worker can copy and save through that context without exposing the selected
host folder to the app. A local integration check actually copied selected
source into this attested workspace, saved a new host version, stopped the
worker and preparation process, and retained the acknowledged source. This
is followed by the new frontend service and persistent Editor route described below.

Namespace context is needed because bubblewrap canonicalizes bind-fd paths;
a private preparation mount is absent from the host view. In a fresh owned
child, the launcher enters the pinned mount's owning user namespace and mount
namespace, then builds and verifies the narrower worker sandbox. The owning
user namespace comes from nsfs, rather than assuming that the guard's final
user namespace owns its mount namespace. The worker retains none of these
namespace or original directory handles after its approval gate. See
[bubblewrap's source-path handling](https://github.com/containers/bubblewrap/blob/v0.9.0/bubblewrap.c#L1418)
and [nsfs namespace ownership](https://manpages.debian.org/trixie/manpages-dev/ioctl_nsfs.2.en.html).

The Terminal and standalone Editor now disable process dumpability before
creating application threads or shell children. Local tests first demonstrate
that a child explicitly allowed by the debugger policy can read/write its
parent's memory and attach as a debugger; all those operations, plus descriptor
theft, are refused after frontend protection. A trusted ancestor controller
can still inspect a protected frontend in its child user namespace. These
checks cover this process relationship, not arbitrary privileged attackers or
default desktop confinement. Exact frontend authentication and approved scope
ownership remain necessary before giving any editor save authority.

The managed launcher now verifies the exact workspace and read-only service
socket bindings alongside the app's ordinary profile. Its sole frontend
connection must authenticate the pinned process, fixed interpreter/arguments
and live resource scope before any shell children start. The listener then
closes. Every request still checks its actual kernel sender and scope; children
never receive the saving connection through execution.

The Editor writes its private draft and queues a bounded asynchronous save.
It clears the modified indicator only after a matching durable receipt. New
edits typed during a save stay modified; closing waits for completion. Outside
changes keep the host version and private draft, with instructions to save under a new name.
An invalid or missing receipt leaves the save unconfirmed. Four real Qt/worker
checks cover those states, including a published save with a mismatched
receipt. Installed acceptance also exercised high/low and C/Git projects
through two fresh app instances each, checking persistent sources, fresh caches,
private build outputs, denied child authority and owned cleanup.

## User workflow

The trusted launcher chooses an existing project before starting its instance.
The user sees the selected folder and a simple choice between reading it and
editing it. The instance receives a private working copy, with access only to
that launch's project service. Editor Save must receive a durable broker
acknowledgment before clearing the modified indicator. Conflicts keep both
versions and offer a clear way to review them. Closing an instance must not
silently discard acknowledged saves.

An app's own file dialog cannot select an arbitrary host path. Further files
require a new trusted selection. A project grant intentionally permits reading
its contents and, when selected, changing its code. Persisted project code can
be malicious; default isolation of later execution is still required.

## Private workspace

Do not bind the selected host directory into the app: a socket located inside
that directory would remain usable even through a read-only bind. Copy only
reviewed regular files into separate private storage. Walk through pinned
directory descriptors, reject path traversal, and never follow a symlink or
open a FIFO, device or socket. The first profile must explain unsupported
entries instead of silently producing an incomplete project. Useful symlink,
Git and larger-project behavior remain compatibility requirements.

Copies need explicit file/count/byte/depth limits, cancellation and resource
accounting. Limits must support representative programming projects and be
measured rather than quietly restricting the product to small examples.
Workspace storage must be separate from the launcher's preparation home and
the app's fresh caches. A writable workspace is an explicit new mount grant;
the guard must verify its exact identity and permissions before approval.

A real local feasibility probe verified that a parent-held workspace directory
descriptor retains private tmpfs files after the namespace and every child
process exit. The same host path did not expose those files, and the host
marker stayed unchanged. This supports draft recovery during owned teardown;
it does not survive the trusted parent's own crash and is not persistence.

## Narrow file service

Use a dedicated per-launch Unix message channel, separate from both closed
approval sockets. Authenticate kernel user, process reference and membership
of the approved app scope. Recheck live scope ownership, rather than trusting
an app-supplied PID, path or instance ID. A same-user connection alone is not
authorization. A connection descriptor can be passed to another process, so
long-lived channels also need per-message kernel credentials and process/scope
validation; initial SO_PEERCRED alone is insufficient.

The source now adds `project_channel.py` for bounded message transport. It
requires both the original connection and every message to identify the exact
live, pinned frontend process. Fourteen real local cases passed, including a
fork-inherited connection, kernel-rejected PID forgery and an attacker with
administrator capabilities in a new user/PID namespace. Merely belonging to
the same app scope is not sufficient to give a compiled child editor-save
authority. Frontend anti-injection and scope approval remain caller duties.

Uploads require exactly one readable regular memory file with write/grow/
shrink/seal seals, an exact declared size and close-on-exec handling. Reads use
explicit offsets, independent of a sender changing the shared file position.
Truncated messages, descriptor excess, unknown fields, duplicate keys and
invalid JSON are refused with received descriptors closed. This is transport,
not a listening service, cancellable worker, project grant or UI integration.

The policy follows [Debian's Unix-socket reference](https://manpages.debian.org/trixie/manpages/unix.7.en.html)
and the [Linux 6.12 credential checks](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/refs/tags/v6.12/net/core/scm.c).
PID-forgery privilege is checked against the user namespace owning the sender's
active PID namespace; a new namespace does not grant authority over an ancestor.
The immutable-content requirements follow [file sealing](https://manpages.debian.org/trixie/manpages-dev/fcntl.2.en.html).

Requests contain bounded metadata and relative project names, with a small
allowlist of operations. They never request host execution or an arbitrary
absolute path. Large contents should use one size-bounded, fully sealed memfd
per message, with exact ancillary-data validation and closure of every
unexpected descriptor. Seals and file type must be checked before reading.
This avoids oversized JSON/base64 allocations and writes racing the read.
Malformed, stalled or flooding clients need bounded rejection and cleanup.

The host broker holds the selected directory descriptor. Every path component
is opened relative to it without symlink traversal; file type, size and
identity are checked on the opened descriptor. Reading, writing, listing,
creating directories, renaming and deleting need separate authority and
revision rules. Shell commands and app-controlled build hooks never become
broker operations. Recovery data must be inaccessible through the broker and
excluded from the private project copy.

## Saves, conflicts and recovery

The broker owns revision records; an app cannot invent a trusted expected
hash or permission. Bounded stable reads record identity and contents. Save
checks for outside changes, stages the complete replacement with ordinary
permissions, synchronizes its contents, publishes and synchronizes the
directory before acknowledging it. New names require atomic no-replace
publication. Elevated permission bits are never imported.

An existing-file check followed by rename is not an atomic comparison against
arbitrary concurrent writers. A useful implementation must preserve the
actual displaced version, including a writer racing the final publication.
On supported Linux filesystems, atomic exchange with a protected recovery
entry is a candidate: retain the displaced inode, inspect it and report a
conflict instead of silently losing a version. Failed operations and recovery
quota exhaustion must retain the private draft and leave Save unacknowledged.
Do not claim transactional conflict protection from a pre-write copy alone.

Successful saves must survive app and launcher exit. Optional unsaved-draft
recovery needs its own bounded, private host store and retention policy.
The private-FD feasibility result does not satisfy crash recovery. Shutdown,
disk-full, interrupted-save, concurrent-edit and recovery UI tests are required.

## Acceptance before default launch conversion

Exercise real high/low-language and C/Git projects through open, edit, save,
build, close and a new instance. Verify fresh caches alongside retained saved
work. Attack path traversal, symlink swaps, special files, descriptor transfer,
wrong scopes, duplicate/malformed messages, changed revisions, blocked I/O and
quota exhaustion. Show actual useful native windows and reviewed recovery and
conflict dialogs. Measure copy/save/startup costs and aggregate memory/I/O.

Only then convert reviewed desktop routes. MIME, command-line, autostart,
service activation and child execution remain part of default confinement;
changing a desktop shortcut alone does not close those routes. Privileged
system tools require their own explicit role and policy.
