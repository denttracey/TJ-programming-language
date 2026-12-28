#!/usr/bin/env bash
# Test only compiler-internal cache behavior; ordinary applications retain defaults.
set -euo pipefail
cd "$(dirname "$0")/../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r4-cache.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_compiler_schema_cache_unit.c "${LIBS[@]}" -o "$TMP/cache-unit"
for gc in full generational; do
    for compact in 0 1; do
        for cache in 0 1; do
            echo "$gc compact=$compact cache=$cache"
            TJ_GC_MODE=$gc TJ_COMPACT_VALUES=$compact TJ_COMPILER_VALUE_CACHE=1 TJ_COMPILER_R4_CACHE=$cache "$TMP/cache-unit"
        done
    done
 done
