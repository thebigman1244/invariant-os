# Milestone 0 and 1 validation

Test date: 2026-12-09. Host: Apple Silicon, macOS 26.5.2. Bootstrap tools:
Python 3.14.4, Apple Clang 17.0.0 (clang-1700.6.4.2), and QEMU 11.1.2 in
single-vCPU q35/TCG mode. Firmware: Homebrew QEMU's non-Secure-Boot x64 EDK II
image with its paired variable template.

| Firmware file | SHA-256 |
| --- | --- |
| edk2-x86_64-code.fd | `33090cc07675baa5190d9f1e84bf5176b33bcbfa9bacac522961150cdb6dbb2a` |
| edk2-i386-vars.fd | `5d2ac383371b408398accee7ec27c8c09ea5b74a0de0ceea6513388b15be5d1e` |

From `independent/`:

```sh
python3 tools/build.py
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

| Check | Observed result |
| --- | --- |
| Two clean builds | Loader, kernel, and disk image matched byte for byte |
| Disk structure | Protective MBR and both GPT header and table CRCs passed. macOS `gpt -r show` recognized the ESP. `fsck_msdos -fn` on a copied FAT32 partition completed successfully. |
| 256 MiB guest | Boot services exited, CPU vendor `AuthenticAMD`, 102 memory descriptors, 52,799 conventional 4 KiB pages |
| 512 MiB guest | Boot services exited, CPU vendor `AuthenticAMD`, 102 memory descriptors, 118,335 conventional 4 KiB pages |
| Controlled idle | QEMU monitor reported `HLT=1` and `IF=0` on both successful boots |
| Missing kernel | EFI_NOT_FOUND diagnostic, no handoff |
| Truncated header | EFI_LOAD_ERROR diagnostic, no handoff |
| Entry offset equal to image end | EFI_LOAD_ERROR diagnostic, no handoff |
| Kernel larger than 64 KiB | EFI_LOAD_ERROR diagnostic, no handoff |

The observed QEMU-launch-to-console-marker time was 1.61 seconds for each
successful guest in one parallel check run. This includes Python's polling
interval, emulation, and firmware boot. It is a smoke-test observation with
no performance baseline. The conventional page counts describe the firmware
map's free memory, rather than measuring kernel memory use.

| Artifact | SHA-256 |
| --- | --- |
| BOOTX64.EFI | `78601aa85d1b076901c21d9b04b7d608d9cec34a7c57b3dc234b7eea20c8838c` |
| KERNEL.BIN | `d62a523824792e4a7ba113ff3f5643f60e1702d8b1fb309c97f634e45c8cc7ca` |
| invariant-os.img | `7dc0bed9f09d6e9a19dd71606005b8376547a5827865370383824e7c9b022150` |

The successful paths use production loader and kernel binaries. The rejection
tests reuse the same loader with independently generated disk fixtures.
Coverage is limited to the QEMU configuration above. Native Windows 11 builds,
other firmware, a forced stale map key, and physical hardware are untested.
The unverified firmware retry path uses a bounded refresh-and-retry loop.

The next milestone takes ownership of the GDT and IDT, establishes exception
handling and page allocation, then installs kernel page tables, a heap,
timer delivery, and a minimal scheduler. User mode, capabilities, desktop,
native language, and self-hosting remain later milestones.
