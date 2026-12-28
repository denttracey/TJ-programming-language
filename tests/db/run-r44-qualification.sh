#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-r44.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
case "$(uname -s)" in Linux) system_libs="-ldl -lm";; *) system_libs="";; esac
for compiler in ./tjc ./tjc-stage2-rebuilt; do
    stem=${compiler#./}
    echo "Qualifying R44 with $compiler"
    "$compiler" build examples/sqlite_rollback_test.tj -O3 -o "$work/rollback"
    python3 tests/db/sqlite_compat_r44.py "$work/rollback"
    sh scripts/build-sqlite3.sh "$compiler" "$work/api"
    clang -Wall -Wextra -Werror -I"$work/api" tests/db/sqlite3_api_test.c \
        "$work/api/libtjsqlite3.a" -pthread $system_libs -o "$work/api-client"
    "$work/api-client" "$work/$stem.db"
    TJ_GC_STRESS=10 "$work/api-client" "$work/$stem-stress.db"
    python3 - "$work/$stem.db" <<'PY'
import sqlite3
import sys
with sqlite3.connect(sys.argv[1]) as db:
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert db.execute("SELECT id,hex(data),number FROM data ORDER BY id").fetchall() == [
        (-9223372036854775808, "6100FF7A", -2.5),
        (2, "", 0.0),
    ]
print("Upstream SQLite reads the database written through TJ's C API: PASS")
PY
done
