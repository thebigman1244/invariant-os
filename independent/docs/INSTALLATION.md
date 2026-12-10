# Virtual disk installation

The native installer runs as a UEFI application inside x86-64 QEMU with
x64 OVMF. The host builds a reference system image and packages it with
the installer, then starts QEMU with that boot media and one marked blank
64 MiB target. The UEFI app writes the target. The host publishes the output
after the app exits successfully and the disk exactly matches the reference.

A single Virtio disk holds the GPT, a FAT32 EFI System Partition with
`BOOTX64.EFI` and `KERNEL.BIN`, and an Invariant root partition. The root
uses 23 sectors for V2 or V3, 135 sectors for V4, and 247 sectors for V5. The disk
capacity and boot partition remain the same. After installation, the disk
boots on its own.

Run these commands from `independent/` on macOS with the usual
[host prerequisites](../README.md#host-tools).

```sh
mkdir -p build
python3 tools/native_install.py build/installed.raw
python3 tools/run_qemu.py --installed-disk build/installed.raw
```

The output path must be new. The default volume contains an IVX1 example
and a welcome file. At `invariant>`, enter `run app.ivx` for exit status
`0x0049`, or `cat /notes/welcome.txt` to read the file. `fsinfo` reports the
root volume as read-only. Enter `exit` to close the guest. Add `--display`
to use the graphical console.

Pass `--volume PATH` to `native_install.py` to seed the disk from a regular
flat-generation or typed-directory image with a valid committed generation.
The installer uses a V3 root by default and accepts images created with
`tools/mkvolume.py --tree ... --expanded` for V4 or `--large` for V5.
Use `--clang` to select Clang,
`--timeout SECONDS` for a slower host, or `--qemu` for a different QEMU
binary. To override firmware
discovery, specify both `--firmware-code` and `--firmware-vars`. The boot
runner's `--installed-disk` uses the installed root partition and is
exclusive with `--image`, `--volume`, and `--export-volume`.

### Install a payload built in the guest

The native disk packager takes scoped read grants for the EFI application
and IVK1 kernel and publishes one `INSTALL.BIN`. On V6 it accepts up to
4 KiB of EFI and 18 KiB of kernel data in the same request. On V5 each input
is limited to 4 KiB and both files together may occupy at most 14 sectors.
The packager generates both GPT copies, the FAT32 boot files, and an empty
V5 root. `--payload-volume` can recover the committed payload from V5 or V6.
The full console kernel uses the host boot-artifact workflow above.

The QEMU bundle includes both guest-built boot files, the packager, and
a placeholder output in `build/examples/native-install-payload-seed.raw`.
Run from `independent/` with a new export path.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/native-install-payload-seed.raw --export-volume build/install-payload-saved.raw
```

Enter these commands at the console.

```text
grant /notes
run native-disk.ivx BOOTX64.EFI /notes/INSTALL.BIN KERNEL.BIN
exit
```

Exit status 0 confirms the packager saved its result. Status 1 reports a
format or size rejection. Status 2 reports a missing grant or an I/O
failure.

```sh
python3 tools/native_install.py --payload-volume build/install-payload-saved.raw /notes/INSTALL.BIN build/probe-installed.raw
python3 tools/run_qemu.py --installed-disk build/probe-installed.raw
```

The host packages the exact supplied payload with the existing installer
on disposable bootstrap media. The installer writes the target, and the
host verifies its recovered sparse records against the input before
publishing the new disk. The installed probe prints
`INV guest-built kernel probe: handoff validated` and exits. Use
`--payload PATH` if the sparse payload is already a separate host file.
Use `python3 tools/build_native_disk.py build/native-disk.ivx` to rebuild
the guest tool.

The bundle also includes the already installed probe at
`build/installed/native-probe.raw`.

### Install the privileged memory probe

The V6 workflow builds a larger kernel probe and writes
`/notes/INSTALL.BIN` in the same guest session. Use the
[privileged probe build](../language/ASSEMBLER.md#build-the-privileged-memory-probe)
to produce an export, then run from `independent/`.

```sh
python3 tools/native_install.py --payload-volume build/privileged-saved.raw /notes/INSTALL.BIN build/privileged-installed.raw
python3 tools/run_qemu.py --installed-disk build/privileged-installed.raw
```

The archive also includes `build/installed/native-privileged.raw`. This
probe displays its serial checks and halts at
`INV kernel: idle (CLI/HLT)`. Exit QEMU once those checks complete.

### Install the guest-built process probe

The guest builds an IVK1 kernel with the original scheduler and early
process code, then writes `/notes/INSTALL.BIN` to its V6 export. From
`independent/` in the QEMU bundle, install that exact payload and boot
the resulting disk.

```sh
python3 tools/native_install.py --payload-volume build/evidence/native-process-export.raw /notes/INSTALL.BIN build/process-installed.raw
python3 tools/run_qemu.py --installed-disk build/process-installed.raw
```

The bundle includes an installed copy at `build/installed/native-process.raw`.
This probe intentionally triggers a user-mode page fault. It exits after
reporting that the original process fault path, IPC, and frame reclamation
passed.

### Boot the installed scheduled-task probe

The bundle includes an installed copy of the guest-built scheduler at
`build/installed/native-scheduled.raw`. From `independent/`, boot it
read-only to run the scheduler and IPC workload.

```sh
python3 tools/run_qemu.py --installed-disk build/installed/native-scheduled.raw
```

The original fault handlers report six intentional user-mode faults
before the probe reports success. To reproduce the installed disk, pass
`build/evidence/native-scheduled-export.raw` and `/notes/INSTALL.BIN`
to `tools/native_install.py --payload-volume` with a new destination.

### Host-only fallback

`python3 tools/install.py build/host-installed.raw` assembles the boot files
and builds the same fixed-layout disk directly on the host. It also
accepts `--volume PATH`. Boot it using `--installed-disk` as above.

To provision the separate desktop session, pass `--desktop` to the host
installer. See the [desktop setup and controls](DESKTOP.md).

## Save changes

```sh
python3 tools/run_qemu.py --installed-disk build/installed.raw \
  --export-installed-disk build/updated.raw
```

With the default volume, enter `write /notes/welcome.txt Saved on the installed disk`
and then `exit`. The console follows its
[typed write-scope rules](../README.md#create-a-directory-on-a-typed-volume).

The runner attaches a private copy of the entire source image. A
clean console exit lets it verify the committed generation and every byte
outside the root partition against the copy prepared for the guest, then
publish to the new destination. The source image stays intact. An
interrupted guest publishes no image.

```sh
python3 tools/run_qemu.py --installed-disk build/updated.raw
```

Enter `cat /notes/welcome.txt` to read the saved text from a fresh boot.
If one GPT copy is damaged, the runner can restore it on the private disk
using the intact layout. It rejects checksummed conflicting geometry.
The kernel selects the previous valid volume generation if the newer
commit is incomplete.

The installer writes a prebuilt layout to a fresh virtual disk created for
that run. Physical devices, existing-disk partitioning, and Secure Boot
remain outside this workflow.
