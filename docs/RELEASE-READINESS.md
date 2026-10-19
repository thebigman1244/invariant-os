# Release candidate requirements

Objective: a distinctive programming OS with a clean, restrained interface,
strong default isolation, useful native languages/tools and trustworthy system
maintenance. Continue on E: with Windows/WSL and free local x86-64 tests. The Pi's software
emulation is not the daily development environment. Keep the repository and
images private until the user chooses to publish.

The owner requires development without paid services. Repository-level GitHub
Actions is disabled, and all three existing workflows are manually disabled;
do not dispatch hosted jobs or
change billing, spending limits or repository visibility. Historical hosted
results remain evidence for their recorded source only. New validation uses
local tools with bounded resources and artifacts on E:.

This is the complete work list. Requirements remain open until evidence matches
their scope; a green source build is not a publication decision.

| Requirement | Current evidence | Remaining acceptance work |
| --- | --- | --- |
| Clean, consistent UI | Home simplified; dark/light themes; all 13 Center pages fit 760Ã—480 without horizontal overflow in actual Qt review | Terminal/Editor/recovery share dark native controls, reviewed in target Qt and installed KVM; desktop/panel behavior, scaling, keyboard access, contrast/error states and new-image review remain open |
| Fresh instances and default confinement | Source `6cdd401` passes local VirtualBox acceptance: 265 runtime cases without skips, 41 native checks, 16 basics and clean shutdown. High/low/C+Git reopen in fresh private instances; 42 saves, 24 tree operations and 4 acknowledged crash/OOM drafts pass across 18 flow instances. Six actual programming/recovery frames reviewed. Shared app/preparation/project/recovery limits and owned empty cleanup are verified | folder restore/pruning/type changes and broader project compatibility; every default launch path; limited system configuration/identity and wider host IPC; cross-instance attacks and aggregate containment |
| Useful app compatibility | Managed Invariant Editor/Terminal edit/save/run passes for both languages; native tools, Kate, Firefox and KDE apps packaged | Broader isolated editor/browser/file/archive/document workflows, downloads and file sharing; accurately label privileged/host tools |
| Measured performance | Current local VirtualBox 20-pair programming workflow: native median/p95 1709.674/1818.691 ms; managed 2080.657/2265.378 ms, 1.217x median. Actual app plus waited-child CPU medians 1866.486/1844.148 ms; variance is not a speedup claim. Managed preflight/preparation/release phase medians 82.265/104.799/166.518 ms; app and preparation cleanup verified. Ryzen 5800XT, two-vCPU, 3 GiB Wayland guest; full records and earlier hardware results in validation | Set and meet app budgets; GUI cold/warm launch p50/p95, throughput, aggregate peak RAM/CPU/I/O/responsiveness and hardware evidence; no absolute speedup claim across different hosts |
| Host protections | Maintained backends selected; local VirtualBox reports AppArmor enabled and profiles loaded. This does not prove application coverage or general host enforcement | AppArmor coverage, conservative kernel policy, host ingress firewall, signed security updates and service restrictions; inspect active state in live and installed images |
| VPN and privacy | Network settings shortcut; WireGuard/OpenVPN backends selected | Private profile import; IPv4/IPv6 routing, DNS, reconnect, suspend/resume and optional fail-closed networking; controlled endpoint/leak tests; no bundled provider/account |
| Programming environment | Two native language frontends, ELF emitter, project workflow, PTYs and built-in source editor; actual managed edit/save/run for both languages. Static position-independent ELF and actual app address probes pass installed acceptance, including21 installed native compiler cases with real syscall interruption/short-write injection and explicit output-error handling | Functions/modules, diagnostics/editor support, terminal compatibility, ABI/spec versioning and fuzz tests; wider runtime/ELF protections and memory-safety review |
| Current bootable image | New `4f2c616` ISO builds/exports locally, passes one offline UEFI Wayland boot with four reviewed frames, completes a fresh guarded UEFI installation and passes original installed offline first use before updates/refresh. Clean shutdown without forced poweroff passes. Raw installer cursor-framing failure is retained with a separate narrow review. Later installed run passes 265 runtime cases without skips and 16 basics but fails native C-project persistence; unchanged-app diagnostic passes all 41 desktop checks, without overriding the earlier failure. Retained Alpha8 b291faf still has all six firmware/session pairs accepted | Diagnose intermittent native persistence failure and accept the complete installed gate; other five new-image boot paths, approved project selection and concurrency/performance. New source boot artwork has separate actual BIOS/UEFI menu-only visual acceptance; artwork and the explicit missing xdg-utils package fix still need a rebuilt image. Product source `6cdd401` acceptance on a recovered VirtualBox copy remains separate from replacement-ISO acceptance |
| Safe installation/recovery | New isolated virtual disk install works | BIOS install, chosen-disk isolation, existing Windows/EFI/encryption preservation, cancellation/interruption, backup/restore and recovery media; actual hardware before approved dual boot |
| Upgrade/supply chain | Signed Debian repositories, private draft artifacts, source checks; 555-package runtime build-root inventory exported and validated against SPDX 2.3 schema. Four actual installer downloads match a signed Debian Release/checksum chain; three tamper checks reject alterations | Automatic installer-input verification before use, wider audited build inputs/dependencies, final runtime/ISO file SBOM and license review, signed images/manifests, authenticated Invariant updates, key ownership/rotation, upgrade/rollback tests and reproducibility limits |
| Public maintenance | Private draft only | Security reporting/support policy, known limits, release notes and user/install docs, name/license review and final user publication decision |

## Implementation order

Current source additionally converts the owned Terminal/Editor launchers,
launcher catalog and fresh-profile panel pins to private project sessions.
Separate labelled System Terminal/Editor routes retain host maintenance access.
Actual installed desktop-entry execution now passes the offscreen and native
Wayland gate at0602e62. Alpha8's original image
predates this change. Fresh-profile Ctrl+Alt+T configuration passes the actual
Debian KDE parser, and existing user bindings are not rewritten. Actual keyboard
delivery now passes in the new `4f2c616` image's offline UEFI Wayland boot: the
private project picker appears and cancellation exits the observed client cleanly.
This does not validate an approved project or all sessions. General default
terminal execution, MIME handlers and other activation routes remain open. The
actual audit also finds absent xdg-utils commands and an unset KDE terminal
setting; source adds the missing package for the next build.

The newer shared programming budget covers private Terminal scopes, their
bounded launch preparation and all
project/recovery/export file workers, including standalone recovery windows.
Workers recheck process membership and kernel budgets before each file request.
Root ownership/origin, actual kernel controls and scope
membership are required before approval. Twelve local kernel/policy cases and
actual worker/recovery-window checks pass; the complete local suite passes
678 cases with 37 expected environment skips. Seventeen local preparation cases
include actual scoped Flatpak version execution and altered-limit refusal.
The current installed gate requires 265 runtime cases without skips and 41 native checks.
The fresh image passes runtime/basics but retains its native checkpoint failure.
Repeated diagnosis reproduces a PTY writer-startup race; source now waits for
the child to detach before its leader exits. All 681 local source cases pass
with 37 expected skips, including a real delayed-child PTY regression. Updated
installed acceptance of that correction is pending.
The guest harness now also supports dedicated VirtualBox fixtures, with actual
DMI, ATA disk identity, exact disk size and ordinary-account checks. Eleven
source cases cover accepted and refused fixture metadata; these do not replace
an actual installed VirtualBox run. A separate empty firmware probe initialized
the installed Windows hypervisor backend successfully. The retained Alpha8 ISO
also booted Linux and displayed its actual desktop in a diskless, offline
VirtualBox guest. This is original-image startup evidence; the corrected
offscreen programming check also passes with the bundled generation, verified
limits and empty app cleanup. This does not validate updated source or native
desktop interaction; the captured frame for that check is still a startup splash.
See [shared programming resources](AGGREGATE-RESOURCES.md) for exact coverage,
initial limits and outstanding aggregate/host work.

The local software-emulated install finished with a failed offline programming
check, a runtime-refresh timeout, a native Wayland startup timeout and failed
clean shutdown. An APT descendant survived the old refresh timeout and inhibited
power-off. Its raw failures are retained. The guest validation runner now uses a
dedicated root service for refresh with the existing 1900-second deadline,
whole-cgroup termination and inspected empty cleanup. Eight source cases include
an actual systemd timeout that kills a child after it starts a new session.
The revised runner and administrator refresh now pass installed-source
acceptance at 6cdd401, including actual empty root-service cleanup. Administrator commands
now use a stable supervisor in private PID/mount namespaces with parent-death
signals. A zero-exit command with live descendants is refused; interruption,
client death and namespace denial do not retry an unwrapped command. Six local
cases use actual nested namespaces, including detached children and public CLI
parent termination. The earlier 792d710 run retains its single exiting-process
inspection failure; the corrected 6cdd401 run passes all 265 runtime cases with
no skips. Image-builder compatibility, failed-generation recovery and remaining
maintenance policy still need acceptance.

The compiler CLI also rejects FIFO/device inputs and bounds its actual UTF-8
source read at the existing 1 MiB limit. The former FIFO input was reproduced
blocking in a separate process. Expanded compiler cases now exercise an actual
unwritten FIFO and /dev/zero, oversized/invalid UTF-8 input, retained output and
UTF-8 Windows line endings. Low syscall operands also enforce their numeric
bounds while accumulating digits, without Python conversion-limit tracebacks.
All 21 compiler cases pass in the installed guest at 6cdd401, including long
ASCII/Unicode operands and retained output. Separate private-session workflows
edit, save, build and run both languages in the freshly rebuilt maintained
runtime. A new ISO is still required.

The recovery copy boots and powers off cleanly on actual VirtualBox, with its
real SATA/DMI identity, consistent host package database and both native language
examples. This is recovery health only. Its boot log reports an unclean EFI
filesystem and the installed image has no dosfstools package or checker at the
fixed system paths. The next image explicitly includes dosfstools and checks
the package and fsck.fat path during its image hook. After installing that tool
in the test copy, a compressed whole-ESP backup was verified by full readback;
the filesystem check now returns zero, both bootloader file hashes match and
the copy shuts down cleanly. This is disposable-VM recovery evidence, not
Windows-preserving recovery or acceptance of the next image's build/boot.

The local Alpha8 installer also exposed a missing zstd command: initramfs-tools
falls back to gzip while rebuilding the installed boot files. The next image
explicitly includes zstd and its image hook checks the package and a binary
compression round trip. A new-image build, installed boot and timing evidence
are still required; the retained Alpha8 image is unchanged.

1. Establish and attack-test isolated execution, then add aggregate containment
   before treating it as a robust defense against resource-exhausting code.
2. Build the desktop permission/session model on maintained Flatpak/Linux
   mechanisms with Wayland/portals. Preserve useful programming workflows.
3. Complete system policy, signed security updates and VPN integration with
   truthful status and end-to-end tests.
4. Polish all UI and language/terminal workflows, measure performance, build
   another image and test the resulting system.
5. Complete recovery, supply-chain and maintenance gates before approved
   physical installation or publication.

An item is not complete because a tool is installed, a mock passes, a manifest
exists or a label says "protected". Unknown, partial and environment-skipped
results remain explicit. This ledger preserves the whole objective; it does not
replace it with the subset already implemented.
