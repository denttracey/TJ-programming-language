#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r36.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    echo "Qualifying $compiler"
    for name in database_r36_test sqlite_concurrent_test database_benchmark; do
        "$compiler" build "examples/$name.tj" -O3 -o "$work/$name"
    done
    "$work/database_r36_test"
    python3 tests/db/concurrent_qualification.py "$work/sqlite_concurrent_test"
    python3 tests/db/benchmark.py "$work/database_benchmark"
done
