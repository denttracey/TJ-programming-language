#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r6-vectors.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_compiler_inline_vectors_unit.c "${LIBS[@]}" -o "$TMP/vectors"
for gc in full generational; do
  for precise in 0 1; do
    for vectors in 0 1; do
      for arrays in 0 1; do
        echo "$gc precise=$precise vectors=$vectors arrays=$arrays"
        TJ_GC_MODE=$gc TJ_GC_PRECISE=$precise TJ_COMPILER_R6_VECTORS=$vectors TJ_UNBOXED_ARRAYS=$arrays "$TMP/vectors"
      done
    done
  done
done
for gc in full generational; do
  for fibers in 0 1; do
    echo "$gc parallel fibers=$fibers"
    TJ_GC_MODE=$gc TJ_COMPILER_WORKERS=2 TJ_COMPILER_MEMORY_BUDGET_MB=1024 TJ_ENABLE_FIBERS=$fibers TJ_R6_TEST_PARALLEL=1 "$TMP/vectors"
  done
done
