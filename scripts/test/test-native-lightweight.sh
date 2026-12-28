#!/bin/sh
# Run the concurrency and cancellation matrix on actual native task stacks.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-lightweight.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
unset TJ_DISABLE_GC TJ_DISABLE_OWNERSHIP TJ_DISABLE_TLAB TJ_GC_MIN_BYTES TJ_GC_STRESS_EVERY TJ_RUNTIME_PROFILE TJ_PARALLEL_TRACE
export TJ_REQUIRE_GC=1
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
# First argument is the retained Stage 0 compiler, which provides the VM.
stage0=$1
run_checked() (
    python3 tests/run_bounded.py --timeout "${TJ_TEST_TIMEOUT:-180}" -- "$@"
)
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$@"
)
for compiler in "$@"; do
    for fixture in native_managed_parallel_test native_pool_test native_parallel_buffers_test native_parked_io_test native_tasks_test native_ownership_test native_task_cancellation_test native_cancel_wait_test native_cancel_sync_test native_poll_many_wait_test; do
        compile_checked "$compiler" build "examples/$fixture.tj" -o "$work/$fixture"
        for workers in 1 4; do
            printf '%s %s fibers workers=%s: ' "$compiler" "$fixture" "$workers"
            TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=$workers TJ_GC_STRESS_EVERY=1 run_checked "$work/$fixture"
        done
        printf '%s %s pthread fallback: ' "$compiler" "$fixture"
        TJ_ENABLE_FIBERS=0 TJ_GC_STRESS_EVERY=1 run_checked "$work/$fixture"
    done
    compile_checked "$compiler" build examples/native_poll_many_ready_test.tj -o "$work/readiness"
    python3 tests/native_poll_many_ready.py "$work/readiness"
    compile_checked "$compiler" build examples/native_lightweight_tasks_test.tj -o "$work/many"
    TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=1 TJ_GC_STRESS_EVERY=10 TJ_PARALLEL_TRACE=1 run_checked "$work/many" > "$work/many.log" 2>&1
    # Verify both the stackful path and the fixed native worker count.
    grep -q 'TJ lightweight task suspension active' "$work/many.log"
    grep -q 'TJ lightweight tasks live=1024' "$work/many.log"
    test "$(grep -c '^TJ pool workers=' "$work/many.log")" -eq 1
    tail -n 3 "$work/many.log"
    echo "$compiler: 1024 live tasks / one native worker: PASS"
    TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=4 TJ_GC_STRESS_EVERY=10 run_checked "$work/many"
done
run_checked "$stage0" run examples/native_task_cancellation_test.tj
run_checked "$stage0" run examples/native_cancel_wait_test.tj
run_checked "$stage0" run examples/native_cancel_sync_test.tj
echo 'TJ lightweight task matrix: PASS'
