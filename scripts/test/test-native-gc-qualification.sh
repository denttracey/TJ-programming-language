#!/bin/sh
# Quick or full cross-mode qualification; never silently switches the default.
set -eu
cd "$(dirname "$0")/../.."
if [ "${1:-}" = --full ]; then
    shift
    [ "$#" -eq 0 ] || { echo 'Usage: sh scripts/test/test-native-gc-qualification.sh [--full | compiler ...]' >&2; exit 2; }
    for mode in full generational; do
        echo "=== GC qualification: $mode ==="
        TJ_GC_MODE=$mode TJ_GC_NURSERY_BYTES=134217728 TJ_GC_NURSERY_ADAPTIVE=0 sh selfhost/bootstrap.sh -O3
        sh scripts/test/test-architecture.sh
        TJ_GC_MODE=$mode TJ_GC_NURSERY_ADAPTIVE=1 TJ_GC_NURSERY_BYTES=2097152 sh scripts/test/test-native-lightweight.sh
        (
            export TJ_GC_MODE=$mode TJ_GC_NURSERY_ADAPTIVE=1 TJ_GC_MAJOR_INTERVAL=4 TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=1
            export TJ_SANITIZER_STRESS_EVERY=5 TJ_SANITIZER_FIXTURES='native_generational_gc_test native_private_cfg_test native_gc_static_barriers_test'
            export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1 TJ_PRIVATE_OBJECTS=1
            sh scripts/test/test-native-sanitizers.sh all
        )
        for group in protocol nonblocking managed async-http dual-stack native-io; do
            TJ_GC_MODE=$mode TJ_GC_NURSERY_ADAPTIVE=1 sh scripts/test/test-network-regression.sh "$group"
        done
        if [ "${TJ_GC_QUALIFY_ALL_NETWORK:-0}" = 1 ]; then
            TJ_GC_MODE=$mode TJ_GC_NURSERY_ADAPTIVE=1 sh scripts/test/test-network-regression.sh all
        fi
    done
    TJ_GC_MODE=full sh scripts/test/test-native-parallel-gc.sh
    TJ_GC_MODE=full sh scripts/test/test-native-gc-marking.sh
    python3 bench/native_gc_tuning_bench.py
    echo 'TJ GC full qualification test commands: PASS (review performance and both platform results before changing default)'
else
    if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
    python3 tests/native_generational_gc.py "$@"
    python3 tests/native_gc_static_barriers.py "$@"
    python3 tests/native_gc_qualification.py "$@"
    echo 'TJ GC tuning quick qualification: PASS'
fi
