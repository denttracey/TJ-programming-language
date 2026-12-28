#!/bin/sh
# Compatibility entry point.
exec sh "$(dirname "$0")/../scripts/bootstrap/generate.sh" "$@"
