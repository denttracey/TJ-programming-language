#!/bin/sh
# Relocatable native GUI application package.
# Usage: package-gui-app.sh executable output-directory-or-.app [--companion executable]
set -eu
[ "$#" -ge 2 ] || { echo 'usage: package-gui-app.sh executable destination [--companion executable]' >&2; exit 2; }
exe=$1; out=$2; shift 2
companion=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --companion) [ "$#" -ge 2 ] && [ -z "$companion" ] || exit 2; companion=$2; shift 2;;
        *) echo "unknown package option: $1" >&2; exit 2;;
    esac
done
[ -f "$exe" ] && [ -x "$exe" ] || { echo 'input must be a compiled executable' >&2; exit 2; }
[ ! -e "$out" ] && [ ! -L "$out" ] || { echo 'destination already exists' >&2; exit 2; }
parent=$(dirname "$out"); [ -d "$parent" ] || { echo 'destination parent must exist' >&2; exit 2; }
work=$(mktemp -d "$parent/.tj-app.XXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
platform=$(uname -s)
case "$platform" in
 Darwin)
    case "$out" in *.app) ;; *) echo 'macOS destination must end in .app' >&2; exit 2;; esac
    name=$(basename "$out" .app)
    # Keep generated XML and executable filename unambiguous.
    case "$name" in ''|*[!A-Za-z0-9_-]*) echo 'use letters, digits, underscore or hyphen for the app name' >&2; exit 2;; esac
    mkdir -p "$work/Contents/MacOS"
    cp "$exe" "$work/Contents/MacOS/$name"
    cat > "$work/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>$name</string>
<key>CFBundleIdentifier</key><string>org.tjlang.$name</string>
<key>CFBundleName</key><string>$name</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>0.1</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
    bindir="$work/Contents/MacOS"
    ;;
 Linux)
    name=app
    cp "$exe" "$work/$name"
    bindir="$work"
    ;;
 *) echo 'GUI packaging supported on Linux and macOS only' >&2; exit 2;;
esac
if [ -n "$companion" ]; then
    [ -f "$companion" ] && [ -x "$companion" ] || { echo 'companion must be executable' >&2; exit 2; }
    companion_name=$(basename "$companion")
    case "$companion_name" in ''|*[!A-Za-z0-9_.-]*) exit 2;; esac
    [ ! -e "$bindir/$companion_name" ] || { echo 'companion name conflicts with application' >&2; exit 2; }
    cp "$companion" "$bindir/$companion_name"
    if [ "$platform" = Darwin ]; then codesign --force --sign - "$bindir/$companion_name"; fi
fi
if [ "$platform" = Darwin ]; then
    plutil -lint "$work/Contents/Info.plist"
    # Local developer signing only. Developer ID/notarization are separate.
    codesign --force --sign - "$work/Contents/MacOS/$name"
    codesign --force --sign - "$work"
    codesign --verify --deep --strict "$work"
fi
mv "$work" "$out"
trap - EXIT
printf 'Packaged %s\n' "$out"
