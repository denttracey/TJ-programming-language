#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r40.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    echo "Qualifying R40 with $compiler"
    "$compiler" build examples/sqlite_shared_test.tj -O3 -o "$work/shared"
    python3 tests/db/incremental_r40.py "$work/shared"
    python3 tests/db/shared_wal_qualification.py "$work/shared"
    python3 tests/db/wal_stress_r39.py "$work/shared"
    python3 tests/db/wal_sustained_r40.py "$work/shared" --seconds 5
done
