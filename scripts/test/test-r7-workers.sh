#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r7-workers.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_r7_worker_unit.c "${LIBS[@]}" -o "$TMP/workers"
for gc in full generational; do
  for fibers in 0 1; do
    for cache in 0 1; do
      for slabs in 0 1; do
      echo "$gc fibers=$fibers local-cache=$cache lane-slabs=$slabs"
      TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=$fibers TJ_COMPILER_R7_LOCAL_CACHE=$cache TJ_COMPILER_R7_LANE_SLABS=$slabs "$TMP/workers"
        if [ "$slabs" = 1 ]; then
          echo "$gc fibers=$fibers local-cache=$cache lane-slabs=$slabs retire=1"
          TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=$fibers TJ_COMPILER_R7_LOCAL_CACHE=$cache TJ_COMPILER_R7_LANE_SLABS=1 TJ_COMPILER_R8_RETIRE_SLABS=1 "$TMP/workers"
        fi
      done
    done
  done
done
