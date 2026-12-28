#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2; OUT=$3
mkdir -p "$OUT"
# The standalone harness must resolve imports relative to this source tree.
export TJ_PATH="$PWD${TJ_PATH:+:$TJ_PATH}"
# Session checkpoints require a caller-owned directory, never the filesystem root.
umask 077
SCRATCH=$(mktemp -d "$OUT/security-storage.XXXXXX")
trap 'rm -rf -- "$SCRATCH"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O0 tests/native_security_runtime_unit.c "${LIBS[@]}" -o "$OUT/security-unit"
for gc in full generational; do
    for compact in 0 1; do
        TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_COMPACT_VALUES=$compact "$OUT/security-unit"
    done
done
"$OUT/security-unit" --tls-relative
for rev in 0 2; do
    compiler=$C0; [ "$rev" = 0 ] || compiler=$C2
    for fixture in tests/phase6_session_index_test.tj tests/structured_packed_ir_test.tj tests/phase6_stack_root_elision_test.tj examples/phase_i_web_features_test.tj; do
        name=$(basename "$fixture" .tj)
        TJ_COMPILER_STACK_ROOT_ELISION=1 "$compiler" build "$fixture" -O3 -o "$OUT/$name-$rev"
        for gc in full generational; do
            if [ "$name" = phase6_session_index_test ]; then
                storage="$SCRATCH/$rev-$gc"
                mkdir -m 700 "$storage"
                TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 "$OUT/$name-$rev" "$storage"
            else
                TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 "$OUT/$name-$rev"
            fi
        done
    done
done
