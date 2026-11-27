# Android TV Remote for Desktop

I maintain this project independently of [Rex Ackermann’s original Android TV Remote](https://github.com/rexackermann/android-tv-remote).
I rewrote most of the desktop app for two things I wanted: a trackpad that can
point, click, and scroll on NVIDIA Shield TV without ADB, and a Solarized
interface that matches my Linux desktop in both light and dark mode.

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
![Platform: Linux](https://img.shields.io/badge/Platform-Linux-green.svg?style=flat-square)
![Platform: Windows](https://img.shields.io/badge/Platform-Windows-blueviolet.svg?style=flat-square)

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

## 📥 Installation

### 🐧 Linux (System-Wide)

Arch Linux is the primary desktop target. The same installer also works on
other Linux distributions.

1.  **Install System Dependencies**:
    *   **Arch**: `sudo pacman -S --needed python` and `paru -S qt-solarized` (AUR)
    *   **Fedora**: `sudo dnf install python3-devel`
    *   **Ubuntu/Debian**: `sudo apt install python3-dev python3-venv`

2.  **Run the Installer**:
    ```bash
    git clone https://github.com/ragu-manjegowda/android-tv-remote.git
    cd android-tv-remote
    sudo ./scripts/install.sh
    ```

3.  **Launch**:
    Open your app menu and search for **Android TV Remote** or run `android-tv-remote` in terminal.

---

### 🪟 Windows

Run the experience natively on Windows 10/11.

1.  **Prerequisites (One-Line Setup)**:
    Open PowerShell as Administrator and run:
    ```powershell
    winget install Python.Python.3.11 Git.Git
    ```
    *(Restart your terminal after installation to update your PATH).*

2.  **Install & Run**:
    Open PowerShell or Command Prompt:

    ```powershell
    # Clone the repository
    git clone https://github.com/ragu-manjegowda/android-tv-remote.git
    cd android-tv-remote

    # Install the package and its dependencies in an isolated environment
    py -3.11 -m venv build\venv
    .\build\venv\Scripts\python.exe -m pip install .

    # Run the application
    .\build\venv\Scripts\python.exe -m android_tv_remote
    ```

> **Pro Tip**: point a shortcut at the virtual environment's `pythonw.exe` with the argument `-m android_tv_remote` to run without a console window.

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

| Path | Purpose |
| --- | --- |
| `src/android_tv_remote/core/` | Configuration, discovery, and Android TV control |
| `src/android_tv_remote/backends/` | Shield and optional ADB mouse transports |
| `src/android_tv_remote/ui/` | Qt application, Solarized surfaces, and trackpad widget |
| `tests/` | Automated controller, protocol, and desktop UI suites |
| `tools/` | Manual TV exerciser; not installed with the app |
| `scripts/`, `packaging/linux/` | System installer and desktop entry |
| `build/` | Local environment, bytecode, type-checker cache, and distributions |

The exports keep the environment and bytecode under `build/` for this shell.
Declare dependency ranges in `pyproject.toml`. Commit the generated `uv.lock`
so development and CI use the same resolved versions. To install with pip
instead, run `python -m pip install .` from the project root. Normal app settings and
pairing keys remain in `~/.config/android-tv-remote/`, outside the build tree.

---

## 🎮 Usage Guide

The app loads the dark or light stylesheet from Arch's `qt-solarized` package
in `/usr/share/qt-solarized/`. If it isn't installed, the app uses the
matching Solarized stylesheet bundled with the remote. No terminal config is needed.
The desktop palette selects the variant at startup (GTK 3 by default on Linux).
To override it, launch with `QT_SOLARIZED_THEME=light android-tv-remote` or
set the value to `dark`. Sections and cards use distinct background tones;
on composited Linux desktops the gaps between them remain transparent.

The app creates `~/.config/android-tv-remote/config.json` on first launch.
It stores only the last connected IP, paired TVs, trackpad backend, and ADB
executable path. On startup, older files are migrated without resetting your
pairings or changing the credentials in the adjacent `keys/` directory.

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
Select a text field on the TV and type using the remote's keyboard input.

---

## ❓ Troubleshooting

*   **Device Not Found**: Ensure both PC and TV are on the same **Wi-Fi 2.4GHz/5GHz** network. Ethernet connections sometimes block multicast discovery.
*   **Pairing Code Loop**: If the app keeps asking for a code, remove "Linux TV Remote" from your TV's *Settings -> Remotes & Accessories* menu and pair again.

---

## 📄 License & Privacy

**MIT License** © 2025 **Rex Ackermann**

*   **Privacy First**: This application is strictly local. It communicates directly with your TV over LAN. No data is sent to the cloud.


<div align="center">
  <i>Built with ❤️ using Python & PyQt6</i>
</div>
