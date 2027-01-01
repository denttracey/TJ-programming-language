#!/bin/sh
# Verify normal automatic GC plus targeted cross-thread collection stress.
set -eu
cd "$(dirname "$0")/../.."
unset TJ_PATH TJ_DISABLE_GC TJ_REQUIRE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES TJ_DISABLE_NATIVE_TYPES
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-language.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
for stage in 0 2; do
    if [ "$stage" = 0 ]; then compiler=./tjc; else compiler=./tjc-stage2-rebuilt; fi
    "$compiler" build examples/native_tasks_test.tj -o "$work/tasks$stage"
    "$work/tasks$stage"
    TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$work/tasks$stage"
    "$compiler" build bench/native_array_growth.tj -o "$work/array$stage"
    "$work/array$stage"
    for opt in -O0 -O1 -O2 -O3; do
        "$compiler" build examples/hello.tj "$opt" -o "$work/hello"
        test "$("$work/hello")" = 'Hello from TJ!'
    done
    cat > "$work/invalid.tj" <<'TJ'
import "native/concurrency"
fn bad(n: int) -> string:
    return "wrong"
fn main():
    spawn(bad, 1)
TJ
    if "$compiler" check "$work/invalid.tj"; then echo 'invalid task signature accepted' >&2; exit 1; fi
    cat > "$work/import.tj" <<'TJ'
import "lib/gui"
fn main():
    println("standard library found")
TJ
    "$compiler" check "$work/import.tj"
done
go test ./internal/tj -run '^TestVMQueuedTasksAndRoots$'
echo 'TJ language/runtime preview: PASS'
