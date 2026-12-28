#!/bin/sh
# Dynamic handles, blocked I/O and explicitly yielding task migration.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-coordination.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
${CC:-clang} -O2 -pthread tests/native_blocking_pool_unit.c -lm -o "$work/blocking-pool-unit"
python3 tests/run_bounded.py --timeout 15 -- "$work/blocking-pool-unit"
for compiler in "$@"; do
 for fixture in native_dynamic_sync_test native_blocking_io_test native_tasks_test native_migration_test; do
  python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build "examples/$fixture.tj" -o "$work/program"
  for mode in fiber1 fiber4 pthread; do
   case "$mode" in fiber1) fibers=1;workers=1;; fiber4) fibers=1;workers=4;; pthread) fibers=0;workers=4;; esac
   rm -f "$work/file" "$work/file.release" "$work/file.started"
   TJ_ENABLE_FIBERS=$fibers TJ_POOL_INITIAL_WORKERS=$workers TJ_BLOCKING_WORKERS=2 TJ_GC_STRESS_EVERY=100 TJ_REQUIRE_GC=1 python3 tests/run_bounded.py --timeout 30 -- "$work/program" "$work/file"
  done
  if [ "$fixture" = native_migration_test ]; then
   observed=0
   for trial in 1 2 3 4 5; do
    TJ_ENABLE_FIBERS=1 TJ_MIGRATE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=4 TJ_GC_STRESS_EVERY=1 TJ_PARALLEL_TRACE=1 TJ_REQUIRE_GC=1 python3 tests/run_bounded.py --timeout 30 -- "$work/program" > "$work/migration" 2>&1 || { cat "$work/migration"; exit 1; }
    cat "$work/migration"
    if grep -q 'TJ lightweight task migration active' "$work/migration"; then observed=1; break; fi
   done
   [ "$observed" = 1 ] || { echo 'No actual migration observed in five trials' >&2; exit 1; }
  fi
 done
 python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build examples/native_blocking_socket_test.tj -o "$work/socket"
 python3 tests/native_blocking_socket.py "$work/socket"
done
echo 'TJ runtime coordination matrix: PASS'
