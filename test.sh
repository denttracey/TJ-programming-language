#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec sh scripts/test/run.sh "$@"
