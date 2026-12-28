#!/usr/bin/env sh
# Build the static C API and public header without linking upstream SQLite.
set -eu
root=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
compiler=${1:-"$root/tjc"}
output=${2:-"$root/build/sqlite3"}
case "$compiler" in /*) ;; *) compiler="$PWD/$compiler";; esac
mkdir -p "$output"
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-sqlite3.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
export TJ_PATH="$root" TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
"$compiler" emit-ir "$root/lib/sqlite3/bridge.tj" -o "$work/bridge.ll"
# The TJ source entry points are retained for embedding. Give the unused
# executable wrapper internal linkage so an embedding program owns main.
sed 's/^define i32 @main(/define internal i32 @tj_sqlite_unused_main(/' "$work/bridge.ll" > "$work/library.ll"
clang -O2 -fPIC -c "$work/library.ll" -o "$work/bridge.o"
clang -O2 -fPIC -pthread -I"$root/runtime" -c "$root/lib/sqlite3/adapter.c" -o "$work/adapter.o"
ar rcs "$work/libtjsqlite3.a" "$work/adapter.o" "$work/bridge.o"
cp "$root/lib/sqlite3/sqlite3.h" "$output/sqlite3.h"
mv "$work/libtjsqlite3.a" "$output/libtjsqlite3.a"
