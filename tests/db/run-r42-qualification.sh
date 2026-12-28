#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r42.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    echo "Qualifying R42 with $compiler"
    "$compiler" build examples/sqlite_sql_test.tj -O3 -o "$work/sql"
    python3 tests/db/sqlite_compat_r42.py "$work/sql"
    "$compiler" build examples/yaml_only_test.tj -O3 -o "$work/yaml"
    "$work/yaml"
done
