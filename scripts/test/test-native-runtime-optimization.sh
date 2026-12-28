#!/bin/sh
# Focused regression for the allocator, exact locks, and elastic native pool.
set -eu
cd "$(dirname "$0")/../.."
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$@"
)
unset TJ_DISABLE_GC TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES TJ_DISABLE_TLAB TJ_PARALLEL_TRACE TJ_RUNTIME_PROFILE TJ_POOL_INITIAL_WORKERS
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-runtime-opt.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
for compiler in "$@"; do
    for source in native_managed_parallel_test native_pool_test native_parallel_buffers_test native_parked_io_test; do
        compile_checked "$compiler" build "examples/$source.tj" -o "$work/$source"
        "$work/$source"
        TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$work/$source"
        TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=10 TJ_GC_MIN_BYTES=4096 TJ_DISABLE_TLAB=1 "$work/$source"
    done
    TJ_POOL_INITIAL_WORKERS=2 TJ_PARALLEL_TRACE=1 TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$work/native_pool_test" > "$work/steal.log" 2>&1
    cat "$work/steal.log"
    grep -q 'TJ pool work stealing active' "$work/steal.log"
    TJ_RUNTIME_PROFILE=1 TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$work/native_parked_io_test" > "$work/profile.log" 2>&1
    cat "$work/profile.log"
    grep -q 'TJ profile parked_io calls=1 ' "$work/profile.log"
    compile_checked "$compiler" build bench/native_managed_parallel.tj -o "$work/bench"
    "$work/bench" 5000
    TJ_DISABLE_TLAB=1 "$work/bench" 5000
    TJ_PARALLEL_TRACE=1 "$work/bench" 5000
done
echo 'Native runtime optimization: PASS'
