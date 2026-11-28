#!/usr/bin/env bash
# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Modified by Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

set -euo pipefail

if (( EUID != 0 )); then
    echo "Please run as root (sudo scripts/install.sh)." >&2
    exit 1
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
project_root=$(dirname -- "$script_dir")
venv=/opt/android-tv-remote/venv

python3 -m venv "$venv"
"$venv/bin/python" -m pip install --upgrade "$project_root"
ln -sfn "$venv/bin/android-tv-remote" /usr/local/bin/android-tv-remote
install -Dm644 "$project_root/packaging/linux/android-tv-remote.desktop" \
    /usr/share/applications/android-tv-remote.desktop
install -Dm644 "$project_root/src/ui/icons/android-tv-remote.svg" \
    /usr/share/icons/hicolor/scalable/apps/android-tv-remote.svg
install -Dm644 "$project_root/src/ui/icons/android-tv-remote-light.svg" \
    /usr/share/icons/Solarized-FLAT-Blue/scalable/apps/android-tv-remote.svg
echo "Installed android-tv-remote and its desktop launcher."
