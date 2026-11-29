# Android TV Remote for Desktop

Android TV Remote is a Qt desktop remote for **Arch Linux**.
I independently maintain this **keyboard-driven** rewrite of [Rex Ackermann’s original Android TV Remote](https://github.com/rexackermann/android-tv-remote).
On the Remote tab, use `h`, `j`, `k`, and `l` to navigate TV menus or press `?` for [shortcut help](#keyboard).
I also wanted a trackpad that can point, click, and scroll on NVIDIA Shield TV
without ADB, and a Solarized interface that matches my Linux desktop in both light and dark mode.

<div align="center">
  <img src="assets/preview_remote.png" alt="D-pad and trackpad in Solarized Dark on the left and Solarized Light on the right" width="620" />
</div>

<div align="center">
  <h3>A desktop remote for Android TV, with a native NVIDIA Shield trackpad</h3>
  
  <p>
    <a href="#installation"><strong>Explore the docs »</strong></a>
    <br />
    <br />
    <a href="https://github.com/ragu-manjegowda/android-tv-remote/issues">Report Bug</a>
    ·
    <a href="https://github.com/ragu-manjegowda/android-tv-remote/issues">Request Feature</a>
  </p>
</div>

<div align="center">

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat-square)
![Python: 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg?style=flat-square)
[![Platform: Arch Linux](https://img.shields.io/badge/Platform-Arch_Linux-1793D1.svg?style=flat-square)](https://aur.archlinux.org/packages/android-tv-remote-git)

</div>

---

## 📸 Gallery

Each preview combines the same screen in **Solarized Dark** (left) and
**Solarized Light** (right) along a diagonal.

<div align="center">
  <img src="assets/preview_devices.png" alt="Devices: discovered TVs in dark and light themes" width="260" />
  <img src="assets/preview_remote.png" alt="Remote: navigation and playback controls in dark and light themes" width="260" />
  <img src="assets/preview_settings.png" alt="Settings: connection and pairing controls in dark and light themes" width="260" />
</div>

## ✨ Features

*   **🚀 Zero-Config Connection**: Automatically finds Android TVs on your Wi-Fi using standard Google protocols.
*   **Trackpad**: Slide to move the TV cursor freely, tap to click a link, or scroll with two fingers.
*   **D-pad**: Use the separate arrows and OK button to navigate TV menus without a mouse.
*   **⌨️ Real-Time Keyboard**: Type on your desktop keyboard and watch it appear instantly on the TV.
*   **Solarized interface**: Distinct section and card backgrounds, visible button borders, and transparent gaps on composited Linux desktops.

---

## Installation

Install [`android-tv-remote-git`](https://aur.archlinux.org/packages/android-tv-remote-git)
from the Arch User Repository (AUR). With `paru`:

```sh
paru -S android-tv-remote-git
android-tv-remote
```

You can also launch **Android TV Remote** from your application menu. The
[`PKGBUILD`][pkgbuild] builds from GitHub’s `main` branch. Use
`paru -Syu --devel` to pick up new commits even when the recipe hasn’t changed.

**Optional dependencies:** Install `qt-solarized` to use the system Solarized
stylesheets; the app includes both variants if you don’t. Install `android-tools`
only if you select the ADB mouse backend. Neither is required for the Shield trackpad.

**Uninstall:** `sudo pacman -R android-tv-remote-git` removes all files shipped
by the package, including the launcher and bundled themes. It leaves your settings
and pairing keys in `~/.config/android-tv-remote/`; remove that directory yourself
only if you want to forget your paired TVs.

**Other Linux distributions:** Arch Linux is the supported target. Use the
[AUR recipe][pkgbuild] as a reference for dependencies, build steps, and file
locations. You’ll need to build, install, and maintain the app on your distribution.

[pkgbuild]: https://aur.archlinux.org/cgit/aur.git/tree/PKGBUILD?h=android-tv-remote-git

---

## Development

From the project root on Linux, use uv directly:

```sh
export UV_PROJECT_ENVIRONMENT=build/venv
export PYTHONPYCACHEPREFIX="$PWD/build/pycache"
uv sync --locked
uv run --locked android-tv-remote
uv run --locked python -m unittest discover -s tests -t .
uv build --out-dir build/dist
```

To run just the controller tests, use `uv run --locked python -m unittest tests.test_controller`.
On a headless Linux machine, prefix the test command with `xvfb-run -a`
to exercise X11 pointer capture. Automated tests do not need a TV.

When changing how shortcuts switch modes, update the transition table in
`src/ui/input_state.py`. Its tests exercise the transitions without Qt; desktop
tests check that the focus and mouse grab follow those transitions.

| Path | Purpose |
| --- | --- |
| `src/core/` | Configuration, discovery, and Android TV control |
| `src/backends/` | Shield and optional ADB mouse transports |
| `src/ui/` | Qt application, Solarized surfaces, and trackpad widget |
| `tests/` | Automated controller, protocol, and desktop UI suites |
| `tools/` | Manual TV exerciser; not installed with the app |
| `scripts/`, `packaging/linux/` | System installer and desktop entry |
| `build/` | Local environment, bytecode, type-checker cache, and distributions |

Setuptools maps `src/` to the installed `android_tv_remote` package, so
`src/ui/` is imported as `android_tv_remote.ui`. Use `uv sync` for an
editable checkout rather than adding `src/` to `PYTHONPATH`.
The exports keep the environment and bytecode under `build/` for this shell.
Declare dependency ranges in `pyproject.toml`. Commit the generated `uv.lock`
so development and CI use the same resolved versions. Normal app settings and
pairing keys remain in `~/.config/android-tv-remote/`, outside the build tree.

---

## 🎮 Usage Guide

The app loads the dark or light stylesheet from Arch's `qt-solarized` package
in `/usr/share/qt-solarized/`. If it isn't installed, the app uses the
matching Solarized stylesheet bundled with the remote. No terminal config is needed.
By default, the remote follows the system Qt color scheme. When Qt reports a
change, the open window and its task-list icon switch together without a
restart. The launcher looks up its icon independently: Solarized-FLAT-Blue
gets the light artwork, and themes without their own icon use the hicolor
fallback. To keep the window on one variant, launch with
`QT_SOLARIZED_THEME=light android-tv-remote` or set the value to `dark`.
Passing either Solarized stylesheet explicitly with `-stylesheet` also keeps
that variant fixed.
To use your own copies of the stylesheets, set
`QT_SOLARIZED_DIR` to the directory containing `solarized-dark.qss` and
`solarized-light.qss`. Sections and cards use distinct background tones;
on composited Linux desktops the gaps between them remain transparent.

The app creates `~/.config/android-tv-remote/config.json` on first launch.
It stores the last connected IP, paired TVs, trackpad backend, ADB executable
path, and keyboard shortcuts. On startup the app merges missing settings
from the [shipped defaults](src/core/config.json) into your existing file.
It preserves your bindings, disabled actions, and pairings, and never installs
a package-owned file over your config or the adjacent `keys/` directory.

**Devices** shows discovered TVs and supports connecting by IP. Activate a TV
card to connect, or select it to re-pair. **Remote** groups Navigation, Power
& channels, Volume, Playback, and Keyboard input into sections. **Settings**
shows the remote and trackpad connection states separately. Clearing all TV
remote pairings requires confirmation and does not clear Shield trackpad pairings.

### Trackpad
> **Compatibility:** We have verified the trackpad only on NVIDIA Shield TV
> using native PIN pairing. Other Android TV devices are untested. You can
> leave **Network debugging** off when using the Shield trackpad.

In **Remote → Navigation**, the D-pad, Back, Home, and Menu are on the left.
The **Trackpad** on the right controls the TV cursor, not the selection
highlight. On X11, click the pad once to take control (this first click does
not click anything on the TV). Slide one finger on your laptop trackpad to
move the cursor in any direction without holding a button. Tap or click to
open a link, use two fingers to scroll, and press **Esc** to return control
to the desktop. On Wayland, drag across the pad to move and tap to click.
To use the separate **Left click** or **Right click** button below the pad on
X11, press **Esc** first. The TV cursor stays where you left it.

**NVIDIA Shield:** No ADB, Developer options, or Network debugging needed.
Connect to the TV, select **Pair trackpad**, then enter the PIN displayed on
the Shield. This one-time pairing is separate from Android TV Remote pairing.
The app remembers the Shield and uses its native remote service over the LAN.
To pair a replacement Shield at the same IP, first verify the TV, then use
**Settings → Pairing & recovery → Forget trackpad**.

**Other Android TVs:** The D-pad, keyboard, and media buttons do not need ADB.
If your TV does not offer the Shield service but supports Android's `hid`
command, you can explicitly select the older mouse backend by setting
`"trackpad_backend": "adb"` in `~/.config/android-tv-remote/config.json` and
restarting the app. Only that optional backend needs the desktop `adb` tool,
**Network debugging** enabled on the TV, and approval of the debugging prompt.

### Keyboard

On the **Remote** tab, press **?** or **F1** by default to open the **Shortcuts** card
below Keyboard input. The Navigation header shows the current mode.
Menu, media keys, and Alt+F4 keep their local behavior.

| Keys | Action |
| --- | --- |
| H / J / K / L | D-pad left / down / up / right |
| Ctrl+M or F2 | Enter pointer mode when the trackpad is ready |
| H / J / K / L in pointer mode | Move the TV cursor; hold to repeat, or add Shift for 4× larger steps |
| Ctrl+B / Ctrl+F in pointer mode | Scroll up / down one wheel notch; hold to keep scrolling |
| Space in pointer mode | Left-click once |
| Space in D-pad mode | Toggle TV play/pause once per press |
| Ctrl+B or Page Up in D-pad mode | CH + (send Page Up to the TV) |
| Ctrl+F or Page Down in D-pad mode | CH − (send Page Down to the TV) |
| `/` in D-pad mode | Send Android Search; while typing, enter a literal slash |
| `*` in D-pad mode | Send Bookmark once; the TV app decides whether to mark a favourite |
| `f` in D-pad mode | Send Android's [fullscreen key](https://developer.android.com/reference/android/view/KeyEvent#KEYCODE_FULLSCREEN) to the current TV app (Android 16 / API 36+); not all apps support it |
| Ctrl+K / Ctrl+J | Volume down / up; Ctrl+H and Ctrl+L are unassigned |
| m (no modifier) | Toggle mute |
| I | Type in the focused TV field from D-pad or pointer mode |
| Esc or `Ctrl+[` | While typing, return to the previous mode; from pointer mode, return to D-pad; from D-pad, send TV Back |
| Backspace | Send TV Back once per press in D-pad or pointer mode without leaving the mode. While typing, delete the preceding character. |
| Home | D-pad: open the Android TV home screen. In Keyboard input, move to the start of the locally typed text. |
| Arrow keys | Move the D-pad |
| Enter / Return | D-pad: TV OK. Pointer or typing: send Android Enter (e.g. Go in a browser). |

Pointer shortcuts are the same whether you enter with **Ctrl+M** / **F2** or click
the trackpad to capture the desktop mouse. Capture also sends mouse motion to the TV.

For example, click the TV browser’s address bar, press **i**, then type or paste
the URL (**Ctrl+V**, **Ctrl+Shift+V**, or the **Paste** button). Text is sent
as you enter it. Press **Enter**, or click **Enter** beside the field, to send
the Android keyboard Enter key. The TV app decides whether that means Go,
Search, or Done. **Esc** returns to the pointer (or D-pad if you started there).

**Keyboard input** shows what you entered on this laptop. Click within it or
use the arrow keys, Backspace, and Delete to edit without resending the whole
line. It is not a copy of the TV field: pre-existing text and changes made by
another remote are not shown. Moving the caret past the known text, submitting,
or leaving typing mode clears the local display, not the TV field.

If a paste appears on the laptop but not on the TV, click the TV field again
and try a short word. To check whether the phone remote makes a difference,
try that same field with the phone app disconnected, then connected. The local
display confirms what you entered, not that the TV accepted it.

#### Customize shortcuts

Close the app, edit the `keymaps` section in
`~/.config/android-tv-remote/config.json`, then reopen it. The **Shortcuts**
card shows your active bindings. Each action takes a list of single Qt key
combinations; multiple entries are aliases. For example, this adds **P** as
a second play/pause key and disables mute without changing pointer clicks:

```json
{
    "keymaps": {
        "media_play_pause": ["Space", "P"],
        "volume_mute": []
    }
}
```

Missing actions gain their defaults; an existing list (even `[]`) is never
replaced or appended to. Delete an action to restore its default. A key can
do different things in different modes. Within one mode, the first binding
wins, so a newly shipped default cannot take over an existing shortcut.
The exit action (`escape`) takes priority so you can always release the
pointer. Invalid or conflicting shortcuts are skipped and logged.

---

## ❓ Troubleshooting

**Logs:** Launch the remote from the desktop menu, then follow its log with
`journalctl --user -t android-tv-remote -f`. Use
`journalctl --user -t android-tv-remote -b -p warning` to see warnings and
errors from this boot. The package does not install or enable a user service.
If you run your own unit, `journalctl --user -u android-tv-remote.service`
shows that unit’s output. Running `android-tv-remote` directly in a terminal
writes to stderr; use `systemd-cat -t android-tv-remote android-tv-remote`
to send that launch to the journal instead.

The app formats and writes Python log messages on a background thread and
flushes them on normal exit. Routine key presses and pointer movement are
not logged at the default level.

*   **Device Not Found**: Ensure both PC and TV are on the same **Wi-Fi 2.4GHz/5GHz** network. Ethernet connections sometimes block multicast discovery.
*   **Pairing Code Loop**: If the app keeps asking for a code, remove "Linux TV Remote" from your TV's *Settings -> Remotes & Accessories* menu and pair again.

---

## 📄 License & Privacy

Under the [MIT License](LICENSE):

- Original project: © 2025 **Rex Ackermann**.
- Fork contributions: © 2026 **Ragu Manjegowda** ([@ragu-manjegowda](https://github.com/ragu-manjegowda)), including the current gallery screenshots and bundled configuration.

The bundled `qt-solarized` stylesheets retain [their original license](src/ui/themes/LICENSE).

*   **Privacy First**: This application is strictly local. It communicates directly with your TV over LAN. No data is sent to the cloud.


<div align="center">
  <i>Built with ❤️ using Python & PyQt6</i>
</div>
