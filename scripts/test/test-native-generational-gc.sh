#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
exec python3 tests/native_generational_gc.py "$@"
