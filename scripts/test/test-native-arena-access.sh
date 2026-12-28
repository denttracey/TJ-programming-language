#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2; OUT=$3
mkdir -p "$OUT"
export TJ_PATH="$PWD${TJ_PATH:+:$TJ_PATH}" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_packed_arena_unit.c "${LIBS[@]}" -o "$OUT/packed-arena-unit"
for gc in full generational; do
    TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 "$OUT/packed-arena-unit"
    for own in 0 1; do
        TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_DISABLE_OWNERSHIP=$own "$OUT/packed-arena-unit" parallel
    done
done
"$C0" vm-run tests/structured_packed_ir_test.tj
for compiler in "$C0" "$C2"; do
    "$compiler" build tests/structured_packed_ir_test.tj -O3 -o "$OUT/packed-arena-fixture"
    for gc in full generational; do
        TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 "$OUT/packed-arena-fixture"
    done
done
TJ_COMPILER_STACK_ROOT_ELISION=1 "$C2" emit-ir tests/phase6_stack_root_elision_test.tj -O3 -o "$OUT/arena-root-elision.ll"
grep -q 'verified stack scalar: redundant GC mirror omitted' "$OUT/arena-root-elision.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/arena-root-elision.ll" "$OUT/arena-root-elision" -O3
for gc in full generational; do
    for stress in 0 1; do
        TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=$stress "$OUT/arena-root-elision"
    done
done
