#!/usr/bin/env bash
# Optional full-LTO build path. Fail closed if requested tooling is missing.
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2; OUT=$3
mkdir -p "$OUT"
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1 TJ_NATIVE_LTO=1
for c in "$C0" "$C2"; do
    name=$(basename "$c")
    for source in tests/phase6_unboxed_arrays_test.tj tests/structured_packed_ir_test.tj; do
        stem=$(basename "$source" .tj); exe="$OUT/$name-$stem-lto"
        "$c" build "$source" -O3 -o "$exe"
        for gc in full generational; do
            TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$exe"
        done
        if command -v llvm-objdump >/dev/null 2>&1; then
            llvm-objdump -d "$exe" > "$exe.disassembly.txt"
        fi
        echo "$name $stem full LTO PASS"
    done
done
