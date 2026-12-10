# Invariant OS development build

This is the x86-64 UEFI development build of Invariant OS 0.2.0. The independent system and its build live under `independent/`. The earlier
Debian/KDE prototype is preserved in the
[`archive/debian-kde-alpha8` branch](https://github.com/thebigman1244/invariant-os/tree/archive/debian-kde-alpha8).

The guest boots from a GPT disk image. Original UEFI assembly loads
`KERNEL.BIN`, validates the image, obtains the final firmware memory map, and
exits boot services. The loader switches to a reserved stack and transfers
control to the original x86-64 kernel. It installs its own CPU and memory
tables, preempts two kernel threads, and runs isolated ring-3 programs.
Those programs use register-only syscalls and a bounded capability FIFO.
A native init supervises services, and the kernel can read a CRC-checked
[Invariant volume](docs/VOLUME.md) from a secondary Virtio disk.
Two tasks compiled from Invariant Language run as native IVX1 executables.
The guest reports the results over COM1 and halts.

The planned [owner-authorized execution mode](docs/OWNER-AUTHORIZED-EXECUTION.md)
will require installation-specific approval of exact executable bytes. Strict
mode will also require fresh approval for each launch. Today the development
volume-deny profile can block volume executables as a class. The existing
kernel admission gate and per-instance grants provide the starting point.

See the [architecture and threat model](docs/ARCHITECTURE.md) and
[current validation and known issues](docs/DEVELOPMENT.md), or the
[historical first-boot record](docs/VALIDATION.md).

## Host tools

- Python 3.10 or newer, with its standard library.
- Clang with the x86-64 integrated assembler reachable as `clang`. The build
  accepts `--clang` with an alternative executable name or path.
- For VM checks, `qemu-system-x86_64` with q35/TCG and a matched non-Secure-Boot
  x64 OVMF code image and variable template. The runner copies the template
  for each guest. It creates a temporary overlay for the raw disk by default
  and disables networking.

The split-media commands below have the same arguments on macOS, Linux,
and Windows. The development build was tested on macOS. The virtual disk
installer and its source checks use POSIX file operations.

## Build and boot

From `independent/` on macOS or Linux:

```sh
python3 tools/build.py
python3 tools/run_qemu.py
python3 -m unittest discover -s tests
python3 tests/check.py
```

The first command writes `build/BOOTX64.EFI`, `build/KERNEL.BIN`, and
`build/invariant-os.img`. The VM shows the COM1 console in the terminal. At
the idle marker it stays halted until you stop QEMU with Ctrl+C. Pass
`--image` to boot a supplied image instead of the default build.

On Windows 11 in PowerShell, put Python, Clang, and QEMU on PATH. Set the two
firmware variables to the full paths for your matching firmware files. For
a QEMU distribution with the same bundled image names:

```powershell
$env:INVARIANT_OVMF_CODE = 'C:\Program Files\qemu\share\edk2-x86_64-code.fd'
$env:INVARIANT_OVMF_VARS = 'C:\Program Files\qemu\share\edk2-i386-vars.fd'
py -3 tools/build.py
py -3 tools/run_qemu.py
```

Run the full suite on macOS to exercise the virtual disk installation tests.
The matching QEMU variable template can be named `edk2-i386-vars.fd` even
when paired with x86-64 firmware. Adjust the example paths for your
distribution. Both the runner and the tests accept
`--firmware-code PATH --firmware-vars PATH` and `--qemu PATH`. On macOS they
can locate Homebrew QEMU's bundled images automatically. On Linux they also
check the common `/usr/share/OVMF` location for the 4 MiB pair.

The test script rebuilds all three artifacts twice, checks the GPT
headers and tables, boots two guest memory configurations, queries the CPU
halt state, checks four invalid or missing kernel images, and runs
guest variants for CPU exceptions, allocator limits, and user-page protections. Use
`--build-only` for the build and image checks without a VM. Use
`--evidence-dir PATH` to retain diagnostics and `--jobs 2` to run two guests
at a time. These commands use regular virtual disk image files only.

Use `python3 tools/run_qemu.py --display` to open the VM display and see the
kernel's GOP calibration pattern. The kernel discovers the linear RGB or BGR
aperture through UEFI and maps it supervisor-only. Serial output remains
available through headless boots.

## Virtual disk installation

The host prepares installation media and a blank QEMU target. The native
UEFI installer writes the system to the target so it can boot separately.
For the native workflow, host-only fallback, and export commands, see the
[installation guide](docs/INSTALLATION.md).

## Native desktop

Use the desktop installed image to open the graphical launcher and its
bundled Counter and Status apps. The desktop and console are separate
boot modes. Follow the [desktop setup and controls](docs/DESKTOP.md).

## Native console

Build the optional console image and boot it with the normal serial terminal:

```sh
python3 tools/build.py --console
python3 tools/run_qemu.py --image build/console/invariant-os.img
```

The prompt is `invariant>`. Use `help` to see the available commands.
`fsinfo` reports whether the current root volume is writable. Attach a root volume using `--volume` to
enumerate files and read their text. The shell runs as native ring-3 init,
reads a bounded command line, and opens files through the VFS. It sleeps
on the PIT between empty UART reads. Pass `--display` to open a QEMU window with the same console on the guest
framebuffer. The emulated keyboard works in that window, and the UART stays
available. When the GOP framebuffer and PS/2 mouse initialize, moving the
mouse shows a pointer in the graphical console and editor. Commands still
use the keyboard. Ordinary `--volume` attachments are read-only.

`run` starts an IVX1 or IVX2 executable as an isolated child and prints its exit
status in hexadecimal. For a sample executable:

```sh
python3 language/compiler.py userland/volume-status.iv build/app.ivx
python3 tools/mkvolume.py build/console-sample.img build/app.ivx
python3 tools/run_qemu.py --image build/console/invariant-os.img --display --volume build/console-sample.img
```

At the console prompt, enter `run app.ivx`. The sample exits with status
73, displayed as `0x0049`.

To pass one file into an IVX1 task from the console, enter
`run reader.ivx source.iv`. Each name can also be an absolute path on a
typed volume. The child receives a read-only handle for the selected source.
The language's `input_read` operation copies bytes into its private page.
Add an existing absolute output path in the selected writable directory to
grant one replacement. See the [source-file example](language/README.md#source-files),
the [native newline normalizer](language/README.md#output-files), and the
[guest assembler](language/ASSEMBLER.md#assemble-inside-invariant-os).

### Mount a typed directory volume

Format a host directory tree and boot with the resulting volume:

```sh
python3 tools/build.py --console
mkdir -p build/tree/examples
printf 'Visible at the volume root.\n' > build/tree/hello.txt
printf 'Stored below the root.\n' > build/tree/examples/nested.txt
python3 tools/mkvolume.py build/dir.raw --tree build/tree
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/dir.raw
```

At the console prompt, enter `ls /` to list root files and directories.
Directory names are printed with a trailing slash, so `examples/` identifies
a directory. Enter `ls /examples` to list its children, `cat /examples/nested.txt`
to read the file, or `edit /examples/nested.txt` to open it read-only in the editor.

Absolute paths are case-sensitive and can contain up to eight components and
256 bytes, including the leading slash. Use `ls /examples` when passing a
listed directory back to a command. Bare `ls` and `cat hello.txt` still address
regular files at the root. Ordinary attachments are read-only. See the
[typed volume spec](docs/DIRECTORY-VOLUME.md).

`--tree` creates a V3 volume by default. Add `--expanded` for V4, which
supports 32 KiB of shared data and 8 KiB files. Add `--large` for V5, which
supports 60 KiB of shared data and 16 KiB files. V3–V5 hold up to eight
records, including directories. Use `--v6` for a detached volume with up
to 64 records and 64 KiB files. It mounts read-only unless the launcher
creates a private writable export copy. See the
[detached V6 format and copy workflow](docs/DIRECTORY-VOLUME.md#detached-v6).

```sh
python3 tools/mkvolume.py build/expanded.raw --tree build/tree --expanded
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/expanded.raw
```

Use `--export-volume build/expanded-copy.raw` with this last command for
a writable private copy and export. A clean exit preserves the original layout and
publishes to the new destination.

The QEMU bundle includes `build/examples/v6-detached.raw`. Attach it with
`--volume` and enter `cat generation.txt` to see the selected generation.
Enter `run verify-full.ivx /d1/d2/d3/d4/d5/d6/d7/max.bin` to check all
65,536 bytes through a scoped file handle. The program exits with status 73.

### Create a directory on a typed volume

Start a writable private copy of the typed volume created above. Choose a
new export destination:

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/dir.raw --export-volume build/dir-copy.raw
```

At the console, `fsinfo` reports `Typed volume (directory creation and scoped file writes enabled)`.
Enter `mkdir /notes`, then `mkdir /notes/projects`. Use `ls /notes` to see
`projects/`. The parent must already exist and be a directory. The command
preserves any file or directory with the same name under that parent.
To create an empty file, enter `touch /notes/draft.txt`. Then use
`write /notes/draft.txt Hello` or `edit /notes/draft.txt`. The console can
create, replace, rename, and remove direct regular-file children of
its current writable directory on a writable typed copy. The default is
`/notes`. For example, enter `mv /notes/draft.txt /notes/revised.txt` to rename
when the destination is absent. Enter `rm /notes/revised.txt` to remove it.
This scope excludes directories and files in nested folders. Typed
regular files can each use up to 8, 16, or 32 contiguous sectors on V3,
V4, or V5 respectively. `cat` streams
supported text beyond the first sector. The `write` command is limited by the console's command-line
length. The editor opens and saves text up to 16 KiB on V5 and
4 KiB on V3 or V4.
A save still needs enough contiguous space in the volume. If it fails,
the editor keeps the text available to print, undo, or discard.

Enter `cp /hello.txt /notes/hello-copy.txt` to copy a readable typed file
into a new name under the default directory. The source can be elsewhere
in the typed volume. Copy preserves all bytes, including an empty file,
and rejects an existing destination. Creation and replacement need a
contiguous run of sectors. If it cannot fit, the console reports
`Volume is full`.

Enter `grant /notes/projects` to select the existing `/notes/projects`
directory for this session. Use `fsinfo` to see `Write scope: /notes/projects`.
For example, you can now use `touch /notes/projects/plan.txt` or
`edit /notes/projects/plan.txt`. Each successful grant replaces the previous
scope and invalidates open file handles. A failed grant preserves the
current scope. After reopening the guest, the default scope is `/notes`.

Enter `exit` to export the committed image. The source image stays intact.
For a fresh read-only check, boot with `--volume build/dir-copy.raw` and
enter `ls /notes` again.

### Save console changes

Build the console image, create a generation volume, and open a writable copy:

```sh
python3 tools/build.py --console
python3 tools/mkvolume.py --generations build/storage.img
python3 tools/run_qemu.py --volume build/storage.img --export-volume build/saved.img
```

At the prompt, enter `create draft text` to create `state.txt`. Then enter
`write state.txt revised text` to replace it, or `cat state.txt` to read it.
The console can also replace an existing `hello.txt`. Enter `exit` to close
the console and export the verified copy to `build/saved.img`.

The source image stays intact. The export path must be new. Interrupting the
guest discards the temporary copy, even after a guest command reports `Saved`.
To check the exported state from a fresh boot:

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/saved.img
```

Enter `cat state.txt` again to read the committed text.

### Copy a file to state.txt

With a writable generation volume and a source file on that volume, enter
`cp archive.bin state.txt` at the console. The command copies the exact
1–512 source bytes into a new `state.txt`. The input can contain binary data.
The command requires an absent `state.txt` and leaves the source intact.
Use a generation volume without `state.txt` if you already ran the creation
example above. Enter `exit` to export the committed copy.

### Rename or remove a state file

On a writable generation volume, enter `mv state.txt state-backup.txt` to
rename an existing state file. You can rename it back with
`mv state-backup.txt state.txt` if `state.txt` is absent. An existing
destination is preserved. Use `rm state.txt` or `rm state-backup.txt`
to remove either designated file. Other filenames are outside the rename
and removal policy, including `hello.txt`.

Each successful command commits one generation in the guest copy. Enter
`exit` to export it. The previous generation can retain removed bytes
for recovery.

### Native text editor

Enter `edit state.txt` at the `invariant>` prompt to open an existing file.
The editor accepts printable ASCII and horizontal tabs with LF or CRLF
line endings. The document limit is 512 bytes on flat volumes, 4 KiB
on V3 and V4, and 16 KiB on V5.
On an explicitly writable generation volume, it can
save changes to `hello.txt` or `state.txt` on a flat volume, or to an
existing direct file child of the selected writable directory on a typed
volume. Other readable ASCII files open in view-only mode.

| At the `edit>` prompt | Action |
| --- | --- |
| `p` | Print the buffer with line numbers starting at 1 |
| `a [text]` | Append a line. Omit the text for a blank line. |
| `r <line> [text]` | Replace a numbered line. Omit the text to make the line blank. |
| `d <line>` | Delete a numbered line |
| `u` | Undo the last buffered append, replacement, or deletion |
| `w` | Save and return to the console |
| `q` | Discard buffered edits and return to the console |
| `?` | Show command help |

An append or replacement command, including its line number and separators,
can contain up to 4,104 bytes on a typed volume. You can delete a longer
line or replace it with shorter text. A tab displays as four spaces and
is saved as a literal tab.

For the writable console example above, enter `edit state.txt`, then
`r 1 first revision`, `a second line`, and `w`. The save commits a
generation within the guest's temporary copy. Enter `exit` from the console
to export that copy. Empty buffers can be saved on writable typed volumes.
Flat volumes require at least one byte per file.

#### Edit and assemble the V5 example

From `independent/` in the QEMU bundle, start the console with the V5
editor example.

```sh
python3 tools/run_qemu.py --image build/console/invariant-os.img --volume build/examples/v5-native-editor-seed.raw --export-volume build/v5-native-editor-saved.raw
```

Enter `grant /notes`, then `edit /notes/wide.asm`. At the editor prompt,
enter `r 5  mov edi,73` using two spaces before `mov`, then `w`.
Back at the console, enter `run assembler.ivx /notes/wide.asm /notes/wide.ivx`
and `run /notes/wide.ivx`. The edited program exits with status 73.
Enter `exit` to export the saved source and executable.
