#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C2=$1; OUT=$2
mkdir -p "$OUT"
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_DYNAMIC_WORKERS=0 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_COMPILER_WORKER_TRACE=1 TJ_COMPILER_FINAL_TRACE=1
python3 tests/native_fused_lowering.py --write-fixture "$OUT/persistent-lane-fixture.tj"
for gc in full generational; do
    export TJ_GC_MODE=$gc
    TJ_COMPILER_WORKERS=1 "$C2" emit-ir "$OUT/persistent-lane-fixture.tj" -O3 -o "$OUT/lanes-$gc-serial.ll"
    TJ_COMPILER_WORKERS=4 TJ_COMPILER_FUSED_LOWER=1 TJ_COMPILER_PERSISTENT_ARENAS=1 "$C2" emit-ir "$OUT/persistent-lane-fixture.tj" -O3 -o "$OUT/lanes-$gc-parallel.ll" 2>&1 | tee "$OUT/lanes-$gc.log"
    grep -Eq 'persistent arena lanes reused=[1-9][0-9]*' "$OUT/lanes-$gc.log"
    cmp "$OUT/lanes-$gc-serial.ll" "$OUT/lanes-$gc-parallel.ll"
    echo "$gc persistent lane IR parity: PASS"
done
