#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2; OUT=$3
mkdir -p "$OUT"
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_unboxed_array_unit.c "${LIBS[@]}" -o "$OUT/unboxed-array-unit"
for gc in full generational; do
    for compact in 0 1; do
        for mode in serial parallel; do
            TJ_UNBOXED_ARRAYS=1 TJ_COMPACT_VALUES=$compact TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 "$OUT/unboxed-array-unit" "$mode"
        done
    done
done
for compiler in "$C0" "$C2"; do
    name=$(basename "$compiler")
    for raw in 0 1 default; do
        ll="$OUT/$name-array-$raw.ll"
        exe="$OUT/$name-array-$raw"
        if [ "$raw" = default ]; then
            (unset TJ_COMPILER_UNBOXED_ARRAYS; "$compiler" emit-ir tests/phase6_unboxed_arrays_test.tj -O3 -o "$ll")
        else
            TJ_COMPILER_UNBOXED_ARRAYS=$raw "$compiler" emit-ir tests/phase6_unboxed_arrays_test.tj -O3 -o "$ll"
        fi
        if [ "$raw" != 0 ]; then
            for kind in int float bool; do
                grep -q "call ptr @tj_array_${kind}_fixed(" "$ll"
                for op in index set push; do grep -q "call .*@tj_array_${op}_${kind}_raw(" "$ll"; done
            done
        else
            if grep -Eq 'call .*@tj_array_(int|float|bool)_fixed\(' "$ll"; then
                echo "boxed codegen opt-out emitted a raw constructor" >&2; exit 1
            fi
        fi
        if [ "$raw" = default ]; then cmp "$OUT/$name-array-1.ll" "$ll"; fi
        sh dist/scripts/link-native.sh runtime/tj_runtime.c "$ll" "$exe" -O3
        for gc in full generational; do
            for adaptive in 0 1; do
                TJ_UNBOXED_ARRAYS=$adaptive TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=10 "$exe"
            done
        done
    done
done
