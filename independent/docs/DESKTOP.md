# Native desktop

The desktop is a separate Invariant OS session for x86-64 QEMU. Its
launcher opens one native application window at a time. The supplied
disk contains `/counter.ivx`, an IVX1 app that draws its own counter.

Run these commands from `independent/` on macOS with the usual
[host prerequisites](../README.md#host-tools).

```sh
mkdir -p build
python3 tools/install.py --desktop build/desktop.raw
python3 tools/run_qemu.py --installed-disk build/desktop.raw --display
```

Choose a new output path for the raw disk. Use the QEMU window to interact
with the desktop. Rendering and input were verified at 1280×800.

| Action | Pointer | Keyboard |
| --- | --- | --- |
| Open the counter | Click **Count** in the launcher | Focus the launcher, select **Count** with Tab, then press Enter |
| Increment the counter | Click **Add** | Press Space or Enter with the counter focused |
| Close the counter | Click **X** | Press Esc with the counter focused |
| Exit the desktop | Click **Quit** in the launcher | Focus the launcher, select **Quit** with Tab, then press Enter |

Click a window to focus it. Reopening the counter starts it at zero.
The desktop requires a GOP display and PS/2 input. With no GOP display,
it reports that the session is unavailable and exits cleanly.

To exercise the volume launch policy, add `--deny-volume-exec` to the
installer command and use a new disk path. On that image, selecting
**Count** displays **Denied** and the launcher can still quit.

The desktop uses the same installed disk format as the console. For a
text console, build or install the console image and follow the
[native console guide](../README.md#native-console).
