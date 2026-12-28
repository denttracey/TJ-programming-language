#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r5-inline.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_compiler_inline_fields_unit.c "${LIBS[@]}" -o "$TMP/inline"
for gc in full generational; do
    for precise in 0 1; do
        for inline in 0 1; do
            for fields in 0 1; do
                echo "$gc precise=$precise inline=$inline fields=$fields"
                TJ_GC_MODE=$gc TJ_GC_PRECISE=$precise TJ_COMPILER_R5_INLINE=$inline TJ_UNBOXED_FIELDS=$fields "$TMP/inline"
            done
        done
    done
done

# Shared-object publication and old-to-young writes from actual workers.
for gc in full generational; do
    for fibers in 0 1; do
        echo "$gc parallel fibers=$fibers"
        TJ_GC_MODE=$gc TJ_COMPILER_WORKERS=2 TJ_COMPILER_MEMORY_BUDGET_MB=1024 TJ_ENABLE_FIBERS=$fibers TJ_R5_TEST_PARALLEL=1 "$TMP/inline"
    done
done
