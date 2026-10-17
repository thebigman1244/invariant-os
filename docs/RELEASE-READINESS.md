# Release candidate requirements

Objective: a distinctive programming OS with a clean, restrained interface,
strong default isolation, useful native languages/tools and trustworthy system
maintenance. Continue on E: with Windows/WSL and x86-64 CI. The Pi's software
emulation is not the daily development environment. Keep the repository and
images private until the user chooses to publish.

This is the complete work list. Requirements remain open until evidence matches
their scope; a green source build is not a publication decision.

| Requirement | Current evidence | Remaining acceptance work |
| --- | --- | --- |
| Clean, consistent UI | Home simplified; dark/light themes; all 13 Center pages fit 760×480 without horizontal overflow in actual Qt review | Terminal/Editor/recovery now share dark native controls, reviewed in target Qt; desktop/panel behavior, scaling, keyboard access, contrast/error states and native installed review remain open |
| Fresh instances and default confinement | Open Project grants a private working copy and authenticated save service; Review changes keeps selected terminal files, binaries, nested folders, renames, deletions and ordinary readable-file permissions with retained recovery entries. Review and close stops detached commands before the final snapshot, preserves the frontend and requires explicit discard of remaining work. High/low/C+Git reopen in independent managed instances. Installed run39056120084 attempt2 passed234 runtime cases without skips,35 native checks,16 disk checks and clean shutdown;42 saves+24 tree operations+6 final checkpoints+4 acknowledged drafts across18 instances. Real SIGKILL/group-OOM recovery and fresh state passed. All six frames were checksum-verified and reviewed; source still needs a new ISO | folder restore/pruning/type changes and broader project compatibility; every default launch path; limited system configuration/identity and wider host IPC; cross-instance attacks and aggregate containment |
| Useful app compatibility | Managed Invariant Editor/Terminal edit/save/run passes for both languages; native tools, Kate, Firefox and KDE apps packaged | Broader isolated editor/browser/file/archive/document workflows, downloads and file sharing; accurately label privileged/host tools |
| Measured performance | 25-sample console-only baseline recorded in installed KVM guest; isolated median94.530ms/p95126.102ms. Alpha6 complete-programming-workflow20-pair median/p95: native2417.864/2640.808ms, managed5568.478/5713.652ms; overhead unresolved. Wrapper CPU/RSS coverage differs; alpha7 source adds actual frontend/children data and launch phases | Record native/isolated GUI cold and warm launch p50/p95, build throughput, peak memory, CPU, I/O and responsiveness on x86-64; set and meet representative app budgets |
| Host protections | Maintained backends selected; no enforcement claim | AppArmor coverage, conservative kernel policy, host ingress firewall, signed security updates and service restrictions; inspect active state in live and installed images |
| VPN and privacy | Network settings shortcut; WireGuard/OpenVPN backends selected | Private profile import; IPv4/IPv6 routing, DNS, reconnect, suspend/resume and optional fail-closed networking; controlled endpoint/leak tests; no bundled provider/account |
| Programming environment | Two native language frontends, ELF emitter, project workflow, PTYs and built-in source editor; actual managed edit/save/run for both languages. Static position-independent ELF and actual app address probes pass installed acceptance, including19 installed native compiler cases. New output retry/error handling passes21 local native cases, including real syscall interruption/short-write injection | Functions/modules, diagnostics/editor support, terminal compatibility, ABI/spec versioning and fuzz tests; wider runtime/ELF protections and memory-safety review |
| Current bootable image | Alpha6 actual ISO and bundled runtime verified; Wayland, X11 and fail-safe each pass BIOS/UEFI live acceptance with18 checksum-verified, reviewed frames and exact bundled generation; actual fail-safe kernel flags checked. Original installed offline use still refused24 installer package changes | Alpha7 pins existing host records while allowing new packages/four live-only removals; image39065333846 is building. Require actual new-image offline installed acceptance, preserve exact image/package provenance, and review later style/compiler source in the installed guest |
| Safe installation/recovery | New isolated virtual disk install works | BIOS install, chosen-disk isolation, existing Windows/EFI/encryption preservation, cancellation/interruption, backup/restore and recovery media; actual hardware before approved dual boot |
| Upgrade/supply chain | Signed Debian repositories, private draft artifacts, source checks; 555-package runtime build-root inventory exported and validated against SPDX 2.3 schema | Audited build inputs/dependencies, final runtime/ISO file SBOM and license review, signed images/manifests, authenticated Invariant updates, key ownership/rotation, upgrade/rollback tests and reproducibility limits |
| Public maintenance | Private draft only | Security reporting/support policy, known limits, release notes and user/install docs, name/license review and final user publication decision |

## Implementation order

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
