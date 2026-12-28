#!/bin/sh
# Compatibility entry point.
exec sh "$(dirname "$0")/scripts/build/rebuild-torrent-macos.sh" "$@"
