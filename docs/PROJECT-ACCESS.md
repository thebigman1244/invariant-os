# Project access and persistence — design, not shipped behavior

The managed Terminal currently starts without host projects or persistence.
Its in-session Editor Save works in private storage. Ordinary desktop tools
still have normal user access. This document describes the next product work;
it does not grant access or establish default confinement.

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
