#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r9-numeric.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_PATH="$PWD"
"$C0" vm-run tests/structured_r9_numeric_test.tj
for c in "$C0" "$C2"; do
    "$c" build tests/structured_r9_numeric_test.tj -O3 -o "$TMP/numeric"
    for gc in full generational; do
        TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 "$TMP/numeric"
    done
done
