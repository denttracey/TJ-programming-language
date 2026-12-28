#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-pager-qualification.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    echo "Qualifying $compiler"
    "$compiler" build examples/sqlite_tree_test.tj -O3 -o "$work/tree"
    "$compiler" build examples/sqlite_wal_test.tj -O3 -o "$work/wal"
    python3 tests/db/tree_qualification.py "$work/tree"
    python3 tests/db/wal_qualification.py "$work/wal"
done
