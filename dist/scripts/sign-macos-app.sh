#!/bin/sh
# Optional Developer ID signing; notarization only with an explicit profile.
set -eu
[ "$(uname -s)" = Darwin ] || { echo 'macOS required' >&2; exit 2; }
[ "$#" -eq 2 ] || [ "$#" -eq 4 ] || { echo 'usage: sign-macos-app.sh App.app "Developer ID Application: ..." [--notary-profile PROFILE]' >&2; exit 2; }
app=$1; identity=$2; shift 2
case "$app" in *.app) ;; *) exit 2;; esac
[ -d "$app/Contents/MacOS" ] && [ -f "$app/Contents/Info.plist" ] || exit 2
[ -n "$identity" ] && [ "$identity" != - ] || { echo 'Developer ID identity required' >&2; exit 2; }
profile=
if [ "$#" -ne 0 ]; then
    [ "$1" = --notary-profile ] && [ -n "$2" ] || exit 2
    profile=$2
fi
plutil -lint "$app/Contents/Info.plist"
# Sign inner code explicitly, then the application. No blanket --deep signing
# and no automatic weakening of hardened runtime library validation.
if [ -d "$app/Contents/Resources" ]; then
    find "$app/Contents/Resources" -type f -name '*.dylib' -exec sh -c 'identity=$1; shift; for f do codesign --force --timestamp --options runtime --sign "$identity" "$f" || exit 1; done' sh "$identity" {} +
fi
find "$app/Contents/MacOS" -type f -exec sh -c 'identity=$1; shift; for f do codesign --force --timestamp --options runtime --sign "$identity" "$f" || exit 1; done' sh "$identity" {} +
codesign --force --timestamp --options runtime --sign "$identity" "$app"
codesign --verify --deep --strict --verbose=2 "$app"
if [ -n "$profile" ]; then
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    trap 'exit 1' HUP INT TERM
    ditto -c -k --keepParent "$app" "$work/submission.zip"
    xcrun notarytool submit "$work/submission.zip" --keychain-profile "$profile" --wait
    xcrun stapler staple "$app"
    xcrun stapler validate "$app"
fi
