#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r46.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
case "$(uname -s)" in Linux) system_libs="-ldl -lm";; *) system_libs="";; esac
if [ "$#" -eq 0 ]; then
    set -- ./tjc ./tjc-stage2-rebuilt
fi
for compiler in "$@"; do
    echo "Qualifying R46 with $compiler"
    "$compiler" build examples/sqlite_group_test.tj -O3 -o "$work/group"
    sh scripts/build-sqlite3.sh "$compiler" "$work/api"
    clang -Wall -Wextra -Werror -I"$work/api" tests/db/sqlite3_r46_test.c \
        "$work/api/libtjsqlite3.a" -pthread $system_libs -o "$work/client"
    python3 -u tests/db/sqlite_compat_r46.py "$work/client" "$work/group"
done
