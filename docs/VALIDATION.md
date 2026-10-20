# Validation record — 0.5 development

Updated: 2026-10-20. Development starts from `feature/system-0.4`, dc36aa8.

## Function support in ivc 0.4

Current source adds high/low functions with i64 arguments/results, forward and
mutual calls, recursion and independent local storage. High functions have
mutable parameters and lexical locals; Low functions have operand arguments,
private labels, fresh zeroed slots and checked returns. Function ABI 1 is
documented and packaged with both runnable recursive examples. Editor keywords
and versioned IR output include the new constructs. Modules and external ABI
interoperability remain open.

All 39 compiler cases pass on local Linux x86-64, including 18 new function
cases: recursive/mutual calls, 64 arguments, local/global separation, preserved
pending operands, checked arithmetic, exact return depths, compiler diagnostics,
retained prior output, both shipped examples and a deterministic 29-function
call graph compared with an independent integer calculation. The actual 129th
active call exits 70 with a controlled error; sequential calls reuse the budget.
Six frontend/IR cases also pass on Windows; its 12 execution cases are correctly
skipped because their output targets Linux.

The complete strict local source suite passes 716 cases in 92.037 seconds with
37 expected environment skips. All 143 Python files compile; shell syntax,
ShellCheck, desktop-file and workflow checks pass. Node remains unavailable.
This run includes the actual Qt/PTY programming probe executing both recursive
examples. Temporary WSL user-session policy is restored after the check.

Review reproduced a real pre-fix crash when a Low function named `main` shared
an entry label: the generated program exited by SIGSEGV. Distinct entry/function
label namespaces correct it; the same program now prints 41 and exits zero.
The regression is part of the function-label native case. Before/after records
are retained under `E:\Invariant-OS-builds\function-abi-1`.

The real Terminal programming probe now builds and runs recursive programs in
both languages using the app's own compiler. The next installed native gate
requires this proof in addition to all earlier conditions, for 45 checks total.
Local source/Qt checks do not accept a refreshed private runtime or new ISO.
Full installed/image tests remain pending while the Windows host lacks the
required free memory. No user processes, drivers or Windows settings are changed
to work around that condition; GitHub Actions remains disabled.

## Compiler project filesystem checks

Current source replaces manifest path reads with bounded regular-file reads and
directory-relative source/output operations. The actual pre-fix CLI blocks on
an unwritten manifest FIFO. A controlled build-directory swap also makes the
old compiler report success while replacing a file outside the project. The
corrected CLI refuses the FIFO and the directory-change case, retaining the
outside file. Both attacks use owned temporary folders; before/after evidence
is retained under `E:\Invariant-OS-builds\project-io-hardening`.

Linux uses captured directory descriptors. Windows now uses `NtCreateFile` with
parent handles and handle-relative rename/delete. Testing rejected two initial
Windows assumptions: metadata-only handles do not prevent renames, and even
read/list handles do not prevent in-place NTFS junction creation through a
write-attributes handle. The final tests perform actual junction changes after
capture and confirm no replacement source is read or outside file overwritten.
Source/build-directory renames, growth after the metadata check, root
replacement, internal links/link loops, Unicode paths, retained-output
substitution, staging collisions and kernel handle cleanup have regressions.

The Windows project/compiler group passes 62 cases with 36 expected Linux-only
skips. The current installed runtime gate now requires 306 cases without skips,
including all 13 project cases and 10 filesystem cases, plus the existing 45
native conditions and 16 basics. Both new helper modules are package/runtime
inputs. Full installed/private-runtime and replacement-ISO acceptance remain
pending. See [compiler project files](PROJECT-IO.md) for behavior and limits.

The final strict local suite passes 726 cases in 87.811 seconds with 37 expected
environment skips. All 146 Python files compile; 19 shell scripts, ShellCheck,
desktop-file and workflow validation pass. Node remains unavailable. The
temporary WSL user-session policy is restored. A native function example also
builds successfully onto the E: filesystem through WSL, separately from the
direct Windows NTFS checks.

Final review also reproduces an explicit-output alias overwriting the actual
manifest behind an internal link. The project now retains that resolved
manifest path, and the guard preserves it. The same controlled command changes
from success with an ELF-overwritten manifest to a normal refusal with unchanged
configuration. Both records remain in the project-I/O evidence folder, and the
native internal-link regression includes this case.

## Local image build checks

The later image-builder namespace correction passes 678 strict local source
cases with 37 expected environment skips in 68.129 seconds. Its actual chroot
case reproduces the original propagation failure and verifies private PID/mount
supervision plus mount/directory cleanup after successful and failed jobs.
Python/shell syntax, ShellCheck and desktop-file validation pass. Node-based
Plasma mock checks remain unavailable. The complete `f561ce5` image build stopped
at the original namespace error, with empty root/container groups and clean
shutdown; it produced no replacement ISO. See [local image builds](LOCAL-VALIDATION.md#local-image-builds).

The corrected `4f2c616` local build completes successfully in 3151.75 seconds,
including 585 cases with 185 expected environment skips inside its minimal
Debian builder. Actual final-SquashFS verification passes with bundled runtime
generation `22182b457d1c4f16b4bc5a4c6e044567`. Root/container service groups are
empty, and the build VM shuts down cleanly without forced poweroff. It produces
a 3,248,422,912-byte ISO and the amd64 desktop package. Read-only export,
new-image boot and fresh-install acceptance are separate gates.

## Current local ISO and desktop boot

Read-only userspace export of all 12 build outputs passes. Image and package
hashes match the builder's manifest, the filesystem is clean, write-open is
refused, and all export processes close. The entire 29,386,342,400-byte source
VDI has the same hash before and after extraction, and the builder stays off.
ISO SHA-256:
`629c3333a9c2df3d37db5a1098d5f4c3aa5f7689380433637af7bc0a48a147be`.
Artifacts: `E:\Invariant-OS-builds\local-iso-4f2c616`.

The actual unchanged ISO passes one offline, diskless UEFI Wayland boot in a new
4 GiB/two-vCPU VirtualBox guest. Its root-owned readiness record, six desktop
conditions, both language examples and exact bundled private generation pass.
Actual app kernel limits and empty cleanup are verified. Both examples also run
in the visible native terminal. Real Ctrl+Alt+T opens the private Terminal
project picker; Escape exits the observed client and leaves no launcher behind.
All four actual desktop/terminal/session/picker frames were hash-verified and
visually reviewed. Shutdown is kernel-confirmed clean, without forced poweroff;
200.813 seconds is the complete harness duration, not a hardware boot benchmark.
Raw and separately reviewed results are retained under
`E:\Invariant-OS-builds\virtualbox-qa\Invariant-Live-4f2c616-uefi-wayland-v2`.

The first attempt remains an overall failure: the extra activation audit's
multiline command transfer timed out, followed by clean shutdown. Desktop/private
readiness and a viewed desktop frame passed in that attempt, but it did not reach
the later terminal/shortcut checks. The local harness now waits for a nonce-named
shell continuation prompt after each source line. A real ordinary-user Bash/PTY
probe receives 47,282 bytes across 240 source lines with the exact expected
checksum and clean shell exit; the subsequent actual VM run above passes.

The activation audit records missing `xdg-mime`/`xdg-settings` and an unset KDE
TerminalApplication. Files, browser and archive catalog entries still invoke
native host tools. This does not accept all default handlers or app isolation.
Source now explicitly includes `xdg-utils` with APT recommends disabled, and the
installed-system gate requires its three commands. That package-list correction
needs a new image; the accepted `4f2c616` image remains unchanged.

Source also supplies Invariant's own SVG boot artwork and a restrained GRUB
layout. A separate 13,158,400-byte menu-only fixture displays the actual new
artwork under both BIOS and UEFI, with both final frames hash-verified and viewed.
The fixture has no kernel, installer or root filesystem. This is boot-menu visual
acceptance, not a replacement OS image or installation test. Evidence:
`E:\Invariant-OS-builds\boot-branding-probe` and the two
`Invariant-Boot-Branding-*` folders under `virtualbox-qa`. The two affected boot-menu
cases and all 21 installer-harness cases pass locally. Other new-image boot paths
remain pending. Fresh-install and original-offline evidence follows.

## Fresh installation of the local ISO

The unchanged `4f2c616` ISO completes a fresh UEFI installation onto a new,
dedicated 32 GiB virtual disk. Before partitioning, the actual installer checks
VirtualBox DMI, one ATA disk, its fixed test serial and exact size. The original
ISO kernel/initrd are selected through its real GRUB console. No physical or
existing user disk is attached. The complete controller takes 624.141 seconds,
with kernel-confirmed clean shutdown and no forced poweroff.

The raw controller remains failed: its newline-only parser missed real guard
and completion output immediately following curses cursor sequences. A separate
review accepts only this identified framing difference, checks the guard precedes
system copying, and verifies completion and actual shutdown. Seven positive and
negative framing fixtures cover complete cursor boundaries, quoted/logged markers,
partial lines/escapes and wrong markers. Raw results are preserved. The first
review also refuses a hypervisor network flag that did not persist; a second
review passes all 17 checks after explicitly disconnecting the stopped VM's
virtual cable. The earlier installation attempt, which could not fetch its
local preseed, remains failed and stopped before partitioning.

The installed disk then passes the original image's offline first-use check
before any package updates, source-package installation or runtime refresh.
The DVD is detached; the virtual cable is off and actual guest link-down is
verified. Bundled generation `22182b457d1c4f16b4bc5a4c6e044567` is image-verified,
both languages run, actual app limits pass and the app scope is empty after exit.
All five guest checks and 13 independent review checks pass. The controller
takes 81.578 seconds and shuts down cleanly without a forced stop. This is an
offscreen programming check, not native desktop acceptance. A powered-off
snapshot preserves this original installed state before subsequent test setup.

The subsequent full installed run uses the exact Debian-built image package,
SHA-256 `e9bd4b0ee056cfec55a359a5ecfde3bf7f5aa0d86854b9bdcf4e1609043ba944`,
and frozen `4f2c616` tests on a read-only, nonbootable source DVD. Its 265 runtime
cases pass without skips, all 16 basic installed checks pass, and runtime-refresh
root-service cleanup passes. A controlled connection to an owned host-loopback
probe is refused, while Debian network access works. These observations apply
to that running guest; persistence of the hypervisor's localhost flag is not
established.

That full run remains **failed** at native C-project persistence: the expected
final-checkpoint file is absent. The old fixture reads that file before reporting
the app's result, masking the underlying error. Shutdown is clean without a
forced stop; total duration is 884.859 seconds. A failed-state snapshot preserves
the disk. An unchanged-app diagnostic subsequently passes all 41 desktop checks,
including C saves, default entries, crash/OOM recovery and the 20-pair benchmark,
in 276.954 seconds with clean shutdown. That diagnostic does not override the
earlier failure or establish its cause. Repeated native persistence testing is
required before accepting this installed image. Source reporting now preserves
the app's status/output when a failed session produces no saved tree, and still
refuses missing output after a zero exit.

All six actual diagnostic programming/recovery frames were independently
hash-verified and viewed. Source reporting has two passing regression cases;
the full strict local suite passes 680 cases with 37 expected environment skips
in 75.515 seconds, plus syntax, ShellCheck and desktop-file checks. Node remains
unavailable. The first local source attempt used a Windows-backed temporary
directory without Unix FIFO/mode support and lacked the active Linux user
session; its failed log is retained. The subsequent check uses Linux temporary
storage and the actual user session. No app policy or deadline is relaxed.

Repeated unchanged native testing then passes four rounds (24 persistent project
sessions) before a fifth-round high-language instance produces no required test
frame. A further read-only diagnostic preserves its underlying app result:
status 134, with `check_project_checkpoint` timing out while waiting for the
detached writer's first file. Screenshot collection had masked that traceback.
Both diagnostic VMs shut down cleanly without forced poweroff; their complete
controllers take 262.250 and 152.171 seconds. The earlier repeat attempt that
failed importing its test module before any app ran is also retained.

The checkpoint writer has a reproducible startup race: its PTY session leader
can exit before the child calls `setsid`, delivering SIGHUP to the still-attached
child. A real PTY/subreaper experiment with a delayed child reproduces that
failure in all three controls and observes SIGHUP directly. Thirty naturally
scheduled controls do not reproduce it. A pipe acknowledgment now holds the
leader until its child has detached and closed its terminal descriptors. Ten
delayed and 30 naturally scheduled handshake trials all create the counter file,
and every owned child is pinned, stopped and reaped. A regression exercises the
actual checkpoint writer with a delayed child through the real PTY launcher;
all ten PTY cases pass. The 20-second file-readiness check and application/resource
limits remain unchanged.

The updated strict source suite passes 681 cases with 37 expected skips in
68.833 seconds, plus syntax/ShellCheck/desktop/YAML validation. A preceding
source run lost its Linux user session and remains failed; the successful check
temporarily keeps that session alive and restores its previous linger policy.
Evidence includes `.work/checkpoint-writer-race-proof.json` and
`.work/checkpoint-writer-handshake-source-user-session.log`. The controlled
race experiment does not override the original failed image gate.

Updated product source `db1c902ada5eafdc617e4455ced4e2602405db11` now passes
the complete installed-source gate: **265 runtime cases without skips, all 41
native desktop conditions, all 16 basics and clean shutdown without forced
poweroff**, in 966.734 seconds. Its new source package SHA-256 is
`136af0d3564cb88f8944d8de851111161184b4c95471adb0aa02e0da67248048`;
this is a local WSL source build, separate from the original Debian-built ISO
package. The read-only source DVD SHA-256 is
`1ac7729aec1f1fae78762e59051609e8968e62d1341992f569987898c7712278`.
Its 92 files and all 234 archived source files were independently verified.

All 20 independent functional/provenance conditions pass. Six actual private
programming/recovery frames and the overall desktop were hash-verified and
viewed. Both language examples are visible in Terminal over Center. Native
high/low/C flows retain 21 acknowledged saves and 12 tree operations across six
fresh project instances; detached-command checkpoints, crash/OOM recovery,
private preparation/app/worker limits and empty cleanup pass. Runtime-refresh
service and kernel cgroup cleanup pass. The explicit `xdg-utils` prerequisite
is installed before the updated basic-system check; this is updated-source
setup, not proof those tools were in the original ISO.

Twenty paired complete programming workflows are independently recomputed on
the same local four-GiB/two-vCPU Wayland guest. Native median/p95 is
2050.589/2136.302 ms; managed is 2421.354/2669.512 ms: 1.181x median,
370.765 ms added. Actual app plus waited-child CPU medians are
2263.216/2230.072 ms; that variance is not a speedup claim. Cold launch,
whole-host resources and broader application performance remain open.

Evidence is under `updated-source-db1c902/independent-acceptance.json` in the
fresh-install VM folder. A powered-off `codex-db1c902-installed-pass` snapshot
preserves this accepted state. Longer native persistence repetition is a
separate reliability check. Original-image offline evidence and the original
failed image-native gate remain preserved; a new ISO incorporating the source
corrections still needs build and boot acceptance.

The longer `db1c902` repetition is retained as a failure: 11 complete rounds
(66 fresh project sessions) passed, then the final round stopped because the
native Terminal was not exposed. The original error and app exit status 134
are retained; the checkpoint writer and its cleanup had passed. The journal
records KDE activating the lock screen during that run. This does not revoke
the earlier complete installed-source pass or accept the longer repetition.

Native checks now wait for actual Qt window exposure within a fixed five-second
bound. The disposable VM harness holds a temporary ScreenSaver inhibitor on a
dedicated local D-Bus connection and hands coverage to the final capture process.
Normal lock settings are untouched. Four private-bus cases verify release,
locked-display refusal, release-error cleanup and client-death cleanup. A real
KDE VM probe passes all six acquisition/handoff/release/configuration checks and
shuts down cleanly in 63.375 seconds. It does not test updated application code.
All 698 local source cases pass in 69.190 seconds with 37 expected environment
skips; temporary WSL user-session configuration is restored. The updated native
gate at that checkpoint requires 44 conditions, retaining all previous 41 and adding inhibitor
acquisition, capture handoff and controller release. Updated installed-source
and long native repetition acceptance remain pending. The later function probe
raises the current native requirement to 45 conditions.

Original-image evidence: `E:\Invariant-OS-builds\virtualbox-qa\Invariant-Install-4f2c616-uefi-v2`,
including `reviewed-installation-network-disconnected.json`,
`offline-first-use/reviewed-offline-acceptance.json`, `installed-gates-4f2c616`
and `native-c-diagnostic-1`. The original frozen-source DVD SHA-256 is
`52e9a7352e4bccc51b4a2806490fd5721028a379d26c188d896a290ff611661d`;
its 92 files were independently extracted and byte-verified. None of these runs
uses a paid runner, the Pi, existing user VMs or physical disks.

## Local installer input audit

The completed `4f2c616` build uses live-build `1:20250505+deb13u1`. Its actual
four cached installer boot-file digests were read from the labelled disposable
build container and compared with independently retrieved Debian metadata.
GnuPG verified the signed trixie Release, which authenticates the SHA-256 and
80,699-byte size of `main/installer-amd64/current/images/SHA256SUMS`. All four
cached inputs match that manifest:

| Input | Bytes | SHA-256 |
| --- | ---: | --- |
| `cdrom/vmlinuz` and `cdrom/gtk/vmlinuz` | 12,142,528 each | `2b2358b37674d2505350528875bb17afae2a36522a9e8a9417eaca65a7da0e08` |
| `cdrom/initrd.gz` | 24,361,578 | `8de544ab627ab794504c530c82de621814386b5b67a492f1e3133390c47ea933` |
| `cdrom/gtk/initrd.gz` | 66,384,512 | `0c64f072959f7b841be9cbd323512da62818947a35a79c5c62430d3fabc2b3cb` |

Both trixie archive/release primary signatures are required:
`04B54C3CDCA79751B16BC6B5225629DF75B188BD` and
`41587F7DB8C774BCCF131416762F67A0B2C39DE4`, matching the
[Debian FTP team's published fingerprints](https://ftp-master.debian.org/keys.html).
The public keyring came from the actual builder's `debian-archive-keyring`
2025.1 package; its SHA-256 is
`506b815cbb32d9b6066b4a2aa524071e071761e7e7f68c3ac74f3061ba852017`.
The manifest SHA-256 is
`31a1a4fc99c5b0a729d261f137cd7e1599bfa6f214f83fe4e596543d8ccf2dec`.

Three actual tamper checks reject an altered signed Release, an altered checksum
manifest and a substituted cached-input hash. Raw metadata, signature status,
captured build-tool source and the result are retained under
`E:\Invariant-OS-builds\build-input-audit-4f2c616`.

All four corresponding files were also independently extracted from the
completed ISO. Their bytes and sizes match the authenticated downloads above.
The actual text-installer archive contains the tools needed for the dedicated
VM disk guard. Twelve controlled shell cases accept its two expected VirtualBox
vendors and refuse wrong product/vendor/size/serial/bus, an extra or absent disk,
missing or failed udev and missing size data. These are guard-condition fixtures;
actual guest-side refusal and installation remain separate acceptance work.
The four-file ISO comparison and archive inspection are retained under
`E:\Invariant-OS-builds\installer-layout-4f2c616`.

This image's recorded 555-package managed-runtime build-root inventory also
validates against the pinned official SPDX 2.3 schema. Its input SHA-256 is
`5b620e7d1f172c9e3510f8a28211e65755aee0ec0d206869c27486cb1412d00b`;
the generated document SHA-256 is
`9521990d3c5f8da3e99afbb83d04602f61bec936dcf4645a2715cfcd199de928`.
Evidence is under `E:\Invariant-OS-builds\runtime-inventory-4f2c616`. This
describes the recorded build root, without final-file or license conclusions.

Scope: these four downloaded inputs, checked after download. Automatic
verification before live-build uses them remains required, along with final
installer-tree/ISO inventories, reproducibility and release signing. Build and
boot acceptance of the resulting ISO remain separate gates.

## Installer verification before use

Source now routes live-build through `scripts/verified-installer-build.py` inside
the existing private mount namespace. The protected Debian keyring must verify
both pinned trixie archive/release signatures; the signed Release binds the
installer checksum manifest and all four component Release files. All four
installer kernels/initrds are checked before a read-only cache is exposed to
the reviewed vendor script. The completed build report requires both verification
and cache cleanup. See [the input policy](INSTALLER-INPUTS.md) for scope and replay
limits.

An actual ordinary-user HTTPS/GnuPG probe authenticates all eight files against
Debian's signed Release. The four boot-file cache keys and hashes match the
previous actual Debian builder's captured inputs. A changed signed Release is
refused by the real verifier with GPG status `BADSIG` and exit 1. Eleven focused
source cases cover signature status/key requirements, changed vendor behavior,
release identity/date/expiry, duplicate/unsafe metadata, literal configuration,
download hash/size bounds and HTTPS refusal.

A real private mount-namespace probe uses the pinned vendor's exact
`Download_file` function. All eight cached copies succeed; modifying each output
leaves both the authenticated source and cache unchanged. A cross-filesystem
hardlink is refused. A controlled unverified fallback cannot populate the
read-only cache or produce a target. Cache removal passes after success and an
injected build failure, and the parent's mounts remain unchanged. The first
probe incorrectly added shell `-u`, unlike the vendor's actual `-e`; its failed
result and controller are retained. The corrected probe uses the vendor's
actual shell behavior.

Artifacts: `E:\Invariant-OS-builds\installer-preuse-probe-1`, including
`authentication.json`, `tamper-and-cache-key-proof.json` and
`cache-kernel-probe-v2.json`. A first tamper probe lost its temporary Linux
keyring between invocations and did not retain its GPG status; that environment
failure is recorded separately. The successful tamper test keeps the protected
keyring alive for the complete operation and removes it afterward.

These are actual download, signature and cache component checks. Complete ISO
construction through the new verification wrapper remains pending; the retained
`4f2c616` ISO is unchanged.

The affected strict local suite passes 692 cases with 37 expected environment
skips in 67.273 seconds. All 140 Python sources compile; 19 shell scripts,
ShellCheck, desktop-file validation and workflow checks pass. Node remains
unavailable. The temporary Linux user-session linger policy is restored after
the check. Log: `.work/installer-auth-full-source-check.log`.

## Free local VirtualBox source acceptance

Product source `6cdd40143e73ad1f10f8c6931f9d36fea3e68732` passes the complete
local recovered-copy regression: **265 runtime cases without skips, 41 native
Wayland checks, 16 basic installed-system checks and clean shutdown**. The full
controller took 805.187 seconds; runtime tests took 77.234 seconds. No forced
poweroff, paid service or GitHub runner was used. The separate local source suite
passes 677 cases with 37 expected environment skips in 62.467 seconds.

The exact nonbootable test DVD was independently extracted and byte-verified.
Source manifest SHA-256 is
`c90c4e1baea0977e4949bd808cebca0ec5a3d3aa5558d90abefbf474fc6dc8e9`;
package SHA-256 is
`a91cc21f8cd040dfa68910bff3843810466319e32105d65b5b40c3f53fbe3ccb`.
The actual guest used its Oracle/innotek DMI, fixed ATA serial and one 32 GiB
virtual disk; it was not a container. Independent review checked the exact raw
serial result objects, source/package binding, module counts, kernel limits,
root refresh cleanup and all six exported frame hashes before visual review.

Both default programming desktop entries open private sessions. Durable reopen,
review/final checkpoint, separate worker permissions, native compiler layout,
shared preparation/app/project/recovery budgets and owned empty cleanup pass.
The actual offscreen and Wayland high/low/C+Git flows retain 42 saves and 24 tree
operations across repeated fresh instances. Actual SIGKILL/group-OOM flows retain
four acknowledged unsaved drafts across 18 programming/recovery flow instances.
These checks cover the programming workflows; other application, MIME, CLI and
service activation routes remain open in the complete release ledger.

All six actual frames were reviewed: Terminal, saved Editor, final project
review, saved-version recovery, unsaved Editor and unsaved-draft recovery. Dark
native controls, source text/previews and action/status rows are legible, and
all controls fit the captured windows. The overall desktop capture also visibly
shows both language outputs in Terminal over Center. This does not complete
scaling, accessibility, light-theme or whole-desktop UI acceptance.

| Frame | SHA-256 |
| --- | --- |
| managed-native-wayland-6cdd401 | `32209a7ca68996d6d22b4ff40c318cdad0512cfe5823fbea30b67a2e87a10a6f` |
| managed-editor-wayland-6cdd401 | `facba866d722968f7557b43cf36ebe5ec4a2eed636324518b12a8f4409cf48d2` |
| project-review-wayland-6cdd401 | `245c8f61825a23f7e6b44ebd414f1afa334c86e7f14f39ea5f77181dad5c44bb` |
| recovery-wayland-6cdd401 | `8db2670484f127b690b5deb0a9168889681425223b30ca4ad0342ce99c6ab142` |
| unsaved-editor-wayland-6cdd401 | `43eb188e2181204c322813a7d671af63e39d5caceb7ae40c4ffcd5644b39b943` |
| unsaved-recovery-wayland-6cdd401 | `6f16792c77ad3030ebd241708f83a85c64f3bb1216600160149c7194920a9091` |

The 20 paired complete programming workflows pass alternating sample order,
fresh-state identity, actual application resource reports, generation, timing
phases and cleanup verification. On this AMD Ryzen 7 5800XT two-vCPU VirtualBox
Wayland guest with 3 GiB allocated, native median/p95 is 1709.674/1818.691 ms;
managed is 2080.657/2265.378 ms, a 1.217x median ratio and 370.983 ms median difference.
Actual app plus waited-child CPU medians are 1866.486/1844.148 ms; that difference
is variance, not a speedup claim. Managed preflight, preparation and approval/
release phase medians are 82.265, 104.799 and 166.518 ms. This is a cached complete
workflow measurement, not cold/first-paint latency, aggregate peak RAM, admission
under load, whole-host responsiveness or physical-hardware acceptance. Different
historical hosts cannot establish an absolute improvement.

The original local software-emulated install and its failed offline first-use
result are unchanged. Its root disk was copied with every virtual byte compared
and the original unchanged, then recovered separately. The preceding 792d710
run successfully rebuilt its runtime but failed one of 265 cases when a process
exited during a procfs read. Both missing-file and missing-process races are
now handled without accepting other inspection errors; the failed raw run is
retained. The corrected build verifies the root refresh service and its actual
kernel cgroup are empty. The VM powers off with its kernel poweroff marker.

This is installed-source acceptance on a recovered copy. **It is not fresh-ISO
installation, original-image offline acceptance, Windows-preserving recovery or
publication readiness.** A powered-off snapshot preserves the accepted test
state before local image-builder preparation. The next image must still embed
the current defaults/shared policy/shortcut and zstd/dosfstools contracts, then
pass fresh live/installed tests. No local replacement ISO has been built yet.

Raw records, six PNGs and independent review are under
`E:/Invariant-OS-builds/virtualbox-qa/Invariant-QA-2fca451-HW/regression-6cdd401`.
Earlier failures remain alongside it. Historical hosted results below retain
their recorded scopes; hosted Actions remains disabled.

## Alpha7 source — installation-safe host records and application measurements

Alpha7 introduces registration format 2. It pins the complete records of every
host package present at refresh, except the four reviewed `all`-architecture
live-session packages: `live-boot`, `live-boot-initramfs-tools`, `live-config`
and `live-config-systemd`. A new unrelated host package does not alter the
already-built programming environment. Changing/removing any registered package,
including its configuration fields, still refuses a new launch. Existing format 1
registrations retain exact full-status validation. Runtime commits, app sources,
root ownership, empty search paths, maintained backend checks and kernel budgets
remain enforced. Refresh still refuses *any* package-database change during its
build, including an otherwise harmless addition; no mixed generation is published.

This responds to the actual alpha6 installation below. A replay uses its verified
image status and observed additions/removals: 1,622 existing non-live package
records remain pinned. Added record metadata is synthetic in that replay; this
is not a replacement for actual offline installed acceptance. All 27 root/runtime
record cases pass with one expected ordinary-user skip. They cover immutable image
binding after installer-style changes, retained existing-package/configuration
checks, legacy behavior, malformed/duplicate/excessive records, registry bounds,
ownership and real SquashFS extraction.

The first performance run exposed that wrapper `RUSAGE_CHILDREN` does not cover
the same process tree in both modes. Alpha7's real Terminal now reports its own
CPU/RSS and waited-child counters during the programming check. The collector
requires that application report, retains controller counters separately and
records managed preflight/preparation/release/exit/cleanup timing. These are not
aggregate peak memory or first-paint latency. A real native programming entry
case verifies the report. The full pinned-Qt local suite passes **607 tests with
36 expected environment skips** in 44.272 seconds. A new image and installed
measurements are still required for these source changes. The first Debian GUI CI
run correctly refused the new real-entry test because that suite still ran as
root. The CI suite now runs under the same ordinary test user as the actual
Terminal entry checks; the product privilege guard remains unchanged. That ordinary-user run also exposed
an older GUI test that equated the presence of bubblewrap with a usable local
user manager. The test now probes the actual sandbox, checks the same hard
refusal in environments without it, and requires success when the mandatory
sandbox-test flag is set.

## Alpha8 image preparation

The first alpha8 attempt `39069388460` stopped during source preflight because
two older tests still expected the alpha7 release number. No alpha8 ISO was
built or accepted. Both assertions now match alpha8; the complete local
pinned-Qt check passes 614 cases with 37 expected skips in 43.972 seconds.
The corrected image build still needs its own exact-artifact acceptance.

## Corrected cache — installed acceptance and paired measurements passed

The [complete installed gate](https://github.com/thebigman1244/invariant-os/actions/runs/39067635986)
passes at `dc3c9f35f085989a5f7545bcfd9ec2a50c5160de` on the verified alpha7 ISO:
**original-image offline first use, 240 runtime cases without skips, 36 native
desktop checks, all 16 disk checks and clean shutdown**. Only a new disposable
virtual disk was attached. The full harness took 834.9 seconds. Normal test
setup then installed that exact current package and rebuilt its programming
runtime; those cache/style/compiler updates are later than the original image.

All four cache cases pass, including actual exported checked-hash headers/source
hashes at epoch mtimes. Target Python is 3.13.5, cache tag `cpython-313`, magic
`f30d0d0a`: 626 source modules were checked, with one external symlink skipped.
The runtime generation is `0d3acdad46ad4a2c986d070e341a62de`, runtime commit
`3f29285379cc0134cd9dd3269befff4fce312e5ab971c8cf81ec0ecc43513ab0`.
App inputs, root ownership, fixed backends, namespace checks, resource limits
and empty-scope cleanup remain enforced. The 18 persistent/crash-flow instances
verify 42 saves, 24 tree operations, six checkpoints and four draft receipts.
All six actual native Terminal/Editor/Review/Recovery/draft frames were
checksum-verified and visually reviewed. The earlier 236-case failed run remains
failed; this successful run uses its own recorded source and evidence.

The separate collector completes first observations plus 20 alternating measured
native/managed pairs, with another 21 native and 21 managed fresh instances.
Within this two-vCPU AMD EPYC 7763 KVM guest, median wall time is
**2,755.419 ms native / 3,156.129 ms managed** (ratio **1.145**, about **14.5%**
extra). P95 values are 2,868.128/3,354.302 ms. Actual app plus waited-child median
CPU is 3,371.462/3,406.285 ms (about **1.0%** extra). Managed approval/release
reaches a median 363.469 ms; the following app phase is about 2,734.779 ms.
Raw samples and recomputed statistics, phase timings, app resource reports,
unique identities, unchanged environment and exact generation are verified.

Earlier slow measurements used another VM CPU model; their absolute times are
not a controlled before/after hardware comparison. These within-run paired
results establish this complete-programming-workflow result, with the managed
validation still included. They do not establish startup-to-first-paint, aggregate
peak memory, broader app budgets or physical hardware performance.

Source now includes the subsequent pidfd teardown-audit regression (241 runtime
cases required next). Alpha8 incorporates the style, compiler output and checked
cache changes into a new image so they can be verified before any test updates.
An audit of the actual alpha7 image also records 103 desktop entries, 12
autostarts, 29 D-Bus services and one unfollowed symlink alias. These are route
inventory counts, not app-isolation acceptance. Its ordinary Terminal entry still
runs with host-user access; Open Project is the managed programming route.
Default launch/MIME/CLI/service confinement remains open in the complete ledger.

## Measured Python cache cost and source correction

The separate [installed measurement](https://github.com/thebigman1244/invariant-os/actions/runs/39065588243)
at `57ba224` on the older alpha6 ISO failed overall at its expected format 1
original-image offline gate. Later current-package workflows independently
passed 234 runtime cases without skips, 36 native checks, 16 disk checks and
clean shutdown in 760.7 seconds. All six installed frames were reviewed: the
Terminal/Editor menu bars now match their dark content. The 18 persistent/crash
instances again confirm 42 saves, 24 tree operations, six checkpoints and four
draft acknowledgments, plus 21 native and 21 managed benchmark instances.

With 20 alternating measured pairs, native/managed median wall times are
2,297.994/5,498.357 ms; p95 values are 2,445.570/5,567.556 ms (ratio 2.393).
Actual application plus waited-child median CPU is 2,648.102/5,858.772 ms.
Managed launch phases reach approval/release at a median 303.905 ms; the app
then accounts for about 5,148.831 ms. Owned cleanup is below one millisecond.
This points to application work rather than a multi-second approval delay.
The measurements remain complete-workflow observations, not first-paint,
aggregate peak memory, hardware or a met performance budget.

The actual alpha7 SquashFS confirms an invalid standard-library cache example:
`argparse.py` is 102,058 bytes with epoch mtime 0, while its timestamp pyc still
records 1,786,363,619. Cache flags are 0. The source/pyc digests and exact runtime
commit are retained in `python-cache-diagnosis.json`. Immutable export therefore
invalidates that timestamp cache and makes Python compile the source again.

New source compiles the clean APT root's standard-library and distribution
modules with its own interpreter, using
[checked source hashes](https://docs.python.org/3.13/library/compileall.html).
It verifies every generated normal cache header against the corresponding
source and records the compiler/cache metadata in runtime provenance before
export. Root-owned immutable code caches coexist with fresh private user state.
Package/input/ownership/commit/backend checks and resource limits remain enforced.

Three local cache regressions verify actual read-only imports after epoch
normalization, rejection of changed same-size/same-mtime source, compilation
without executing module bodies and failure on syntax errors. A fourth mandatory
VM case checks real exported cache headers/source hashes at epoch mtimes. Local
pinned-Qt source checks pass **613 cases with 37 expected skips** in 44.688
seconds; all 27 root/runtime cases pass with one expected ordinary-user skip,
and the package builds. The next installed gate requires **240 runtime cases**,
including four cache and 21 compiler cases, without skips. Actual corrected
runtime performance is still pending; no speedup is claimed from these fixtures.

## Native compiler output reliability

The shared x86-64 output helper now continues after a successful short write
and retries `EINTR`; other write errors or zero progress exit 74 with a
best-effort stderr diagnostic. This applies to high-level text/number `print`
and Low's number `print`, preserving Low's explicit raw syscall semantics and
normal inherited signal behavior. The ELF remains static PIE with RX/RW
separation and a non-executable stack.

All 21 native compiler cases pass. One regression fills a real 4 KiB nonblocking
pipe and requires a reported error after the exact prefix, rather than silently
losing the rest and continuing. Another uses parent-child syscall tracing of
the emitted native ELF: it injects one `EINTR`, then performs a real five-byte
write and returns its short count, requiring exact complete UTF-8 output and
normal exit. Both tests fail against the previous emitter. The full local
pinned-Qt suite passes **609 tests with 36 expected skips** in 44.599 seconds.
These source changes follow the running image; installed runtime acceptance
will now require 236 cases, including all 21 compiler cases, without skips.

## Programming window appearance

Terminal, Editor and recovery entry points now apply the same native Qt dark
palette, including menus, toolbars, dialogs, disabled controls and selections.
This corrects the light fallback menus visible in the earlier isolated-session
captures. The style module is packaged and pinned with the managed application
inputs. Actual target-Qt Terminal/Editor/menu/save-dialog renders were viewed;
no desktop-wide preference is written. The full local suite passes 607 cases
with 36 expected skips in 44.403 seconds, all 27 root/runtime cases pass with one
expected ordinary-user skip, and the desktop package builds. These appearance
changes follow the running image at `e28be5d`; native installed review is pending.

## Alpha7 image — live boot passed, first offline gate passed in progress

Private candidate `candidate-0.5.0-alpha7-e28be5d-39065333846-1` is built from
`e28be5d2f0c376d40a1f62602b7da61bf53b6500`. Both ISO part hashes, the complete
ISO and package checksum were verified locally. The ISO is 3,265,167,360 bytes,
SHA-256 `9e5afa872c4a211c808a3ea3df6e40565e06ec4676027356d561e218778ff605`;
package SHA-256 is `2970bbef2ca45bd1b1bbe7e280308780136d3a43867857eeda479929dcd398d2`.
Actual packaged runtime verification passes for generation
`d8c5fb634380472eaae8923426b4ae8d`.
[BIOS/UEFI live boot](https://github.com/thebigman1244/invariant-os/actions/runs/39065333846)
passes in 309.6/339.1 seconds, including the exact bundled runtime and native
Wayland Terminal. All six actual live frames were checksum-verified and visually reviewed.

The [fresh installed gate](https://github.com/thebigman1244/invariant-os/actions/runs/39066601168)
at `710dd86` has passed the original-image offline check before test updates:
ordinary user, disposable disk, boot without ISO, all virtual NIC links down,
and original bundled tools all pass. Its exact image generation, image binding
and empty scope are verified from the in-progress snapshot. This is the first
positive actual offline acceptance of format 2. The terminal result failed overall: 236 runtime cases ran without skips, with
one OOM teardown-audit failure. The kernel group was already verified empty;
a process exited between reading its namespace link and reading its status,
and the old test reported the resulting `ENOENT` as a survivor. Native desktop
acceptance (36 checks), all 16 disk checks and clean shutdown pass. The whole
harness took 793.1 seconds. This partial result is not full installed acceptance.

The corrected audit pins process identity with a pidfd and checks the kernel's
exit indication before reporting a survivor, retaining the OOM event, empty-
cgroup and subsequent-instance checks. A real-child regression first requires
a live process to be reported, then kills/reaps it immediately after reading
its namespace and requires its racing exit to be accepted. The full local suite
passes 614 cases with 37 expected skips in 44.414 seconds. The next complete
source gate requires 241 runtime cases without skips. The cache-measurement run
at `dc3c9f3` was already queued with 240 cases and the earlier strict audit; its
result must retain that source/version distinction.
The recorded 555-package runtime build-root inventory is exported to SPDX 2.3
and validated against the pinned official schema; final file/license/signature
acceptance remains open. Later style/compiler/cache changes follow this image.

## Alpha6 image — built, first offline installation refused

Private candidate `candidate-0.5.0-alpha6-eae5638-39059883497-1` was built from
`eae56381f218101ddcacea6cfee0a824cc8067d4`, downloaded and reassembled on E: with
both part hashes, the complete ISO and package checksum verified. The ISO is
3,265,167,360 bytes, SHA-256
`3d423ae4f1c6aec8fca2a2a406a3803473921bcd3d82e99cef976e099a785114`.
Its **actual packaged SquashFS** passes root-owned runtime/input/deployment
preflight. The bundled generation is `603aa90b0db745cc91a7d65043a131ac`;
its app/runtime commits, registration digest and package inventory are retained.
The 555-package recorded runtime build-root inventory was exported to SPDX 2.3
and validated against the pinned official schema. Export SHA-256 is
`143047bb675bf03f8b5a496ee9a76ce10a8fdc211a474231e7e31b13209ff5ec`.
This is not a final file inventory, license audit or signed Invariant release.

The [combined live run](https://github.com/thebigman1244/invariant-os/actions/runs/39059883497)
**failed overall**: BIOS reached a damaged plain serial JSON message and the
harness waited 901.0 seconds without fetching the authoritative file. Its eventual
frame shows inactive display output after the long idle. UEFI passed in 342.0
seconds with the exact bundled generation, both languages, all desktop checks,
managed native Wayland, real Terminal examples and exposed desktop frames.
All three UEFI frames were checksum-verified and viewed.

`0054bd8` makes the serial prefix trigger the existing bounded checksum-framed
root-owned file readback. The damaged serial JSON is never accepted as the
readiness verdict. [Corrected BIOS run](https://github.com/thebigman1244/invariant-os/actions/runs/39063535685)
**passed** in 310.3 seconds and explicitly records `serial_json_damaged=true`:
the real corruption was recovered through the authoritative report. Its new
three frames were checksum-verified and visually reviewed: a readable Center
and Terminal with both actual language examples. The focused boot harness passes 20 cases.
These are whole harness durations, not startup benchmarks or Secure Boot tests.

The [first installed alpha6 gate](https://github.com/thebigman1244/invariant-os/actions/runs/39061317799)
at `caecf35` **failed overall** because original-image offline first use was
refused. The user/disk/boot and network-link-down checks passed, but the format 1
full-status digest changed during installation. The bounded diagnostic identifies
24 package changes: 20 additions (bootloader, console and VM-support packages)
and removal of exactly the four live-only packages above. No previously retained
package changed. Alpha7 addresses that compatibility issue without adopting the
new status or rebuilding during the first-use check.

After that refused first-use check, the same failed run's normal test setup
installed the verified current package and rebuilt its runtime. Those later
workflows passed **234 runtime cases without skips, 36 native desktop checks,
16 disk checks and clean shutdown**, with no physical disks attached. The complete
harness took 920.8 seconds. The 18 persistent/crash-flow instances confirmed
42 saves, 24 tree operations, six checkpoints and four unsaved-draft acknowledgments.
All six actual Terminal/Editor/Review/Recovery/draft frames were checksum-verified
and viewed. These partial functional results do not override the original-image
failure. Package SHA-256 is
`cacd171d4514325ec7297222db35c440aa5ecc4cb69df4d272179430ec4afe3f`;
read-only source manifest SHA-256 is
`ffe326e2488d7a67ff22aa15875a43a2b5c09a401898278143485a2a811bd6b2`.

The separate performance collector completed first observations and 20 measured
native/managed pairs: 42 extra fresh workers/apps. Whole-programming-workflow
median/p95 were **2,417.864/2,640.808 ms native** and **5,568.478/5,713.652 ms
managed**. Managed time includes its additional validation; this is not startup
latency. The measured overhead remains unresolved. The earlier controller/waited-
child CPU and RSS counters have different wrapper-tree coverage and must not be
presented as a comparable application CPU/memory result. Alpha7 adds the actual
application report and launch phases before further optimization.

The original X11 run `39061732708` and fail-safe run `39061734598` failed
before authoritative readiness readback, with damaged serial JSON. Corrected
[X11 BIOS/UEFI](https://github.com/thebigman1244/invariant-os/actions/runs/39065111919)
now passes in 310.6/342.0 seconds, and
[fail-safe BIOS/UEFI](https://github.com/thebigman1244/invariant-os/actions/runs/39065113819)
passes in 346.3/407.9 seconds. Both recover the damaged serial stream through
the checksum-framed root-owned report. Fail-safe acceptance verifies every
required option from the running kernel and the actual X11 session. X11 uses
the expected offscreen managed check plus a separate actual X11 Terminal.

All six live entry/firmware pairs now have 18 checksum-verified, visually
reviewed Center/desktop/Terminal frames, with the exact bundled generation.
The local live-matrix proof keeps the original installed-offline result false
and does not override the earlier combined run's failure. A new alpha7 image,
offline first use, performance improvements and hardware/publication acceptance
remain open. Alpha7 image run `39065333846` is building at `e28be5d`; current
source, package, Debian GUI and backend CI pass at `95a6971`.

The earlier alpha6 build `39058266760` failed after writing its ISO because the
post-build verifier inspected live-build's mutable outer root. It delivered no
image and performed no live boot. Its log/JSON remain retained privately. The
corrected verifier reads the packaged SquashFS; its real regression accepts an
image despite changed builder status, refuses changed packaged status and leaves
the registration untouched. Rejected future builds retain diagnostic archives.

## Unsaved drafts — installed crash acceptance passed

The [corrected installed draft gate](https://github.com/thebigman1244/invariant-os/actions/runs/39056120084)
passed on attempt 2 at `c23e7c767a92fc8dd04a62cee7fdbbf147921cfb`:
**234 runtime cases with zero skips, 35 native desktop checks, 16 disk checks
and clean shutdown**. Only a disposable virtual disk was attached. The complete
harness took 538.2 seconds; this is not a startup performance measurement.

Both native Wayland and offscreen flows typed unsaved Unicode source through
the real Editor and waited for its matching durable recovery acknowledgment
while the document stayed modified. The host sent SIGKILL through the pinned
frontend's pidfd only after that barrier. Another app allocated beyond its
verified 1 GiB scope limit; the kernel reported a positive `oom_group_kill`
delta. Neither terminating app saved the original project. Separate recovery
and export workers returned the exact sealed draft, refused an existing
destination and preserved the source. A fresh app imported only saved source
and fresh private state, leaving older drafts retained. App and worker scopes
emptied. The actual native recovery window previewed and exported the killed
app's draft.

The gate covered 18 app instances: 12 normal high/low/C+Git sessions and six
termination/fresh-instance sessions. It confirmed 42 normal durable saves,
24 durable tree operations, six final checkpoints and four independent draft
acknowledgments. All six actual Terminal, Editor, final Review, retained-copy
Recovery, unsaved Editor and unsaved-draft Recovery PNGs were decoded,
checksum-verified and visually reviewed. The source package SHA-256 is
`c4317a10c0eecd27f980ac0bacafc1820baa6cb3a612890c1d9451c9195b7d86`;
the read-only source manifest SHA-256 is
`20452710a4100d0267f1180654fd2efba785ff43ae3f2e6671295cb00b5f8c86`.
These are current-package tests in the older installed `d03ad84` image;
they do not prove the source is already embedded in a new ISO.

The [first draft run](https://github.com/thebigman1244/invariant-os/actions/runs/39054940274)
at `0ff6594` passed the actual crash/OOM workflows and native/disk/shutdown
checks but **failed overall**: two of 234 runtime cases could not reach an
auxiliary socket hidden by their own private `/tmp`. No cases were skipped.
The fix binds only that control socket; readiness, credentials, pidfds, FIFO
refusal and signals remain checked. All 12 focused draft/observer cases also
pass with the system temporary-directory layout. Attempt 1 of the corrected
run stopped before runtime tests because a signed-APT package download was
reset by the Debian server. The same pinned job passed on retry without
relaxing TLS or signature checks. Both failed evidence sets remain retained.

Source/package/Debian GUI CI and security CI pass at `c23e7c7`. Its local source
suite completed 582 cases with 27 expected environment skips. Draft checks
exercise coalescing, independent launch namespaces, exact replay/sequence/size/
quota refusal, unsafe entries, displaced-file races, write/sync failure, actual
confined workers and sealed export. Nineteen Editor/service cases cover debounce,
newer edits during delayed receipts, Save priority, modified/baseline preservation,
pending close and refusal of automatic retries after uncertain completion.

A newer local Qt 6.12 harness originally finished its recovery cases and then
crashed in Qt's final widget cleanup visitor. The standalone recovery entry
point exited cleanly. Explicit disposal of owned test/helper windows after IO
cleanup fixes the harness: all 14 recovery cases exit cleanly on both Qt 6.12
and the target Qt 6.8.2.1. Shipped app behavior is unchanged by that fixture fix.
Power-loss certification, pruning/history controls, folder restoration and
durable replay across worker restarts remain open.

## Final close checkpoint — installed acceptance

The [installed final-close gate](https://github.com/thebigman1244/invariant-os/actions/runs/39051311293)
passed at `b9ecd121fb66fe6ca86d077e15324fc74031b8e4`: **212 runtime cases with
zero skips, 28 native desktop checks, 16 disk checks and clean shutdown**. It
used a disposable virtual disk, no physical disks and no Secure Boot. The whole
harness took 610.6 seconds; this is not a startup performance measurement.

High/low-language and C/Git projects each reopened in two native Wayland and two
offscreen sessions: 12 fresh instances, 42 confirmed file saves, 24 confirmed
folder/removal operations and six final checkpoints. A real detached writer was
stopped before final review, its stable output was kept, and the exact bytes
reopened in the next instance. The frontend remained visible, private build
outputs stayed unselected, outside files stayed unchanged, private home/cache
state stayed fresh, and app/worker scopes emptied.

The source package SHA-256 is
`6205dc5f7798ecceed3bfa78e810e9c27b698986588f63a1891ef01533762a7e`;
the read-only source manifest SHA-256 is
`9a4af5f83974a2e7d4bd7cc34a20be300dfe175dd5570c8128834f3fe007309b`.
All four actual Terminal, Editor, final Review and Recovery frames were decoded,
checksum-verified and visually reviewed. The final Review frame is 42,714 bytes,
SHA-256 `082dd9b9dcad98965b8bceaa1dcf16b8f5cee339a8a77be03f6de666d1bbc5e2`.
The retained ISO is still `d03ad84`; this gate installs the verified current
desktop package and builds its managed runtime inside that older installed OS.
These source changes still need a new image with an out-of-box runtime.

The current source run completed 561 tests in 35.844 seconds, with 27 expected
environment skips. Ten new ordinary-user Linux cases use actual systemd scopes,
cgroup freezing, pidfds and a protected bubblewrap frontend. They stop detached
writers and a task-limited fork storm, preserve the frontend/supervisors and an
outside process, reject wrong-scope or changed-executable peers and unknown
startup members, retain another operation's pause, resume after inspection/
signal failures and exercise the independent manager thaw fallback. Repeated
capture/close checks do not leak descriptors. These are process-control primitive
tests; the maintained Flatpak and complete installed GUI passed the separate gate
above. Source/package/Debian GUI CI passed at the same commit.

Authenticated transport refuses checkpoint target fields, transferred handles
and child senders. The narrow file worker refuses process control. The real Qt
adapter confirms a refused checkpoint cannot scan, keep, acknowledge a baseline
change or close the project. The installed workflow exercises the real successful
path alongside those refusal checks. The newer unsaved-draft acceptance above
supersedes this earlier checkpoint.

## Persistent project sessions — current source acceptance

The [installed project gate](https://github.com/thebigman1244/invariant-os/actions/runs/39016242668)
passed at `aa5bba455d52ad3d821ede7f6ded440df37ceb30`: **155 runtime cases with zero
skips**, **21 native desktop checks**, all **16 disk checks** and clean shutdown.
The whole installation/test harness took 573.8 seconds; this is not a startup
performance benchmark. It used KVM/VirtIO and a new disposable disk, with no
physical disks or Secure Boot.

Both original languages and C/Git each ran in two fresh offscreen sessions and
two fresh native Wayland sessions. All 12 sessions exercised two asynchronous
Editor saves, including an edit before the first receipt: 24 acknowledged saves
in total. Host source hashes matched a fresh instance's opened copy. Retained
home descriptors prevented device-ID reuse while checking fresh home/cache
state. Outside files stayed unchanged; build outputs stayed in the private copy;
app and file-worker scopes emptied. Actual app children inherited no save
connection and were refused debugger attachment to the saving frontend.

The source package SHA-256 is
`03c8324e5078767fbee9a0b1b96a4e24ce4c1bca8775bd7879415e4160a055d8`;
the read-only source manifest SHA-256 is
`13114ae3d77b1f33787369c094da156e2779f42d42c16ec8d78a0514e16fb858`.
The actual persistent Terminal frame (18,938 bytes) has SHA-256
`d6cd88df012a6be257aee18daae494d1126ff8551568af7eb2d4c7e370b81e31`;
the Editor frame (17,601 bytes) has SHA-256
`8554f5056d42e5d8b98dba872932edb239123eb8defc3e5e2d66ac930146aa14`.
Both were decoded, checksum-verified and visually reviewed on E:.

The first [155-case attempt](https://github.com/thebigman1244/invariant-os/actions/runs/39015331068)
failed its new project check after 154 runtime cases passed: its required child
confirmation was visible in the PTY but was not forwarded to the controller.
The correction adds an explicit PTY assertion and confirmation forwarding;
no security or save condition was relaxed. Failed evidence remains retained.

Later `b16bf24` changes build hooks, documentation and failure reporting, with
no app-module changes from the accepted `aa5bba4`. Its [Debian GUI check](https://github.com/thebigman1244/invariant-os/actions/runs/39016575704)
also executes the image's development hook using an ordinary account and
temporary private home. The retained ISO below still predates current source.
Default desktop confinement, shell persistence/recovery, broad compatibility,
aggregate performance, VPN policy, final signing/updates and hardware remain
separate open requirements.

## Latest alpha5 image and installed gate

The private alpha5 image is source `d03ad844e85aa1a348b2bb25533419c9f77f3e54`,
2,779,578,368 bytes, SHA-256
`1e4617e9699bbf501081a76855fc40ff4fb08c7b56cd1829e236f2d97af7e3a2`.
The multipart files and complete image were verified on E:. Its actual
[default Wayland BIOS/UEFI](https://github.com/thebigman1244/invariant-os/actions/runs/38973658578)
and [explicit X11 BIOS/UEFI](https://github.com/thebigman1244/invariant-os/actions/runs/38976338790)
gates passed, including checksum-verified readiness and native terminal examples.
The Wayland UEFI frame was reviewed. Firmware tests use KVM and VirtIO, with
no physical disks or Secure Boot; their total harness times are not hardware
boot-performance measurements.

The [installed run at controller 10728eb](https://github.com/thebigman1244/invariant-os/actions/runs/38980592672)
passed all 16 disk checks, all **56 runtime cases without skips**, all 15 native
Wayland desktop checks and clean shutdown in 296 seconds overall. The stored
source manifest SHA-256 is
`763b193a9744160e9a603a9d3c30f7acf478433a234abb8f5c62e21b04a55a01`.
The desktop frame was reviewed. Guarded Flatpak release and refusal both passed
with the installed OS guard/global OOM policy. Actual limits before approval
were memory 128 MiB, swap zero, 32 tasks, CPU 100% and group OOM kill enabled.
All four unsafe profile requests were refused. The app inherited no control
channel, could not reconnect to the closed listener and left an empty scope.

The third retained [failed 56-case run at 31717ea](https://github.com/thebigman1244/invariant-os/actions/runs/38979668856)
again passed 54 runtime cases and all installation/desktop/shutdown checks.
It established that Flatpak's empty X11 directory uses a dedicated private tmpfs,
rather than the surrounding private `/tmp` filesystem. The revised verifier
requires an exact tmpfs mount with a device absent from every host mount,
plus no host inode sharing, symlinks or directory contents. This passed the
subsequent 56-case gate above. All earlier failed reports remain retained.

## Scoped project storage — installed primitive acceptance passed

The [installed storage gate at 7b25ce7](https://github.com/thebigman1244/invariant-os/actions/runs/39009229625)
passed all 16 disk checks, **114 runtime cases without skips**, all 19 native
desktop checks and clean shutdown. All 27 storage tests imported the actual
OS-owned module and checked its hash against the verified source. This includes
private workspace copying, conflict/displaced-version recovery, crash windows,
quota and file/mount identity checks. The existing managed edit/save/run and
native compiler probes still passed; the app scope was empty afterward.

The source package SHA-256 is
`c5e903133cbdd741f0693a474ac459f978b57a46ef32789ceff4862c728b94d5`;
the payload manifest SHA-256 is
`2a00ea97255c0cce972f893dc9f2bb115f6c26913c9e400349f3a29edf884c51`.
Both private app frames were hash-verified and visually reviewed:

- Terminal: 71,747 bytes, SHA-256
  `bb6c2cb689eb21e4e8be6383a947b26efd61c2998164f4ba707e9fdc84d0869a`.
- Editor: 18,815 bytes, SHA-256
  `39ba884fa6e6c622a7d80f2187fe4c4544d0587654df8bb7905fcc779a8088cd`.

The whole harness took 539.3 seconds, not a performance benchmark. Storage
remains unwired to desktop persistence. Later message-transport tests do not
retroactively belong to this run. The retained ISO remains d03ad84.

## Static position-independent compiler — installed acceptance passed

The [installed gate at d1998c8](https://github.com/thebigman1244/invariant-os/actions/runs/38993270483)
passed all 16 disk checks, **87 runtime cases without skips**, all 19 native
Wayland desktop checks and clean shutdown. Both actual managed Editor
edit/save/PTY-run workflows passed. Actual emitted app binaries and repeated
native address probes passed, alongside 19 compiler cases inspecting real
randomized code/data mappings for both languages. The filtered preparation,
private context, resource limits and verified-empty cleanup remained enforced.

The source package SHA-256 is
`8d9ae4f6695e7d5d484e4d51359e214f7956498f6167416d4d7641e4879a33d0`;
the payload manifest SHA-256 is
`60a260c634675f2b71d827b51fd87e836a7108a039444406c35d55197e248060`.
Both actual app PNGs were checksum-verified and visually reviewed:

- Terminal:74,538 bytes, SHA-256
  `c9d465cd4f6453bc658b49b0cd82d93cf840cf39375db36788930edd54794fcf`.
- Editor:18,343 bytes, SHA-256
  `bd3827a06fcb2822547dca8a64c58747312730db6b679a63f4214cf3bd69888e`.

The entire harness took 498.9 seconds, not a hardware/boot benchmark. The retained
ISO remains d03ad84; the new code used a separately hashed package/payload.
Both source/package/actual Debian GUI CI runs38993270411/38993274876 and backend
38993274938 passed. New project-storage source is later and remains unwired;
its storage tests do not establish a persistent desktop workflow.

## Filtered preparation — corrected installed gate passed

The [corrected filtered-input gate at905bb01](https://github.com/thebigman1244/invariant-os/actions/runs/38992405566)
passed all16 installation checks, **68 actual runtime cases without skips**,
all18 native Wayland desktop checks and clean shutdown. The actual555-package
signed-APT runtime completed both original Editor edit/save/PTY-run workflows,
C and Git. The private preparation device fix and journal/font/icon/channel
probes passed, including host positive controls. The private compositor context
and kernel limits were checked before approval; the app scope was empty afterward.

The separately installed source package SHA-256 is
`4fe79c3f7deb5aecdf9544baac745e014014c9dedc02aff7ee4468aac7404def`;
the read-only payload manifest SHA-256 is
`9fd50556bdd2d9da907c8735e7ae9769c09d3508d1e7ea07d0e9c61e874c55e1`.
Both actual private-app PNGs were checksum-verified and visually reviewed:

- Terminal:73,866 bytes, SHA-256
  `1da86b2820aae7f848b17fd8a0fe5bd8ce987f7db76f3536c121e269ef76a272`.
- Editor:18,132 bytes, SHA-256
  `f43c84fc40690ce700b7333a2e4a4922cf30e14a4a8dac6fcfc5302bb115a91b`.

The full harness took520 seconds, not a hardware or boot-performance measure.
The retained ISO remains d03ad84. This pass predates the newer ivc0.3 static
position-independent emitter; its own installed acceptance is still required.
Local compiler checks passed19 native cases, including repeated actual code/data
mapping tests for both languages. Full local source checks passed449 cases with26
expected environment skips. Both strict source/package and actual Debian GUI
CI runs38993060631/38993064128 passed atad3ca45. A prior c0aa3f5 PR run failed
the PTY Ctrl+C readiness test;150 local repetitions did not reproduce it.
The strengthened test waits for the foreground program's signal-ready marker
and pins its process before verifying Ctrl+C;200 repetitions and all9 PTY cases
passed. The original failure remains recorded, without claiming its cause proved.

## Filtered preparation — first installed gate rejected

The [first filtered-input gate at5702107](https://github.com/thebigman1244/invariant-os/actions/runs/38991536595)
passed all16 installation checks, built the signed-APT555-package runtime and
ran all67 runtime cases without skips. It failed one managed programming case:
the inherited device mount refused `/dev/null`. The app-side journal/font/icon
checks completed first and passed. All eight preparation cases passed. Native
acceptance also failed; no successful app captures are claimed. The disposable
system shut down cleanly; the complete failed report and provenance remain on E:.

The source package SHA-256 is
`7f8ca72f9cc774cbab86a6a5ed604c7db5d78a611498edc81e6088066edb9ca9`;
the payload manifest SHA-256 is
`4dc685bf6cd02b7820429e43b10027f2dcca599b7944147a0f7e5fabfb379c89`.
The entire harness took420.1 seconds. A real local nested-namespace reproduction
confirmed that a plain root bind made device mounts `nodev` despite correct
0666 character-node permissions. The correction creates bubblewrap's minimal
private `/dev`, verifies actual opens of the expected pseudo-devices before
approval, and repeats those opens inside the app. A ninth real preparation
case reproduces and rejects the old mount. Full corrected installed acceptance
remains pending; the earlier Editor pass does not establish this new policy.

## Managed programming runtime and editor — installed gate passed

The [expanded installed gate at b09a1e0](https://github.com/thebigman1244/invariant-os/actions/runs/38987846598)
passed all 16 installation checks, **59 runtime cases without skips**, all 17
native Wayland desktop checks and clean shutdown. This includes actual private
Editor windows, project-menu editing, Save and PTY Run for both original
languages, plus the existing C/Git workflow. The real runtime built and
registered after scratch-copy cleanup. Kernel limits and the owned private
Wayland context were verified before release; the scope was empty after exit.

The separately installed source package SHA-256 is
`224627bd0f021912cfc949dc836159d7c90123c4a62a383f4d8ac0fde4578bf7`;
the credential-free payload manifest is
`df235830d66fce110c520e78e62751db8ea1025479febfa479392cecfe843f8e`.
Both actual private-app PNGs were checksum-verified and visually reviewed:

- Editor: 18,764 bytes, SHA-256
  `2bfbc915e2f11e29f98077fa7d2f5c2e70cebdeb76070b265947b51daebb59c6`.
- Terminal: 63,470 bytes, SHA-256
  `5f591ec3aa099bbd2851cfa279544869dcb740c928db8376da9070fe79650f5e`.

The full harness took 503.5 seconds, not a boot/performance benchmark. The
retained alpha5 ISO remains d03ad84; this gate installs a separately hashed
source update. Source-only inventory tooling at182b812 passed both strict
source/package and actual Debian GUI CI runs38988963085/38988969740.

Source `8648cee` adds root-managed signed-APT Debian runtime generations,
atomic registration, stale package/tool invalidation, a restricted Flatpak
search and environment, fresh preparatory home, and a guarded native Wayland
Terminal path. The VM gate now installs a separately hashed current source
package, builds the runtime and requires three additional managed cases plus
native Wayland programming execution. These changes are not retroactively part
of the alpha5 ISO.

The [installed gate at 8c2581f](https://github.com/thebigman1244/invariant-os/actions/runs/38986419492)
passed all 16 installation checks, **59 runtime cases without skips**, all 16
native Wayland desktop checks and clean shutdown. The actual managed runtime
contains 555 signed-APT packages. Its Terminal completed both original language
projects, C compilation/execution and Git initialization, with a verified
private Wayland security context, 1 GiB memory limit, no swap, 64 tasks, CPU 200%
and group OOM kill enabled. Its scope was empty after exit. The full test harness
took 481.6 seconds; this is not a boot-performance measurement.

The source package SHA-256 is
`8760d1a1562a413d78e8682a328dacc4822416194547491642cd630b5e812967`;
the payload manifest is
`693eaaffd8b17da81b24a6d6689663da3b0cb3df209cae7387303bbdab30dc96`.
The 66,766-byte actual private-app PNG was checksum-verified and reviewed:
`6370c3ef75119f52d1fe3b82063e38f17b095840da75f6f82dddf2fa55863b66`.
This gate predates the built-in editor and scratch-build cleanup.

The expanded source adds actual editor/project-menu edit, save and PTY run
checks for both languages, with a separate private editor PNG. It removes only
verified new scratch build trees, preserving installed/old generations and
refusing symlinks or remaining mounts. Local source checks ran 424 cases with
27 environment skips; 14 root registration/cleanup fixtures passed separately.
The local editor/Terminal workflow passed and its rendered windows were reviewed.
[The expanded installed gate at 6e3f695](https://github.com/thebigman1244/invariant-os/actions/runs/38987459986)
failed overall: 58/59 runtime cases passed without skips, with the actual
managed editor Save traversal exposing the same Qt menu issue below. Runtime
construction/registration, all installation checks and shutdown passed; native
capture reported an exited peer. Its report remains retained. Debian GUI CI
at d4bc0cf failed because the new programming check's
Git dependency was absent from the container; 6e3f695 supplies it and retains
the failed logs. Installed runtime packages already include Git.
The next Debian check reached the real editor and exposed a PySide menu
lifetime issue during Save-action traversal. The source now retains its menu
wrappers and Save action explicitly; it also reports invalid editor files
without losing the shell. The latest local run passed 425 cases with 27
environment skips. The corrected Debian GUI and expanded installed acceptance
passed as recorded above.

The corrected editor source at b09a1e0 passed both strict source/package and
actual Debian GUI CI runs38987810463/38987816737. A version-matched local
PySide6.8.2.1 reproduction caught the old chained-menu failure; the persistent
Save action, both real editor/programming workflows and all 15 editor tests
passed. The latest full local run with those Qt bindings and the new inventory
checks ran 432 cases with 27 environment skips. All seven inventory checks,
including the pinned official SPDX schema, passed. The successful gate's
555-package build-root inventory was exported and schema-validated; see
[its scope and limits](RUNTIME-INVENTORY.md). Its SHA-256 is
`f7672a7df1172202a5ca33088f2ea4575d025a361cb704962e0a97b4c7627961`.

The successful installed gate also recorded 25 warm console-start samples
after a separate first sample. These measure `/usr/bin/true` in that KVM guest,
including the console boundary's setup/cleanup, rather than a desktop app:

| Console launch | First (ms) | Warm median (ms) | Warm p95 (ms) |
| --- | ---: | ---: | ---: |
| Plain | 1.488 | 0.766 | 1.212 |
| Isolated | 91.319 | 94.530 | 126.102 |

Native/isolated GUI cold/warm latency, build throughput, peak memory, aggregate
limits and interactive responsiveness still need representative measurements.

The [first expanded gate](https://github.com/thebigman1244/invariant-os/actions/runs/38981814612)
**failed overall**, with 58 of 59 runtime cases passing and no skips. All 16
installation checks and clean shutdown passed. The actual clean signed-APT
runtime built successfully (1,293,677,207 content bytes exported; mmdebstrap
reported 104.1688 seconds). The guarded managed Terminal completed both native
language project workflows, C compilation/execution and Git initialization
through its real offscreen Qt/PTY window, with verified kernel budgets and an
empty scope afterward. Its provenance test failed because it expected
`qt6-wayland` without Debian's `:amd64` suffix; the package was present.

The native Wayland stage refused execution: it expected the general compositor
socket's inode, but Flatpak creates a private per-instance security-context
listener. Source `67aedeb` now requires that listener's actual read-only mount,
private host path, kernel creator credentials and live pidfd to match the owned
Flatpak process, with the expected namespace alias. It does not fall back to
the general display. Seven real Unix-listener tests passed, including transfer
to another process, wrong/dead creators, permissions/symlinks and descriptor
cleanup. The full local pass ran 404 cases with 24 environment skips.
[The next 59-case/native Wayland gate](https://github.com/thebigman1244/invariant-os/actions/runs/38983787923)
failed during a package HTTPS connection reset before runtime registration;
bounded APT transport retries were added without disabling signature/expiry
verification. The following run38984576364 built the runtime and passed all
three managed cases, but failed a memory teardown assertion and refused
Flatpak's normal 0755 socket mode. The check now requires owner-only socket
write permission, while retaining kernel identity/context/mount checks. Eight
actual listener tests passed. The original memory assertion remains intact,
with process-state diagnostics; 100 local repetitions and the successful
installed gate above passed. All failed reports remain retained.

Eleven root-owned registration fixtures passed locally, including failed
refresh preservation and invalid builder output. The ordinary-user whitelist
test passed, as did the actual Qt/PTY private programming check for both
languages, C and Git. The full local source run passed 397 cases with 24
environment-dependent skips; root cases ran separately. Strict source/package
and Debian GUI CI remain separate requirements.

All 13 Center pages were reviewed at 760×480 with no outer horizontal overflow.
Source `39ddf78` gives System a readable device summary and an optional diagnostic
report, and shortens clipped table headings while retaining explanatory tooltips.
Actual report show/hide, refresh and copy actions passed; copying preserves the
displayed snapshot while background readings continue. Strict source/package/
Debian GUI checks at `8648cee`, `0b7a227` and `39ddf78` passed.

This broader local pass also exposed short reads of long `/proc` mount tables:
a single read could omit late host mounts. The source now reads bounded records
through EOF and checks against the actual complete kernel table. The actual
copied-host-table regression caught the issue on WSL's longer mount list; the
new managed VM gate includes the corrected reader. No default desktop-wide
confinement or publication readiness is claimed.

## Earlier alpha5 guard/profile stages

The pending references in this historical section describe those source stages;
the completed 56-case result and newer pending managed gate above supersede them.

Alpha5 introduces the production fixed-path guard identity API and shares its
ELF validator with the native helper builder. Fifteen real local cases passed:
five ordinary-user native peer cases using real root-owned RAM fixtures, and
ten root-owned disposable file-store cases. They reject a same-hash helper
copy, writable paths, symlinks, malformed/mismatched manifests, in-place changes
and atomic replacement, file capabilities, and check descriptor cleanup. A real test exposed
same-size rewrites with unchanged timestamps, so final checks re-hash content.

The installed-package check now imports the actual installed verifier. Debian
GUI CI runs the store cases and ordinary-user peer cases against its installed
guard. The real Flatpak fixture no longer embeds an app-supplied guard: it must
use and pin the OS-owned helper and its verified scope. The Flatpak cases now
require the installed global OOM policy without a temporary app-specific
drop-in. The guest runtime gate
requires all five installed guard-identity cases without skips. These current
source/image gates are pending; retained alpha4 evidence below does not prove
the new combination. Full runtime/profile authorization and default desktop
launch integration remain open.

The subsequent `instance_profile` source adds full checks for the first offline
profile and four real Flatpak refusal cases: host network, extra home access,
raw session bus and an unapproved app commit. A sixth ordinary-user guard test
proved that the genuine OS helper outside a sandbox is refused by this profile.
The real Flatpak release/refusal cases are pending on the new alpha5 image;
source/package checks alone do not establish those permissions. This verifier
does not replace trusted runtime preflight or a useful default GUI workflow.

The full local pass with this verifier ran 384 cases successfully, with ten
root-only store methods and the unavailable Flatpak class skipped. All six
ordinary-user guard cases ran against actual root-owned RAM fixtures; the ten
store cases passed separately as root. Current Flatpak guest coverage is
expected to total 55 runtime cases and must run without skips. The alpha5 ISO
being built remains source `d03ad84`; the subsequent profile verifier is tested
as a separate read-only source payload, not retroactively included in that ISO.

The first [55-case alpha5 installed run](https://github.com/thebigman1244/invariant-os/actions/runs/38976335599)
at `83e7d15` **failed overall**. All 16 installation checks, native Wayland GUI
and clean shutdown passed; 48 runtime cases passed and seven failed before the
new profile checks could start. The disposable login's group-writable umask
created a launch socket that the verifier correctly refused. No profile
approval was sent. Socket creation now enforces mode 0600 before listening,
keeps its descriptor private and only unlinks its own socket inode. A real
child-process regression with umask 0002 passed locally. The next installed
gate has 56 cases, including that regression; the failed evidence is retained.

The [56-case guest](https://github.com/thebigman1244/invariant-os/actions/runs/38977741311)
at `1bc414d` passed 54 cases without skips, including all four deliberately
unsafe profile requests. The overall gate failed two valid-launch cases on a
presence-only check for `/tmp/.X11-unix`. Actual OS guard inode/hash matching,
read-only deployments/helper/socket mounts, privilege/namespace checks and
private writable directories all completed before that check. No approval was
sent. The revised rule requires any allowed empty directory to be on the
instance's private filesystem, differ from the host directory and contain no
entries; a host bind, symlink, populated directory or foreign filesystem is
refused. Four actual filesystem regressions passed locally. The source also
requires private home/tmp/runtime filesystems to differ from the host devices.

## Source milestone: 0.5.0-alpha4 in progress

Alpha4 makes the normal live entry native Wayland. Both GRUB and Syslinux offer
an explicit X11 compatibility entry and a separate X11 fail-safe entry. The
live-only runtime configuration rejects unknown/duplicate session choices.
Readiness now requires the requested compositor, active logind session, actual
display socket and completion of the startup splash. The terminal test requires
the selected native Qt backend. A post-build gate inspects the actual generated
menus, live identities and kernel/initrd paths before image delivery.
The resulting alpha4 ISO passed independent BIOS/UEFI gates for both the default
and compatibility entries, as recorded below.

The private alpha4 ISO is now built at `80fa531`, 2,779,578,368 bytes, SHA-256
`b8a7ee2e1a0564b09a3f626143bfd4aeee6c6b90219a04080a33ead832533207`.
Its multipart files and complete image were verified on E:. The generated GRUB
and Syslinux menus passed their actual-payload gate. The first native Wayland
and X11 firmware runs both **failed overall**: all reported desktop checks
were true, but the serial stream damaged the `passed` field (`ppassed` or
`passeed`). The actual packaged verifier uses the correct field. The UEFI
Wayland framebuffer was visually reviewed and shows a fully rendered Center.
This is not a substitute for the failed complete boot/terminal gate.

The revised harness retrieves the root-owned stored report in small chunks,
with a fresh request nonce and complete SHA-256 verification. It requires all
six desktop checks and both native examples before the actual Qt terminal
exercise. Damaged/missing chunks and incomplete checks are refused. Reruns
[Wayland](https://github.com/thebigman1244/invariant-os/actions/runs/38963220889),
[X11](https://github.com/thebigman1244/invariant-os/actions/runs/38963224628) and
[fresh installation/security/native desktop](https://github.com/thebigman1244/invariant-os/actions/runs/38963227892)
ran at harness `d1e0530`. Both firmware paths passed for Wayland and X11,
including verified stored readiness, native-language execution, exposed native
Qt terminals and captured output. The installation passed all 16 disk checks,
native Wayland GUI and clean shutdown, but its overall security gate failed an
incorrect host positive-control object path. The failure remains retained.

The corrected controller run at `d079b72` passed the guarded real Flatpak
release and five of six controller cases. Its overall gate failed because a
memory test expected SIGKILL from the launcher, whereas systemd 257 returned
SIGTERM. The corrected test requires an increase in the actual hierarchical
kernel `oom_group_kill` event counter and an empty instance scope.

The [45-case installed guest run](https://github.com/thebigman1244/invariant-os/actions/runs/38967453058)
at `f9b31bc` **passed overall**, with no skipped runtime cases: 24 console,
nine native guard, six real Flatpak and six post-Flatpak scope-controller cases.
All 16 installed checks, all 15 native Wayland desktop checks, both isolated
language examples and clean shutdown passed. The exact source manifest is
`68d76d3e8d3c441dc9958816c9793bbc595d0451ec35554d55227081f5ff5b0e`.
The source payload is read-only and hash-verified; the ISO remains `80fa531`.
The source-only controller and output capture changes are not retroactively
part of that image. The Flatpak fixture uses its own temporary app-specific
creation-time OOM drop-in and its own guard; production authorization/default
launch integration remain open.

The actual blocked Flatpak scope moved from unbounded memory/swap, 3,359 tasks
and no CPU controller file to 128 MiB memory, zero swap, 32 tasks and a 100% CPU
quota. Whole-group OOM was already enabled by the fixture's creation-time
policy. Host bus positive controls worked; the sandbox could not connect to
the host service sockets. The listener closed before approval, the executed
probe inherited no control socket and the scope emptied afterward.

Terminal source now bounds incomplete controls, combining-mark cells, saved
cursors and pending input/device replies. Nine real pyte cases and nine
Qt/PTY workflow cases passed locally, including byte-split UTF-8/control
compatibility, final-output draining and a flooding tab that yields to GUI timers. These changes
postdate both the retained ISO and the 45-case guest run; strict Debian package
and GUI validation is separate. This is not a complete terminal compatibility
or GUI performance certification.

The subsequent complete local source pass ran 366 cases successfully, with the
unavailable real Flatpak suite skipped once. It included all nine actual Qt
cases. ShellCheck, desktop-file-validate and Node were unavailable locally;
the strict CI jobs provide their separate checks. The desktop package was built
on E: and its root-owned terminal module and scope-policy payload inspected.
The console OOM regression now also uses a unique private parent slice's actual
kernel event counter and empty-group check instead of assuming one signal code.

At source `3d4f737`, [strict source/package/GUI CI](https://github.com/thebigman1244/invariant-os/actions/runs/38970476533)
passed, including the nine terminal parser and nine Qt workflow cases. A later
native-guard packaging change passed 367 local cases with one unavailable
Flatpak suite skipped. Its real Debian archive test verifies `amd64` metadata,
root-owned modes, all packaged helper/module files, the exact guard SHA-256
and ELF protections. The OS-owned guard and manifest are independent of app
deployments. An actual installed-path check is added to the disposable Debian
GUI job; full parent attestation and default app integration remain open.

[Native package CI at `20dc1bf`](https://github.com/thebigman1244/invariant-os/actions/runs/38970923331)
passed strict source/package checks and the real Debian GUI/install checks.
The installed independent guard was root-owned, ordinary 0755, without file
capabilities, interpreter, executable stack or writable/executable segments.
Its installed manifest matched the actual 13,688-byte PIE's SHA-256
`14eef8f0bf6ff75113422e3d6a0ff2fa537a4ca15860f4607007f17390c44995`.
This is that Debian build's helper hash, not the whole local package hash.

A further terminal review caught a real pyte crash when cursor reporting was
requested in origin mode without explicit scrolling margins. The terminal now
reports the correct full-screen-relative position; a real regression also
checks explicit margins. All ten parser cases passed locally after this fix.

The [updated-terminal installed guest](https://github.com/thebigman1244/invariant-os/actions/runs/38970486455)
at `3d4f737` also **passed overall**: all 16 installed checks, all 45 runtime
cases without skips, all 15 native Wayland desktop checks and clean shutdown.
Both isolated language examples were visible in the actual Terminal capture,
which was reviewed. The source manifest is
`cd65ea00eee536017c2fbe8d0b11de192b20bef4ef870deb97e6999f6f347936`.
This again tests read-only source on the exact retained alpha4 image; later
native-guard packaging and origin-mode changes have their separate checks.

The [busy-host regression run](https://github.com/thebigman1244/invariant-os/actions/runs/38957524104)
at source `eb5a6c3` passed 23 console cases plus six native entry-guard cases,
with no skips, all 16 installed checks and clean shutdown. It uses the saved
alpha3 ISO and read-only verified source (`e74c6bee13d1170849dda0fcaf13d13b8244e3c3ed3475fab5f2f42a6593fb1a`).
The fix removes a per-user process cap that prevented namespace startup when
other host applications had many threads. The verified per-instance task cap
remains mandatory. The fix is in source and needs the alpha4 image; it is not
retroactively present in the alpha3 package. Warm console starts measured
77.8 ms median / 121.3 ms p95 versus 0.75 ms plain; no GUI performance claim.

## Retained image: 0.5.0-alpha3

### Real Flatpak launch prerequisites

The [first local-bundle guest run](https://github.com/thebigman1244/invariant-os/actions/runs/38960026620)
at `e4ea7bc` ran 32 cases without skips and shut down cleanly. All 29 existing
console/entry-guard cases passed. The disposable Flatpak fixture proved fresh
writable home/tmp across launches, dropped capabilities, NoNewPrivs and seccomp.
Its actual reports showed denial of the dummy host-home file, host runtime
socket and loopback listener, despite deliberately broad bundle defaults.

The overall gate **failed** one incorrect assertion that the bus-address
environment variable must be absent. The actual instance has a filtered bus
proxy; an address alone cannot establish its permissions. The strengthened
gate adds real host positive controls and direct attempts to reach host systemd
and Flatpak host-command services through that proxy. It also tests the native
guard inside Flatpak: authenticate its kernel peer/pidfd, inspect its exact
executable, metadata/namespaces/cgroup, and deny execution afterward. These
stronger cases are pending and do not establish a shipped desktop policy.

This fixture builds only a small static probe plus a test bus client and its
Debian libraries, installs into a temporary private Flatpak installation, and
uses no external app repository. It is not the maintained GUI runtime still
required by the product. The guard controller and default desktop launch
integration remain unfinished.

The [expanded 34-case guest](https://github.com/thebigman1244/invariant-os/actions/runs/38961226808)
again passed the original 29 cases, storage freshness, real host positive
controls and blocked file/socket/network access. Its overall result failed:
the bus check required a protocol denial although this profile has no mounted
bus socket, and inspection encountered a missing `cpu.max` before any broker
configured CPU limits. Guard authentication, exact executable and instance
metadata inspection succeeded before that resource-file read. The revised
probe records missing/unbounded defaults explicitly and still denies exec;
it does not treat those defaults as enforced budgets. The launcher must apply
and verify the actual instance's limits before approval.

The new `launch_peer.py` primitive validates message boundaries and nonce,
local kernel credentials and a kernel-provided pidfd for that exact process.
Nine actual native tests passed locally, including process-exit detection,
wrong-token refusal, and rejection of oversized messages/ancillary descriptors
without leaks. It authenticates a channel only: executable/permissions/budget
policy and production app launching still need implementation. It is not yet
included in the desktop package. The latest local full source run passed 346
cases, with six Qt cases and the unavailable Flatpak class skipped; the extra
chunk-integrity case then passed in the 16-case boot-harness suite. Strict
Debian GUI and current-image gates remain separate.

The first security boundary adds `invariant sandbox`, `ivc run --isolated` and
Terminal's Run isolated action. Local native tests exercise actual namespaces,
host-file/network denial, dropped capabilities, NoNewPrivs, seccomp and alternate
ABI rejection, sealed executable snapshots, private per-instance storage,
resource limits, closed descriptors and timeout descendant cleanup. Enforcement
failure does not fall back to an ordinary host process. This is console-program
isolation; desktop-wide confinement remains open. The new aggregate cgroup
implementation verifies memory/task/CPU limits in the kernel before execution.
Source/package/GUI CI at `e62364f` passed 320 cases (six Qt cases skipped in the
source pass and separately passed with real Qt). The 22 boundary cases include combined child
memory exhaustion, task exhaustion, refusal of unbudgeted scopes, preserved app
exit codes and synchronous descendant cleanup. A later terminal regression
check covers a project folder disappearing before a tab opens.

Center Home now prioritizes Terminal, Code editor and Files with compact system
information. New profiles show the welcome once by default; explicit saved
login preferences are preserved. The actual Qt home render was inspected.
Maintained AppArmor/Flatpak/firewall/update/VPN backends are selected for the next
image, with a dedicated dependency-resolution job. Their installation is not
treated as proof of an active policy or a leak-free VPN.

The complete [release requirements](RELEASE-READINESS.md) and root
[security model](../SECURITY.md) preserve the unfinished scope. A private alpha3
ISO is now built at `127d4e5`, size 2,779,578,368 bytes, SHA-256
`0b71dd17ab7fbb5e2ca3a11e1ca30b5a189a9aad7f0a75a5a159cc1a88013649`.
Both parts and the assembled ISO were verified on E:. Its Flatpak and libflatpak0
are `1.16.6-1~deb13u3`; Bubblewrap is `0.12.0-1~deb13u1`.

The first [alpha3 install/desktop run](https://github.com/thebigman1244/invariant-os/actions/runs/38951301588)
passed all 16 installed checks and 22 console-boundary cases, but failed its
login-state query. Repeating `--property` fixes that loginctl API usage. A later
green API run still captured KDE's startup splash: exposed Qt windows alone
were insufficient visual evidence. The corrected gate waits for `ksplashqml`
to exit and requires 15% painted pixels, rejecting the actual retained splash.

The [stronger installed-desktop run](https://github.com/thebigman1244/invariant-os/actions/runs/38955127594)
at harness `b856d61` then passed all 16 installed checks, 22 console-boundary
checks, six native guard tests with no skips, native Wayland login, file-chooser
portal availability, visible Center/Terminal, both isolated languages and clean
shutdown. The actual 1280x800 framebuffer was inspected: it shows Center,
Terminal with both language outputs, the wallpaper and panel. The splash wait
was 7.409 seconds. The separate [BIOS/UEFI live run](https://github.com/thebigman1244/invariant-os/actions/runs/38955124048)
passed both paths on this exact image, using its existing X11 session. Both
terminal captures and the UEFI Center frame were visually reviewed. Physical
hardware and desktop-wide app confinement remain untested.

The native entry guard is a separate prototype, tested from read-only source in
the guest. It is not included in the alpha3 image or wired into app launching.
The image's console sandbox still uses the verified existing scope bootstrap.
Source CI at `b856d61` is green with the six native guard cases and the stronger
framebuffer regression. The complete source collection now has 334 cases;
Qt/PTY cases run separately in Debian's GUI job.

The first [Debian 13 guest security gate](https://github.com/thebigman1244/invariant-os/actions/runs/38941973518)
passed on source `f98b85c`, kernel `6.12.113+deb13-amd64`, Bubblewrap 0.12.0:
all 15 security tests ran without skips, all 16 installed-system checks passed,
and the VM powered off cleanly. The baseline is still the saved alpha1 ISO,
with current test/source modules mounted read-only and their hashes verified.
AppArmor was enabled with 3 enforce, 44 complain and 76 unconfined profiles;
this does not establish desktop-wide AppArmor coverage. The original Ubuntu
runner denied loopback setup, and automatic read-only jobs could not access a
private draft image. The required target-system test therefore uses the
maintainer-only image workflow, with no change to host AppArmor policy.

The expanded [16-case guest run](https://github.com/thebigman1244/invariant-os/actions/runs/38943874597),
source `15cb569`, passed the new read-only runtime-directory checks but failed
timeout descendant cleanup: one process still held the instance's PID namespace
when the API returned. The VM itself powered off cleanly. This regression stays
a release blocker; the 15-case pass above is not substituted for the failed
expanded gate. The [20-case scope rerun](https://github.com/thebigman1244/invariant-os/actions/runs/38946710080)
at `2007e80` then passed with no skips, all 16 installed-system checks and clean
shutdown. It verified combined memory/task exhaustion and synchronous cleanup.
The source manifest SHA-256 was `7137103e9a7c9c709ec0240ea77f61aa8aca0a270c5183cf2f49e5b0fe1daa3c`.
The [22-case rerun](https://github.com/thebigman1244/invariant-os/actions/runs/38947847587)
at `fd968bc` passed all 22 without skips, all 16 installed checks and clean
shutdown. It includes the additional refusal and exit-code cases. Its source
manifest SHA-256 was `00add1349d56f8704ea089fbbbefc5b31dfdcb06d7247e21b2f5e0730c51f384`.

The 20-case guest's 25 warm `/usr/bin/true` samples measured 104.2 ms isolated
median / 121.5 ms p95, versus 1.0 ms plain median. The bootstrap was on the
read-only source mount; this is not a packaged desktop-app benchmark. Performance
acceptance remains open.

The latest 22-case run measured 106.9 ms isolated warm median / 121.6 ms p95,
versus 1.0 ms plain median, under the same console-only conditions.

Center now reads local Software, cached Updates, Flatpak and Startup lists on
first entry, without a repository refresh or installation. Subsequent visits
keep the result until refreshed. Real Qt checks verify the first read and
avoid starting duplicate metadata jobs on revisit.

A 25-run WSL warm-start sample for `/usr/bin/true` with aggregate scopes measured
118.1 ms median and 133.7 ms p95, versus 0.7 ms median without isolation. This
replaces the earlier 7.8 ms result which had no aggregate scope. WSL reads the
bootstrap from the E: mounted checkout; Debian console samples are recorded above.
These are console startup samples, not desktop application performance evidence.

## Source milestone: 0.5.0-alpha2

Alpha2 adds `ivc new`, strict declarative `invariant.toml` projects, parent-folder
discovery, default project build outputs and retained native project execution
for both languages. Invariant Terminal adds Open project, Edit source in Kate,
and independent Check/Build/Run tabs. Font metrics now follow the widget's paint
device and update the PTY grid when the font changes; a fixed-pitch font fallback
and DejaVu core font dependency avoid relying on a missing named font.

Local checks passed 286 non-GUI tests and five real Qt/PTY workflow tests on
Linux x86-64 through WSL. Both new project templates compiled and ran as native
ELFs. The GUI tests cover menu actions, both languages, retained error output,
previous binary preservation, editor argument handling, failed project selection
and font/grid resizing. The Debian package builds; CI also installs it in a
disposable Debian 13 container and exercises the installed commands. The
rendered project terminal was captured and visually reviewed on E:.

These changes are a source/package milestone. The alpha2 ISO has not been built
or boot-tested, and the retained Pi VM has not been upgraded. The user reported
that the Pi desktop was too laggy for regular use, so development now uses E:,
Windows/WSL and x86-64 CI. The following image evidence remains specific to alpha1.

## Earlier candidate: 0.5.0-alpha1

Private draft: `candidate-0.5.0-alpha1-e9f98e2-38919999602-1`.
Image source: `e9f98e2a50f9ca989601439b01c22015c4872f30`.
Image: `invariant-os-0.5.0-alpha1-amd64.iso`, 2,774,138,880 bytes.
Parts and the whole reconstructed ISO were SHA-256 verified on E:.

```text
SHA256 31b8605d49b9408d28d63934c6a05e9519ee7527491d0f85141b3e0170aca2af
```

The build passed its generated-image gate for the mirror installer component.
[BIOS and UEFI live tests](https://github.com/thebigman1244/invariant-os/actions/runs/38921810260)
both passed: ordinary live user, Plasma X11, native programs in both languages
and an exposed Invariant Terminal running both examples. No disks or network
adapters were attached to those live-boot VMs. The UEFI terminal capture was
visually reviewed and contains both greetings and `42`. The early BIOS desktop
frame shows the panel over a black background; full initial desktop painting
is not established by that frame.

The [complete fresh installation test](https://github.com/thebigman1244/invariant-os/actions/runs/38930930427)
completed installation and booted the new UEFI/GPT disk without the ISO. All 16
installed-system checks passed without an APT repair. The enabled network
suites were `trixie`, `trixie-security` and `trixie-updates`; the recorded signed
APT refresh fetched their InRelease indexes successfully. Both install and
disk boot used KVM. The guest then powered off cleanly and QEMU exited
successfully. The final report records `passed=true`, `clean_shutdown=true`
and 279.0 seconds for installation, disk boot, verification and shutdown.

The earlier run `38919999602` hit its former 40-minute TCG limit during final
initramfs generation. Run `38927638680` completed installation but lost KVM
device access before the disk boot. Harness `208e9ca` installs a job-local udev
rule on the disposable cloud runner and rechecks acceleration before each VM.
Run `38929047763` passed the 16 installed checks but timed out during shutdown.
Harness `b09b6c5` drains serial output during shutdown to avoid blocking QEMU's
socket backend and retain the complete shutdown log; the final run above
passed with that fix. [Strict source, package and Debian 13 GUI CI](https://github.com/thebigman1244/invariant-os/actions/runs/38930938520)
passed with 273 Python tests, including serial backpressure, failed shutdown
and changed KVM access.

## Desktop preview on the Pi

Source `788fdc5f5016a6290e61912bf84d985cb5d9c947` corrects Center's installed-session
storage guidance, software/startup/notes notices and developer-tools header.
It also uses the packaged SVG's full URL for the Plasma launcher icon.
[Strict source, package and Debian 13 GUI CI](https://github.com/thebigman1244/invariant-os/actions/runs/38923535484)
passed with 270 Python tests. A local real-Qt check constructed Center in both
live and normal boot modes and verified the matching notices.

The preview package was built on E:, transferred with a scoped read-only asset
URL, hash-checked and installed in the existing Pi guest. Its SHA-256 is:

```text
44aa3574b4a527267a88b74c01090f92ce912fa2f3d98818261c4312de9f6872
```

The actual remote Center shows `SYSTEM STORAGE` and the updated header.
Both native examples ran through the browser keyboard in Invariant Terminal.
Restarting the host Connect service preserved the QEMU PID and guest session;
reconnecting showed the same programs and their output. The full Connect,
Wayland and local SPICE viewer setup is described in
[operating instructions](INSTALLATION.md#operating-the-provisioned-pi-test-vm).

The guest's base installation still comes from the earlier `36add91` ISO,
with its documented APT repair. The separate `788fdc5` desktop package is not
included in the new `e9f98e2` ISO. Guest package provenance is saved in
`~/invariant-desktop-preview-788fdc5.json`.

The Pi guest was subsequently powered off cleanly. Its QCOW2 disk and UEFI
variables were copied to `~/invariant-os-vm/backups/desktop-788fdc5-20261016`,
with source/copy SHA-256 equality verified before restart. The saved disk is
6,595,608,576 bytes, hash
`a2eaf3280582556ae58e56f2d30f5ee29b6ebe9623ee367e7dc89cc14fe48848`.
After a cold start, normal serial login succeeded and all four starter-project
source/binary hashes matched. Both saved native binaries ran successfully.
The remembered X11 session and disabled compositing persisted. The guest
wallpaper also rendered after graphical password login with the activity-service
ordering in place; no manual shell restart was used for that cold start.
Kate visibly opened `main.iv` and Invariant Terminal opened the project
directory after this restart. A later KScreen startup timeout was corrected
with a per-user 180-second limit; no failed user units remained after its
restart. That extra override was applied after the independent backup.

## Previous candidate and Pi installation base

Private draft: `candidate-0.5.0-alpha1-36add91-38831496234-1`.
Image: `invariant-os-0.5.0-alpha1-amd64.iso`, 2,774,138,880 bytes.
Both downloaded parts and the complete reconstruction were hash-verified on E:.

```text
SHA256 1547c9b67107ee0b7071d7083b21d36c4e1eb4155cd139a40258861d14bceb8f
```

| Check | Result | Evidence |
| --- | --- | --- |
| Source validation and 270 Python tests | Passed | [Source CI](https://github.com/thebigman1244/invariant-os/actions/runs/38862642067) |
| Debian 13 package and Center/launcher/terminal Qt smoke tests | Passed | Same source CI run |
| Mirror setup against actual Debian 13 live-build data | Passed in disposable container | Same source CI run |
| ISO build, checksums and private draft delivery | Passed | [Image run](https://github.com/thebigman1244/invariant-os/actions/runs/38831496234) |
| BIOS live boot, X11, native examples and framebuffer | Passed | Image run |
| UEFI live boot, X11, native examples and framebuffer | Passed | Image run |
| Exposed GUI terminal running both native examples, UEFI | Passed; capture visually reviewed | [Extended test](https://github.com/thebigman1244/invariant-os/actions/runs/38833999059) |
| Normal/failsafe live account and session flags | Passed generated-config inspection | GRUB and isolinux files read from the reconstructed ISO |

Per-run `boot-evidence-RUN-ATTEMPT.zip` files contain serial output, guest
session logs, JSON results, emulator logs and PPM captures. The provenance
records the image commit and harness commit separately. Captures need visual
review; nonblank pixels alone do not establish a usable desktop.

Manual review of the final image's primary UEFI session capture confirmed the
rendered Center, Invariant Field wallpaper and branded panel. The extended
terminal capture visibly shows `Hello from Invariant OS`, `42`, and
`Hello from Invariant Low` in the exposed Invariant Terminal window. That
window remains open until the host acknowledges its capture.

Capture timing still has limits under TCG: the primary BIOS session frame
caught Center during its first paint, and one later extended-session frame is
dim. Those frames are retained rather than treated as complete UI validation.
Interactive paint/idle behavior and daily-use reliability need further testing.

## Installed VM on the Pi 5

On 2026-10-16 UTC, the earlier `36add91` candidate completed the Debian live installer
on an ARM64 Pi 5 with 8 GiB RAM, using QEMU 7.2 x86-64 TCG emulation. The guest
has 3 GiB RAM, two virtual CPUs and one new 32 GiB QCOW2 disk, with OVMF UEFI,
GPT and an ext4 root. It subsequently booted without an ISO or direct kernel.
No physical disk was attached to QEMU.

The ordinary `invariant` account, password-based sudo, removal of the temporary
live account/auto-login, native examples in both languages, C compilation,
Python venv creation and the offscreen terminal Qt/PTY check passed. The
installer and first installed-disk boot shut down cleanly. The persistent VM
can be started and its serial console attached/detached through Pi Connect.
See [operating instructions](INSTALLATION.md#operating-the-provisioned-pi-test-vm).

Further inspection caught a false positive in the initial APT check:
`apt-get update` returned success with no enabled sources. The installed VM
was repaired with signed Debian main, security and updates sources and fetched
33.6 MB of indexes. A recheck with verifier `1a1da1a` passed all 16 checks,
including enabled network suites and binary indexes, with the VM left running.
The original `result-initial-abce9a8.json` is retained as evidence of the
earlier 15-check run; its APT result alone does not establish working updates.

The cause is live-build's [default exclusion of apt-mirror-setup](https://sources.debian.org/src/live-build/1:20250505%2Bdeb13u1/data/debian-cd/trixie/udeb_exclude/).
The build now includes that component, adds it to anna's load list and checks
the generated installer payload. The verifier also requires all three network
suites and binary package indexes. This earlier `36add91` ISO predates the fix;
the current `e9f98e2` candidate's automatic repository setup passed the fresh
installed-system checks described above.

An early installed greeter frame was black with a pointer. A later awakened
capture showed Breeze, the VM user and the desktop-session selector: the
30-second capture was too early under emulation. The VM's remembered session
was set to `plasmax11.desktop`, then normal password authentication succeeded
through SDDM. Session 6 is the ordinary user on seat0/tty2; the user environment
reports KDE, `XDG_SESSION_TYPE=x11` and `DISPLAY=:0`.

The installed terminal also passed its Qt/PTY smoke test on that real X11
display. Both native examples were then executed inside an exposed terminal;
the captured framebuffer contains `Hello from Invariant OS`, `42` and
`Hello from Invariant Low`. A color terminal preview and OCR of the actual
1280x800 capture were reviewed through the Pi shell.

This software-emulated VM needed two per-user adjustments. Disabling KWin
compositing removed a black desktop frame, and its `kwinrc` now has
`Compositing/Enabled=false`. KDE's shortcut service repeatedly exceeded its
5-second startup limit; a 120-second start-time override allowed it to become
active. These adjustments apply to the current VM; the ISO's hardware defaults
were not changed. Daily-use performance and 3D graphics are not certified.

Raw evidence is retained on the Pi in `~/invariant-os-vm/install-20261016-055345`
and `~/invariant-os-vm/runtime-20261016-072020`, including commands, serial logs,
firmware variables, JSON reports and captures. The image and verifier hashes
are recorded separately. The initial report SHA-256 is
`c2e35519a4b3ada57a67211f8f4e74030e1c168892791db5c9e40b5889652a72`.
The combined final `result.json` records the successful stronger recheck and
the repository repair explicitly, while retaining the initial report separately.

## What the software checks cover

- Native ELF execution for both languages, arithmetic edges, control flow,
  memory and Linux syscalls; invalid-source diagnostics and run timeout.
- Real Linux PTY output/exit, UTF-8, input, resizing, working directory,
  Ctrl+C and child-process cleanup. Local Qt integration additionally checked
  actual keyboard events, resizing and independent tab closure.
- An additional 300 generated native arithmetic expressions matched expected
  results. ELF RX/RW segments and non-executable stack were inspected.
- Debian package creation, payload ownership/modes and image hooks that execute
  both packaged native-language examples and construct the native Qt apps.
- Multipart reconstruction, damaged/missing parts, conflicting output
  preservation, filename normalization and manifest path validation.
- Serial login-prompt/control-sequence parsing and blank-frame rejection.
- VM installer disk guards, complete serial JSON record framing, explicit sudo
  authentication, x86 acceleration selection on ARM, and checked VDI restoration.
- Tests used RAM-backed POSIX temporary storage at an E: workspace mount point;
  source, dependencies and saved artifacts are on E:.

The live boot VMs use 4 GiB RAM, two virtual CPUs, software TCG emulation,
SeaBIOS or OVMF, no network adapter and no hard disks. These timings are not
measurements of the physical PC's performance. Secure Boot is not enabled.

## Regression found during real ISO testing

The first retained candidate reached the live account and ran both languages,
but visual inspection found a black frame with a pointer. The strengthened
framebuffer gate correctly rejected it. [Serial diagnostics](https://github.com/thebigman1244/invariant-os/actions/runs/38827801289)
identified an unexpected Wayland session and DRM framebuffer failures.

live-config 11 maps `startplasma-x11` to `plasma.desktop`, now the Wayland entry,
and writes the higher-priority `/etc/sddm.conf`. Invariant now disables that
component and alternate xinit setup, while its live-only runtime service selects
`plasmax11.desktop`. Both normal and failsafe entries keep the same live identity.

The intermediate image passed [both firmware paths](https://github.com/thebigman1244/invariant-os/actions/runs/38828864778).
A later test showed the branded Center and wallpaper and ran both examples in
its terminal. The final image also corrects the generated failsafe parameters.
Actions artifact storage was unavailable; private draft multipart delivery was
verified instead, with ISO retention before boot tests.

## Still outside these checks

Installed-desktop daily use, Windows/EFI preservation, cancel/recovery behavior, encryption compatibility,
Secure Boot, actual PC drivers/displays/audio/networking/suspend, system
upgrades and long-term daily use.
Failsafe parameters were inspected, but that alternate entry has not been boot-tested.
Complete the [installation matrix](INSTALLATION.md) before a physical install.
The languages and terminal remain early implementations with documented limits.

No physical disk partitions, Windows boot entries or firmware settings have
been changed. QEMU firmware variables are disposable files inside the test job.
