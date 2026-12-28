#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r37.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    echo "Qualifying $compiler"
    "$compiler" build examples/database_r37_test.tj -O3 -o "$work/test"
    "$compiler" build examples/database_benchmark_r37.tj -O3 -o "$work/bench"
    python3 tests/db/r37_qualification.py "$work/test"
    python3 tests/db/benchmark_r37.py "$work/bench"
done
