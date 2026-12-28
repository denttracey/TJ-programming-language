#!/bin/sh
# Fixed total work AND task submissions; vary only native worker count.
set -eu
cd "$(dirname "$0")/../.."
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$@"
)
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-scaling.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
unset TJ_DISABLE_GC TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES TJ_DISABLE_TLAB TJ_PARALLEL_TRACE TJ_RUNTIME_PROFILE TJ_POOL_INITIAL_WORKERS
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
mode=${TJ_SCALING_MODE:-fibers}
case "$mode" in fibers) fibers=1;; pthread) fibers=0;; *) echo "Invalid TJ_SCALING_MODE" >&2; exit 2;; esac
printf "Scaling scheduler: %s\n" "$mode"
expected=
for compiler in "$@"; do
    compile_checked "$compiler" build bench/native_managed_parallel.tj -o "$work/bench"
    for workers in 1 2 4 8 16; do
        n=20000
        tasks=32
        if [ "$fibers" = 1 ]; then
            traced=$(TJ_PARALLEL_TRACE=1 TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=$workers TJ_REQUIRE_GC=1 "$work/bench" "$n" "$tasks" 2>&1)
            actual=$(printf '%s\n' "$traced" | grep '^TJ pool workers=' | tail -n 1 | cut -d= -f2)
            [ "$actual" = "$workers" ] || { echo "Unexpected native worker count: $actual (wanted $workers)" >&2; exit 1; }
        fi
        for trial in 1 2 3; do
            printf '%s workers=%s tasks=%s trial=%s ' "$compiler" "$workers" "$tasks" "$trial"
            result=$(TJ_ENABLE_FIBERS=$fibers TJ_POOL_INITIAL_WORKERS=$workers TJ_REQUIRE_GC=1 "$work/bench" "$n" "$tasks")
            echo "$result"
            checksum=${result##*checksum=}
            [ "$checksum" = 200238890 ] || { echo "incorrect global checksum: $checksum" >&2; exit 1; }
            if [ -z "$expected" ]; then expected=$checksum; fi
            [ "$checksum" = "$expected" ] || exit 1
        done
    done
done
