# Native desktop

The desktop is a separate Invariant OS session for x86-64 QEMU. On
startup, its launcher lists regular root files ending in lowercase `.ivx`
and can open two native application windows at once. The supplied disk
contains Counter and Status. Status displays its process ID and elapsed
desktop session time.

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
| Switch windows | Click a visible window | Press Alt+Tab for the next window or Shift+Alt+Tab for the previous window |
| Browse apps | Click **<** or **>** in the launcher | Focus the launcher and press Left or Right |
| Open the selected app | Click **Open** | Select **Open** with Tab, then press Enter |
| Increment the counter | Click **Add** | Press Space or Enter with the counter focused |
| Close an app | Click **X** | Press Esc with the app focused |
| Exit the desktop after closing both apps | Click **Quit** in the launcher | Focus the launcher, use Tab to select **Quit** if needed, then press Enter |

An orange stripe above the focused window shows where keyboard input goes.
The switch order is launcher, first app slot, then second app slot.
The shortcuts wrap around, skip closed windows, and are ignored while a
window holds a left-button press. Plain Tab selects an action in the
focused launcher.

To open another app, return focus to the launcher and select **Open**
again. Opening Counter twice gives each
instance its own count, starting at zero. A third launch shows **Full**.
**Quit** shows **App open** until all app windows are closed.
The launcher omits the `.ivx` suffix when the filename has a stem.
Longer names wrap across up to four lines. A disk without any
matching root files shows **No app**. The kernel checks the selected
file through its usual launch gate. A valid IVX2 app may request additional
private data pages through the same route.
The desktop requires a GOP display at least 456 pixels wide and PS/2
input. With no GOP display, it reports that the session is unavailable
and exits cleanly.

To exercise the volume launch policy, add `--deny-volume-exec` to the
installer command and use a new disk path. On that image, selecting
**Open** displays **Denied** and the launcher can still quit.

The desktop uses the same installed disk format as the console. For a
text console, build or install the console image and follow the
[native console guide](../README.md#native-console).
