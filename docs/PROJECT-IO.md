# Compiler project files

Project loading reads a regular UTF-8 `invariant.toml` with a 16 KiB limit.
Compilation reads regular UTF-8 source with a 1 MiB limit. Both bounds apply to the bytes actually
read, including a file that grows after its initial size check. Pipes and
devices are refused before reading. Invalid UTF-8, link loops and changed file
metadata produce ordinary diagnostics. An invalid nearest manifest never
silently selects a parent project.

Each loaded project records its root directory's filesystem identity. Reading
source or publishing a build checks that identity again. Manifest/source links
that resolve within the project remain supported; outside targets are refused.
After resolution, directory-relative operations open the captured directories
and refuse replacement links. A concurrent directory swap cannot redirect the
compiler into a replacement tree.

On Linux, this uses file descriptors, `openat`-style operations and `O_NOFOLLOW`
on every resolved component. On Windows, the volume/share anchor is captured
first; descendants are opened relative to directory handles with
[`NtCreateFile`](https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntcreatefile).
Directory handles alone are insufficient: a write-attributes handle can turn
an empty NTFS directory into a junction in place, even while deletion/rename
sharing is denied. Child opens and output publication therefore retain their
directory-handle references instead of resolving full child paths again.

Complete output is staged in the chosen build directory before atomic
publication. Linux sets executable permissions on the actual staging descriptor.
Windows publishes and cleans up the original file handle with
[`FileRenameInformation`](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information)
and `FileDispositionInformation`. Staging-name collisions preserve the existing
file. Failed compilation retains the previous executable. Existing link or
special-file output targets are refused. An explicit `-o` still selects its
output directory; it cannot overwrite the source or project manifest.

If a directory changes during publication, the command reports failure. Output
may already exist in the originally opened directory; it is never executed
through the redirected build pathname. `ivc run` retains `build/NAME`, then runs
this invocation's separate private build. Changing the retained file cannot
substitute a different program for that invocation. `--isolated` applies the
existing console sandbox to that private executable, with its normal refusal
and cleanup requirements.

These are compiler filesystem checks. Ordinary Run retains normal user access;
the app permission broker and fresh-instance confinement have their own
boundaries. File metadata checks detect ordinary concurrent edits; they do not
promise a coherent snapshot against a writer that rewrites file contents and
restores metadata. Local Linux filesystems and local NTFS have actual tests;
network filesystem behavior and broader project compatibility need acceptance.

Source checks exercise FIFO refusal, actual reads after file growth, source and
build-directory swaps, Windows in-place junction creation, root replacement,
internal links, Unicode paths, unchanged outside files, retained-output
substitution and kernel handle cleanup. The new modules are included in the
maintained runtime inputs. An existing runtime needs refresh, and the updated
installed/ISO gates remain separate from these local checks.
