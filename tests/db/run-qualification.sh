#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-db-qualification.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    for name in sqlite_inspect sqlite_query sqlite_snapshot sqlite_session_test redis_server redis_persistence_test redis_test; do
        "$compiler" build "examples/$name.tj" -O3 -o "$work/$name"
    done
    "$work/redis_test"
    python3 tests/db/compatibility.py \
      --sqlite-reader "$work/sqlite_inspect" --sqlite-query "$work/sqlite_query" \
      --sqlite-snapshot "$work/sqlite_snapshot" --sqlite-session "$work/sqlite_session_test" \
      --redis-server "$work/redis_server" --redis-aof "$work/redis_persistence_test"
done
