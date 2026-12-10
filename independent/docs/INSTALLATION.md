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
