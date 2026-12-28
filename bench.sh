#!/bin/sh
# Compatibility entry point.
exec sh "$(dirname "$0")/scripts/test/bench.sh" "$@"
