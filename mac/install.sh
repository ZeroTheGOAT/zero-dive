#!/bin/bash
# Sets up ZeroDive on a Mac. Paste this one line into Terminal:
#   curl -fsSL https://raw.githubusercontent.com/ZeroTheGOAT/zero-dive/main/mac/install.sh | bash
# Everything goes into the folder ZeroDive in your home folder, and the app into Applications. Run it again to update.
# To remove ZeroDive, put both in the Trash.
# ZERODIVE_REF: another branch. ZERODIVE_DIR: another folder. ZERODIVE_NO_START=1: do not open it at the end.
set -euo pipefail

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\n\033[1;31m%s\033[0m\n' "$1" >&2; exit 1; }

main() {
    [ "$(uname -s)" = Darwin ] || fail "This is for a Mac. For Windows, see the README."
    [ "$(id -u)" != 0 ] || fail "Please run this without sudo."
    local version chip here folder app
    version=$(sw_vers -productVersion | cut -d. -f1)
    chip=$(uname -m)
    [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = 0 ] || chip=arm64
    if [ "$chip" = arm64 ]; then
        [ "$version" -ge 14 ] || fail "ZeroDive needs macOS 14 or newer. You can update in System Settings > General > Software Update."
    else
        [ "$version" -ge 13 ] || fail "ZeroDive needs macOS 13 or newer. You can update in System Settings > General > Software Update."
    fi

    # Started from a copy of the project: use that copy. Otherwise download it.
    here=""
    if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
        here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
        [ -f "$here/zerodive/mac.py" ] || here=""
    fi
    if [ -n "$here" ]; then
        folder=$here
    else
        folder=${ZERODIVE_DIR:-$HOME/ZeroDive}
        say "1 of 3: Downloading ZeroDive"
        mkdir -p "$folder"
        # Your keys and settings (.env and window.json) are not part of the download, so they stay.
        curl -fL --progress-bar "https://codeload.github.com/ZeroTheGOAT/zero-dive/tar.gz/${ZERODIVE_REF:-main}" | tar -xz -C "$folder" --strip-components 1
    fi
    cd "$folder"
    mkdir -p logs

    say "2 of 3: Getting what it needs (about 3 minutes)"
    export UV_PYTHON_INSTALL_DIR="$folder/.python"
    if [ ! -x .uv/uv ]; then
        curl -fsSL https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$folder/.uv" sh >/dev/null
    fi
    [ -x .venv/bin/python ] || .uv/uv venv --quiet --managed-python --python 3.13 .venv
    .uv/uv pip install --quiet --python .venv/bin/python -r requirements.txt

    say "3 of 3: Making the app"
    app=/Applications/ZeroDive.app
    if [ ! -w /Applications ]; then
        mkdir -p "$HOME/Applications"
        app=$HOME/Applications/ZeroDive.app
    fi
    # macOS ties your permissions to exactly this app, so an existing one that still fits is left alone.
    if [ "$(cat "$app/Contents/Resources/folder.txt" 2>/dev/null || true)" != "$folder" ]; then
        make_app "$app" "$folder"
    fi

    say "ZeroDive is ready."
    echo "It is in your Applications folder: $app"
    echo "The first time, macOS asks you to allow Accessibility, Screen Recording and the microphone. ZeroDive opens the right page for you."
    [ "${ZERODIVE_NO_START:-}" = 1 ] || open "$app"
}

make_app() {
    local app=$1 folder=$2 work plist
    if [ -e "$app" ]; then
        [ -f "$app/Contents/Resources/folder.txt" ] || fail "$app is something else. Move it away first, then run this again."
        rm -rf "$app"
    fi
    work=$(mktemp -d)
    # The folder is read from a file in the app, so that its name needs no quoting here.
    cat > "$work/app.applescript" <<'END'
global running_as

on run
	launch_it()
end run

on launch_it()
	set me_ to quoted form of POSIX path of (path to me)
	set running_as to do shell script "cd \"$(cat " & me_ & "/Contents/Resources/folder.txt)\" && { ZERODIVE_APP=1 PYTHONUTF8=1 nohup .venv/bin/python -m zerodive >> logs/app.log 2>&1 < /dev/null & echo $!; }"
end launch_it

on idle
	try
		do shell script "kill -0 " & running_as
	on error
		quit
	end try
	return 1
end idle

on quit
	try
		do shell script "kill " & running_as
	end try
	continue quit
end quit
END
    osacompile -s -o "$work/ZeroDive.app" "$work/app.applescript"
    printf '%s' "$folder" > "$work/ZeroDive.app/Contents/Resources/folder.txt"
    plist=$work/ZeroDive.app/Contents/Info.plist
    set_key() { plutil -replace "$1" "$2" "$3" "$plist"; }
    set_key CFBundleIdentifier -string io.github.zerothegoat.zerodive
    set_key CFBundleName -string ZeroDive
    set_key CFBundleDisplayName -string ZeroDive
    set_key LSUIElement -bool true
    set_key NSMicrophoneUsageDescription -string "ZeroDive listens to what you ask it to do."
    if .venv/bin/python -c 'import sys; from PIL import Image; im = Image.open("zerodive/zerodive.ico").convert("RGBA"); im.resize((512, 512), Image.Resampling.LANCZOS).save(sys.argv[1])' "$work/zerodive.icns"; then
        cp "$work/zerodive.icns" "$work/ZeroDive.app/Contents/Resources/zerodive.icns"
        rm -f "$work/ZeroDive.app/Contents/Resources/applet.icns" "$work/ZeroDive.app/Contents/Resources/Assets.car"
        plutil -remove CFBundleIconName "$plist" 2>/dev/null || true
        set_key CFBundleIconFile -string zerodive
    fi
    # An applet writes its variables into itself, which would break its signature and with it the permissions.
    chmod a-w "$work/ZeroDive.app/Contents/Resources/Scripts/main.scpt"
    codesign --force --sign - "$work/ZeroDive.app" 2>/dev/null
    mv "$work/ZeroDive.app" "$app"
    rm -rf "$work"
}

main "$@"
