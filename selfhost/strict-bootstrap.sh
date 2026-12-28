#!/bin/sh
# Mandatory release gate. No normal/hybrid retry is permitted; never overwrite
# existing qualified compiler executables with an unqualified build.
set -eu
cd "$(dirname "$0")/.."
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
export TJ_PATH="$PWD"
case "${1:-}" in
    ""|--selfhost-only) ;;
    *) echo "usage: $0 [--selfhost-only]" >&2; exit 2 ;;
esac
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-strict-bootstrap.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
printf '%s\n' 'STRICT UNIFIED RELEASE GATE: no compatibility fallback or intermediate text finalization permitted'
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
go build -o "$work/tjc" ./cmd/tjc
sh selfhost/build.sh
"$work/tjc" build selfhost/compiler_driver.tj -O3 -o "$work/stage1"
"$work/stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$work/stage2.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/stage2.ll" "$work/stage2" -O3
"$work/stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$work/rebuilt.ll"
cmp "$work/stage2.ll" "$work/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/rebuilt.ll" "$work/rebuilt" -O3
sh scripts/bootstrap/compare-binaries.sh "$work/stage2" "$work/rebuilt"
printf '%s\n' 'STRICT SELFHOST: PASS (IR and binary reproducibility)'
if [ "${1:-}" = --selfhost-only ]; then
    printf '%s\n' 'SELFHOST ONLY: full release qualification not asserted'
    exit 0
fi
python3 tests/native_strict_coverage.py "$work/tjc" "$work/rebuilt" --expected-count 271
python3 tests/native_strict_cfg_regression.py "$work/tjc" "$work/rebuilt"
python3 tests/native_strict_dispatch.py "$work/tjc" "$work/rebuilt"
python3 tests/native_strict_selfchecks.py "$work/tjc" "$work/rebuilt"
python3 tests/native_strict_integrations.py "$work/tjc" "$work/rebuilt"
# Emission coverage is necessary, not sufficient: retain the full release
# blocker until strict GC/escape and execution qualification are complete.
printf '%s\n' 'STRICT UNIFIED RELEASE GATE: BLOCKED (full strict execution qualification not implemented)' >&2
exit 1
