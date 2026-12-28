#!/bin/sh
# Compatibility entry point; default reproducible preview uses -O3.
exec sh "$(dirname "$0")/../scripts/bootstrap/bootstrap.sh" "$@"
