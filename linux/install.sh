#!/bin/bash
# Sets up ZeroDive on Ubuntu, or another Linux with the GNOME desktop. Paste this one line into a terminal:
#   wget -qO- https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/linux/install.sh | bash
# Everything goes into the folder ZeroDive in your home folder. Run it again to update. docs/linux.md tells how to remove it.
# ZERODIVE_REF: another branch. ZERODIVE_DIR: another folder. ZERODIVE_NO_START=1: do not open it at the end.
set -euo pipefail

ID=zerodive@zerothegoat.github.io
PACKAGES=(python3-venv python3-tk python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-atspi-2.0 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0
          gstreamer1.0-pipewire gstreamer1.0-plugins-base libportaudio2 speech-dispatcher zenity wget)

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\n\033[1;31m%s\033[0m\n' "$1" >&2; exit 1; }

main() {
    [ "$(uname -s)" = Linux ] || fail "This is for Linux. For Windows and Mac, see the README."
    [ "$(id -u)" != 0 ] || fail "Please run this without sudo."
    local here folder version data missing=()
    version=$(gnome-shell --version 2>/dev/null | grep -oE '[0-9]+' | head -n 1 || true)
    [ -n "$version" ] || fail "ZeroDive needs the GNOME desktop, which Ubuntu has. Others are not supported yet."
    [ "$version" -ge 46 ] || fail "ZeroDive needs GNOME 46 or newer (Ubuntu 24.04). Yours is $version."

    say "1 of 4: Programs it needs"
    if command -v dpkg-query >/dev/null; then
        for p in "${PACKAGES[@]}"; do
            [ "$(dpkg-query -W -f '${db:Status-Status}' "$p" 2>/dev/null || true)" = installed ] || missing+=("$p")
        done
        if [ "${#missing[@]}" -gt 0 ]; then
            echo "Ubuntu asks for your password to install: ${missing[*]}"
            sudo apt-get update -qq </dev/null
            sudo apt-get install -y -qq "${missing[@]}" </dev/null >/dev/null
        fi
    else
        echo "This is not Ubuntu or Debian. Install what your system calls: ${PACKAGES[*]}"
    fi
    /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || fail "ZeroDive needs Python 3.12 or newer."

    # Started from a copy of the project: use that copy. Otherwise download it.
    here=""
    if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
        here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
        [ -f "$here/zerodive/linux.py" ] || here=""
    fi
    if [ -n "$here" ]; then
        folder=$here
    else
        folder=${ZERODIVE_DIR:-$HOME/ZeroDive}
        say "2 of 4: Downloading ZeroDive"
        mkdir -p "$folder"
        # Your keys and settings (.env and window.json) are not part of the download, so they stay.
        wget -qO- "https://codeload.github.com/ZeroTheGOAT/zero-dive/tar.gz/${ZERODIVE_REF:-main}" | tar -xz -C "$folder" --strip-components 1
    fi
    cd "$folder"

    say "3 of 4: Getting its parts (a few minutes)"
    # The system's own Python, because GNOME's libraries come with that one.
    [ -x .venv/bin/python ] || /usr/bin/python3 -m venv --system-site-packages .venv
    .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

    say "4 of 4: Telling GNOME about it"
    data=${XDG_DATA_HOME:-$HOME/.local/share}
    mkdir -p "$data/gnome-shell/extensions/$ID" "$data/applications" "$data/icons/hicolor/256x256/apps"
    cp "linux/$ID/"* "$data/gnome-shell/extensions/$ID/"
    .venv/bin/python - "$ID" "$folder" "$data" <<'END'
import sys
from pathlib import Path

from gi.repository import Gio
from PIL import Image

extension, folder, data = sys.argv[1], sys.argv[2], Path(sys.argv[3])
shell = Gio.Settings.new("org.gnome.shell")
on = shell.get_strv("enabled-extensions")
if extension not in on:
    shell.set_strv("enabled-extensions", [*on, extension])
shell.set_strv("disabled-extensions", [x for x in shell.get_strv("disabled-extensions") if x != extension])
shell.set_boolean("disable-user-extensions", False)
Gio.Settings.new("org.gnome.desktop.interface").set_boolean("toolkit-accessibility", True)        # apps then tell the names of their buttons
Gio.Settings.sync()
icon = data / "icons/hicolor/256x256/apps/io.github.zerothegoat.ZeroDive.png"
Image.open("zerodive/zerodive.ico").convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS).save(icon)
start = f"{folder}/linux/start.sh"
for sign in '\\"`$':                       # quoted as the rules for these files want it, and every backslash once more
    start = start.replace(sign, "\\" + sign)
start = start.replace("\\", "\\\\").replace("%", "%%")
(data / "applications/io.github.zerothegoat.ZeroDive.desktop").write_text(f"""[Desktop Entry]
Type=Application
Name=ZeroDive
Comment=Tell your PC what to do
Exec=bash "{start}"
Icon=io.github.zerothegoat.ZeroDive
Terminal=false
Categories=Utility;
StartupNotify=false
""", "utf-8")
END
    if command -v update-desktop-database >/dev/null; then update-desktop-database -q "$data/applications" || true; fi

    if gdbus call --session --dest io.github.zerothegoat.ZeroDive.Shell --object-path /io/github/zerothegoat/ZeroDive/Shell \
            --method io.github.zerothegoat.ZeroDive.Shell.Copied >/dev/null 2>&1; then
        say "ZeroDive is ready."
        echo "You find it in the app overview. After an update, log out and in again, so that GNOME uses the new version too."
        [ "${ZERODIVE_NO_START:-}" = 1 ] || (setsid bash linux/start.sh &) >/dev/null 2>&1
    else
        say "Almost ready: please log out and in again once."
        echo "GNOME takes up a new extension only then. After that, press the Super key and type ZeroDive."
    fi
}

main "$@"
