# Owner-authorized execution

This is the design for a planned Invariant OS security mode. The current
experimental console and desktop can run structurally valid IVX1 or IVX2 files
from disk. A development build option denies volume-based launches while
keeping cataloged embedded programs available. Installation signing identity,
owner approval, fresh launch authorization, and verified boot remain future work.
Stage A is underway. The existing launch and memory boundaries are the basis
for Stage B. An enforcing installation is still a design target.

## Security invariant and threat model

Access to executable bytes confers no authority to launch them. In an
enforcing configuration, the operating system admits only the exact
approved program and dependencies, under the current launch policy, with
capabilities granted to that instance. The same install may trust several
owners or signing devices only through explicit policy. A second install
must make its own approval decision.

Assume an attacker can provide a package, change writable disk contents,
operate an ordinary app, request a launch, replay an observed decision,
or spoof ordinary desktop UI. The design aims to reject modified or
revoked artifacts, foreign-install approvals, reused strict-mode grants,
unauthorized executable mappings, and capabilities that exceed the
instance grant. Offline rollback of policy and revocations is in scope
once the installation can rely on a protected version anchor.

Trust starts with the platform, firmware and boot policy. The bootloader,
kernel, memory manager, scheduler, drivers with privileged device access,
package verifier, execution policy state, and trusted approval path are
part of the trusted computing base. The signing device or key store and
recovery environment join that base when enabled. The compiler, assembler,
linker, and build environment affect the meaning of the bytes the owner
reviews. A compiler or owner approval can accept vulnerable or malicious
code. Disk signatures leave kernel and firmware bugs, compromised owner
credentials, hardware attacks, side channels, supply-chain compromises,
and social engineering as separate risks. QEMU evidence does not establish
hardware or hypervisor integrity.

## Execution routes in the current system

| Route | Current behavior | Enforcement boundary |
| --- | --- | --- |
| UEFI to kernel | `BOOTX64.EFI` reads `KERNEL.BIN`, checks the IVK1 header and bounds, and jumps to its entry after leaving boot services. | Verify the exact kernel and any policy-bearing boot configuration before their use. Firmware authentication of the EFI loader alone cannot establish trust in the separately loaded kernel. |
| Startup service and console `run` | Init requests optional startup `service.ivx` through syscall 15. The console uses the same syscall for interactive launches without file arguments. The kernel reads a CRC-verified snapshot from an owned handle. `tasks_prepare_volume` admits the volume class without a trusted built-in role, checks the executable header and any IVX2 data page request when permitted, then maps the same snapshot in a private address space. | Check approval and launch policy using the exact kernel-owned bytes passed to the mapper, before publishing a runnable task. CRC protects storage integrity against accidental corruption. |
| Console launch with source | Syscalls 39–41 use the volume admission gate. They transfer up to two owned read handles and one typed replacement handle. The console retains its executable handle. | Evaluate a future signed policy before admitting the task. Bind file grants to that instance independently of executable approval. |
| Desktop Open | The built-in launcher requests syscall 15 on a selected file handle. The kernel uses the same volume admission gate as console init. On success it assigns the child a display grant and a window slot. Candidates in the launcher are filenames. | Apply launch policy to the same bytes used for mapping. Bind the display grant to the admitted instance and its policy. Window focus and the label in the launcher carry no approval authority. |
| Guest-native build tools | The compiler, assembler, and linker are volume programs. They can publish executable bytes through the console's scoped file-output grant. V5 can atomically publish a complete four-page assembler output. The optional assembler can test the pathname of its already-owned include handle using syscall 44. The console can subsequently request launch through the usual volume route. | An output grant authorizes replacement of a file. Look up approval for the exact bytes at launch, even when an earlier revision used the same filename. The builder's approval must never extend to its output. Source dependencies describe build provenance. Bind executable-time dependencies separately if the loader gains them. |
| Built-in init, services, and editor | `tasks_prepare` checks the exact pointer and length for the kernel-selected catalog slot, then uses its role before allocating the task. The editor receives scoped terminal and file handles before publication. | Bind the embedded catalog and its role definitions to a verified boot chain. Keep test code scoped to development configurations. |
| Bootstrap process probes | `native_exec` and the early process smoke test use catalog checks before the separate early-process mapper. The smoke test patches a fixed field in the admitted template's private copy using a kernel-selected value. | Account for sealed image contents and generated probe variations before an enforcing build uses either early route. |
| Executable page creation | `vm_create_user` and `vm_create_user_code_pages` map private code user read/execute and map the stack and data user read/write with NX. The kernel copies the admitted bytes and zeroes unused frame contents before activation. | Bind admission to the complete image across all code pages. Keep executable pages immutable after admission, including through writable aliases and DMA. Keep data and writable memory NX. Treat any future new executable mapping as an explicit policy boundary. |

Review the [bootloader](../boot/uefi.s), [service dispatcher](../kernel/services.inc),
[console](../kernel/console.inc), [native loader](../kernel/native.inc),
[early process path](../kernel/process.inc), [task launcher](../kernel/tasks.inc), and
[user mappings](../kernel/paging.inc) when adding or changing an execution route.
The [UEFI installation media](../tools/install_media.py) runs before the
kernel and belongs to the provisioning trust chain. Its current role is to
write a prebuilt image to a marked target. Future enforcing installs must
also authenticate provisioning artifacts before enrolling owner keys or
initializing policy.

### Build and boot artifact handoff

The guest toolchain now assembles the original native executable validator
and serial routines separately, builds an archive, and links an IVK1 boot
probe. The guest packager prepares that probe for the development installer. The two catalog profiles also
include the process probe and init services produced by the guest assembler.
The release must authenticate each final image with its selected policy. The installer and the bootloader
currently rely on format and integrity checks. In an enforcing profile, the
same outputs must remain build artifacts until the system-update authority
approves the final boot artifacts.

Record the ordered input objects and their digests alongside the source,
toolchain, and final executable digests. Authenticate the final boot
artifacts after linking, UEFI wrapping, and image assembly.
The installer must verify the authorized release before writing it. The
bootloader must separately authenticate the kernel bytes it transfers
control to. Ordinary application approval keys grant authority only within
the application launch policy.

The native compiler and include-slot writer can now generate the
validator's embedded programs in the same V6 build. Record the resolved
pack alongside its compile inputs in build provenance. The authorization
decision still applies to the final boot image and its policy.

Kernel relocation records become executable addresses and catalog spans
during linking. The V6 native packager can turn the resolved privileged probe into a
sparse payload for the installer. The final kernel signature must cover the resolved image
and catalog together. A successful link exercises the format and bounds
checks. Release authorization also needs reproducible build inputs and
a verified boot chain.

Extend the guest build and cold-boot test when enforcement is available.
Have the same authorized toolchain produce two revisions from different
inputs. Verify that the installer and loader accept the approved release
and reject the other revision, including after replacement at the same
filename and after a reboot.

The current installed image and writable volume export are development
workflows. An enforcing installer must establish and persist the
installation's trust anchors before it enables policy. An enforcing updater
must preserve the last bootable authorized system until the replacement and
its policy state are ready to commit. Test interrupted installation and
update in disposable virtual firmware with an independent writable target.

V6 streamed publication grants access to an existing destination selected
by console scope. It stages file bytes in the inactive generation and
commits their replacement under the owning task. An execution request for
that file still reaches the kernel admission boundary. A future approval
record must bind to the new artifact bytes even when the destination name
and object ID survive the replacement.

## Built-in catalog and roles

Executable IDs are stable internal slots across builds. A profile that
omits a program leaves its slot empty. The kernel supplies the ID and
checks its exact embedded pointer and byte count. The catalog assigns
init, receiver, sender, or no trusted role. The scheduled-task record
tracks the image slot and assigned role. Its PID identifies the task
instance for scheduling and collection. The init role also requires
the scheduler's reserved init PID.

Role checks control entry to selected kernel services. Existing handle
ownership, terminal foreground grants, and writable-directory scopes
still govern the resources those services expose. Catalog admission binds
embedded spans and roles. Owner approval and verified boot will require
authenticated image contents and durable policy.

## Try the volume-deny build

After creating `build/sample.img` from the [README example](../../README.md#native-programming-language),
run these commands from `independent/`. The build flag applies to both startup
`service.ivx` and interactive `run`. File reads and the embedded editor are
still available, with their existing capability checks.

```sh
python3 tools/build.py --console --deny-volume-exec
python3 tools/run_qemu.py --image build/console/deny-volume-exec/invariant-os.img --volume build/sample.img
```

Enter `run app.ivx`. The kernel reports `INV launch: volume executable denied by build policy`.

## Approval, launch, and isolation

**Approval** records the installation and signing-key identity, exact executable
bytes, executable format and architecture, dependency digests, requested
capabilities and their resource scopes, and a policy version. Bind declarations
that affect memory allocation, such as the IVX2 data page count, to the
authenticated artifact and launch it within configured resource limits. A candidate
signed manifest format should use bounded, deterministic encoding with a
version and a domain identifier. The verifier must reject ambiguous or
noncanonical metadata, duplicate fields, unknown mandatory fields, and
unsupported versions. Paths and filenames can help display an artifact to the
owner. Identity comes from the authenticated contents and metadata. The loader
must verify the same immutable snapshot that it maps, including dynamic
dependencies if they are supported later. A fresh decision is needed for a
changed executable, dependency, or capability request.

**Launch** evaluates a verified approval against the active installation
policy and revocation state. The kernel or a protected policy service must
bind any fresh decision to the requesting principal and session, artifact
identity, chosen capabilities, boot epoch, purpose, and expiry. Strict launch
authorization should be opaque to ordinary apps and consumed atomically once
before publishing a runnable task. Release partially reserved task resources
on failure. A retry after a decision has been consumed requires a fresh
launch authorization. Clear transient grants when the owner session ends,
the active policy changes, or the system boots. An enforcing install fails
closed if policy or required trust state cannot be read. It cannot silently
fall back to the development loader.

| Mode | Launch decision |
| --- | --- |
| Standard | Apply the stored policy for the approved artifact and instance. |
| Strict | Require fresh owner authorization for each launch of an approved artifact. |
| Maintenance | Require an explicit, time-limited administrative session for defined actions and software. End the session by revoking its transient authority. |

**Isolation** still grants resources separately per instance. The effective
capabilities are the intersection of the approved request, active policy, and
the authority granted for this launch. Map them to kernel-owned objects and
check them at each operation. File, device, graphics, network, storage, and IPC
handles must be scoped to the instance. Children need independently evaluated
launch and delegation, with no ambient inheritance. Exit or failure releases
transient resources, while explicitly authorized persistent state can survive.

Scheduled launch first calls `launch_admit`, then reserves a PID and prepares
the private address space. A prepared record stays hidden from ordinary PID
lookup and cannot be selected by the scheduler. The launcher installs its
file, terminal, display, or test network grants, then calls `tasks_publish`
to make the task runnable and count the launch. Preparation and publication
run with interrupts masked on the current single CPU. Early bootstrap probes
use their separately audited execution path. The guest-built process probe
runs the same production admission code before mapping the early process
template. QEMU verifies private user execution, the original fault and
timeout paths, syscall gate restoration, and frame reclamation. The probe
uses a catalog containing just the early template. The separate launch
catalog tests cover the other built-in and volume classes.

The installed guest-built scheduler probe verifies that a rejected image
leaves frame ownership intact, a prepared PID stays hidden while
reserved, and a published task reaches the original scheduler. It
exercises cleanup after normal task exit and user-mode faults. This
workload uses a scoped test dispatcher and carries no file handles.
Ownership transfer across the production service dispatcher is a
separate requirement for strict launch authorization.

### Launch transaction

Use two kernel decision points. At admission, verify the immutable executable
snapshot and establish the approved scope before reserving task resources. At
publication, confirm that policy and revocation state still match the decision.
For strict mode, check the grant's expiry and consume it in the same
synchronization boundary that publishes the child. If an owner must interact
with the approval interface, keep that interaction outside the scheduler's
interrupt-masked section. Recheck the identity and policy when the request
returns.

Keep proposed grants private until the launch commits. Today scoped launch
changes handle ownership before calling `tasks_publish`, whose first
publication of a valid prepared task cannot fail on the current single CPU.
Before adding a fallible final policy decision, either move those ownership
changes into the commit section or give the preparation path explicit
rollback. A denied request must leave the caller's handles intact and release
any reserved task, address-space, PID, and display resources. Test that the
same slots can be reused. Also test a revocation between admission and
publication and concurrent attempts with one grant. A later multicore
scheduler will need synchronization around both policy state and task
publication. Local interrupt masking protects only the current CPU.

Keep shared libraries, scripts, plugins, JIT, debugging writes, and runtime
code generation unavailable in strict configurations until their admission
rules exist. An approved interpreter that accepts arbitrary programs defeats
per-script approval through that runtime. A native process can perform
computation on input bytes, including interpreting them internally. The
initial guarantee covers controlled execution interfaces and limits the
capabilities of such computation. It cannot establish the meaning of every
instruction or distinguish general computation from interpretation.

## Installation identity, signing, and encryption

Generate keys locally after the installer can obtain cryptographically secure
entropy from a supported platform source. Fail provisioning when trustworthy
entropy is unavailable. Evaluate UEFI RNG and hardware-backed entropy where
supported, including behavior under VM cloning and snapshot restore. Public
boot images may contain distribution verification keys and bootstrap code.
Installation private keys and recovery secrets must be generated or enrolled
separately. [UEFI secure technologies](https://uefi.org/specs/UEFI/2.11/37_Secure_Technologies.html)

Use separate key roles for software approval, package confidentiality, system
identity, firmware or system updates, and recovery. Evaluate Ed25519 for
manifest signatures and AES-256-GCM for optional package confidentiality.
Authenticated encryption requires unique nonces per key and authenticated
metadata. In particular, a VM snapshot must not lead to nonce reuse after
restore. When a cloned installation needs a new identity, provision fresh keys and
obtain new approvals. If a platform permits restoring the same encrypted
state and key, the nonce allocator needs rollback-resistant state or a
fresh key epoch before further encryption.
If package encryption is enabled, verify the authentication tag
early enough that unauthenticated plaintext never becomes executable. A
signature supplies approval, launch policy authorizes the current attempt,
and isolation grants resource access. Compare maintained, independently
reviewed libraries that can run within the trusted build and guest constraints.
Document any exception to the project's from-scratch implementation policy.
[RFC 8032](https://www.rfc-editor.org/rfc/rfc8032.html) · [NIST SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final)

Store signing keys behind an authenticated, narrowly scoped signing interface.
Evaluate offline keys, a hardware token, or TPM-backed storage. Plan for
protected backup, authenticated rotation and revocation, and independent
recovery credentials. Recovery should verify a current or explicitly approved
recovery policy and establish a new trust epoch when replacing compromised
keys. Migration to other hardware requires an authenticated transfer or a
new identity and explicit reapproval. An owner who loses every valid key and
all recovery material may lose the ability to unlock encrypted data or
administer the installation. Universal passwords or shared recovery keys would
undermine per-install ownership.

An enforcing installer must establish the installation identity, initial
policy, and a recovery method before it enables ordinary launches. Separate
the credential used for routine approval from the authority that can replace
the trust anchors. Record key purpose and trust epoch so a retired key is
accepted only where an authenticated transition explicitly allows it. Test a
cloned VM as a separate installation, as well as restoration of an existing
installation to an older snapshot. Those operations have different identity
and rollback requirements.

## Trusted boot and owner interaction

Use disposable QEMU firmware variables and virtual TPMs to test owner-enrolled
Secure Boot policy, the loader's verification of the kernel and subsequent
trusted components, and authenticated updates and recovery. The boot chain
must enforce a policy version floor to resist rollback, including rollback
of storage snapshots. Measured boot records what loaded and can support
attestation or key sealing. Verified boot enforces which components may load.
Platform capabilities, firmware ownership, and the trust and recovery model
must be documented for each supported configuration. Development does not
change the host firmware. [UEFI Secure Boot](https://uefi.org/specs/UEFI/2.11/32_Secure_Boot_and_Driver_Signing.html) · [TCG EFI protocol](https://www.trustedcomputinggroup.org/resources/documents/tcg-efi-protocol-specification)

Invariant Authority is the planned native owner interface. It needs a trusted
entry gesture or separate approval device, exclusive input and a display path
ordinary desktop components cannot impersonate. The owner authenticates there
and reviews the exact verified artifact, build or import provenance, and
capability scopes. The review, signature, and launch decision must bind to the
same bytes and context. Ordinary apps receive neither raw private keys nor an
unrestricted signing endpoint. Test fake dialogs, input interception, swapped
artifacts, and requests that overlap or outlive the approval session.

## Dependencies in the current roadmap

Dual-generation volume recovery makes interrupted writes recoverable.
Both generations stay on writable storage. A usable policy store needs
authenticated records, an update and revocation transaction, and a version
anchor outside the same rollback domain. V5 can hold a 16 KiB IVX2 image
without changing the eight-record limit. Its CRCs and generation selection
continue to serve storage recovery. The development loader checks structure
and maps the snapshot read from storage. Cryptographic identity and launch
authorization belong at the same admission boundary before task allocation
or capability transfer.

Route new process and executable-memory requests through a common kernel
admission decision before exposing them to user programs. Keep the current
console and desktop development profiles distinct from a future enforcing
profile. An enforcing image must bind its policy to verified boot and must
prevent a mode switch from silently enabling unrestricted launches.

Treat the trust path as a separate prerequisite for Invariant Authority.
The current console forwards output to UART and the compositor accepts
ordinary desktop input. A protected approval session needs explicit input
ownership and protected output, including a decision about firmware,
serial consoles, virtualization, and any other active input path. Exercise
that path in an isolated VM before enabling owner credentials or keys.

Keep guest compilation and execution as separate operations. Test the same
owner-approved builder producing two different revisions at the same path,
including from source selected through legitimately granted handles. In an
enforcing profile, the unapproved output must remain readable and exportable
within its file grants while every launch route rejects it. After approval,
replace the file through the same scoped write path and verify rejection
through both console and desktop. Failed admission must leave no child,
new handles, or display resources. Include a cold boot for durable policy
and a simultaneous launch test for single-use grants once those exist.

## Verification before an enforcing profile

| Outcome | Required evidence |
| --- | --- |
| Every launch route enforces policy | Use the same candidate through startup service, console with and without scoped handles, and desktop. Check that each denied attempt leaves no runnable task or new grants and that a later valid launch can reuse the resources. Audit boot and embedded routes separately. |
| Approval identifies the complete artifact | Change a byte on each executable page, then change a dependency or capability declaration. Exercise an identically named replacement and an approval imported from another install. Each must fail before publication. |
| Strict approval authorizes one attempt | Try approved software without a current grant. Submit two requests using one valid decision and observe at most one child. Exercise expiry, owner logout, revocation, and reboot with a stale decision. |
| Verified boot establishes policy integrity | In disposable virtual firmware, separately replace the loader, kernel, or durable policy. Boot must reject unauthorized state. Interrupt an update and verify the last authorized release remains recoverable without lowering the rollback floor. |
| Isolation still applies to approved code | Run two approved instances with distinct grants. Check denied cross-instance access, reclamation on exit and denial, and persistence of only explicitly granted data. |

Record the image profile, test firmware, expected decision, and observed
resource state. The existing volume-deny profile exercises admission and
cleanup where covered by current fixtures. The enforcing-profile results in
this table are future verification requirements.

## Implementation sequence and verification gates

1. **Architecture now.** Maintain the route inventory, preserve W^X and
   owner-scoped capabilities, and identify every path to a runnable task or
   executable mapping as the kernel, networking, desktop, and toolchain evolve.
2. **Execution policy foundation.** Scheduled and early execution routes now
   share the kernel admission interface. Volume launches map the same
   snapshot checked by the gate. Exercise images spanning all executable
   pages, both guard boundaries, and rollback of partial allocation.
   Scheduled launches install per-instance grants before runnable publication.
   A protected launch transaction still needs the final policy decision and
   grant consumption at that boundary.
   Define how an enforcing build seals and verifies
   embedded contents, including any retained early probes.
3. **Cryptographic approval.** After installer entropy, durable policy storage,
   and a reliable loader and toolchain are available, provision per-install
   identities and verify signed manifests with an independently reviewed
   crypto implementation. Test known-answer vectors, malformed manifests,
   dependency and capability tampering, altered bytes, wrong-install signatures,
   revocation, and interrupted key or policy updates.
4. **Fresh launch authorization.** Implement the strict decision independently
   of signature validation. Prove an approved package cannot run without the
   current applicable grant. Exercise expiry, replay, concurrent consumption,
   revocation, reboot, and restricted maintenance exit.
5. **Boot and key protection.** Enable an enforcing installation only once the
   boot chain verifies its kernel and policy. Test unauthorized components,
   reboot and rollback, VM snapshot restore, controlled recovery, and key loss.
6. **Native owner approval.** Build and test Invariant Authority once trusted
   input and display, authentication, and protected key use can enforce the
   workflow. Review both the genuine approval and spoofing paths in the guest.
7. **Hardening.** Measure signature verification, decryption, and owner
   authorization separately from process launch. Measure CPU and memory cost,
   concurrent isolated workloads, and cleanup. Publish the tested threat model,
   platform and hardware assumptions, coverage gaps, and independent review
   before describing an enforcing configuration as production-ready.
