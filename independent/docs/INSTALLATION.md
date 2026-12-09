# Virtual disk installation

The host installer builds a bootable 64 MiB raw image for x86-64 QEMU
with x64 OVMF. One legacy Virtio disk holds the GPT, the FAT32 EFI System
Partition with `BOOTX64.EFI` and `KERNEL.BIN`, and a 23-sector Invariant
root partition. The installed guest reads and commits changes through
the same native volume and console code used with split media.

Run these commands from `independent/` on macOS with the usual
[host prerequisites](../README.md#host-tools).

```sh
mkdir -p build
python3 tools/install.py build/installed.raw
python3 tools/run_qemu.py --installed-disk build/installed.raw
```

The output path must be new. The default volume contains an IVX1 example
and a welcome file. At `invariant>`, enter `run app.ivx` for exit status
`0x0049`, or `cat /notes/welcome.txt` to read the file. `fsinfo` reports the
root volume as read-only. Enter `exit` to close the guest. Add `--display`
to use the graphical console.

Pass `--volume PATH` to `install.py` to seed the disk from a regular volume
image containing a valid committed generation. It accepts the 23-sector
flat-generation and typed-directory formats. The runner's `--installed-disk`
option uses the disk's root partition and is exclusive with `--image`,
`--volume`, and `--export-volume`.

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

This workflow provisions regular virtual disk files on the host. In-guest
installation and physical-disk support remain pending.
