#!/usr/bin/env bash
# Expanded qualification; always preserve logs and failure status.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$PWD"
OUT="$ROOT/verification/phase6-profile-release"
mkdir -p "$OUT"
STATUS="$OUT/status.txt"
: > "$STATUS"
FAILED=0
package() {
    local rc=$?
    trap - EXIT
    echo "overall_exit=$rc" >> "$STATUS"
    # This runner cannot override the unresolved strict release policy.
    echo 'release_certificate=not_asserted' >> "$STATUS"
    local dest="$ROOT"
    if [ -d "$HOME/Desktop" ]; then dest="$HOME/Desktop"; fi
    local archive="$dest/tj-phase6-profile-release-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$archive" -C "$ROOT" verification/phase6-profile-release
    cat "$STATUS"
    printf '\nUpload: %s\n' "$archive"
    exit "$rc"
}
trap package EXIT
suite() {
    local name=$1; shift
    if "$@" 2>&1 | tee "$OUT/$name.log"; then echo "${name}_exit=0" >> "$STATUS"
    else local rc=$?; echo "${name}_exit=$rc" >> "$STATUS"; FAILED=1; fi
}
while IFS= read -r name; do unset "$name"; done < <(compgen -v | grep '^TJ_' || true)
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
uname -a > "$OUT/platform.txt"
if [ "$(uname -s)" = Darwin ]; then pmset -g custom > "$OUT/power-settings.txt" 2>&1 || true; fi
python3 scripts/bootstrap/generate-builtins.py --check
python3 scripts/bootstrap/amalgamate-runtime.py --check
STRICT_CORPUS_COUNT=311
python3 tests/native_strict_coverage.py --corpus-only --expected-count "$STRICT_CORPUS_COUNT"
suite go-test go test ./...
export TJ_PATH="$ROOT" TJ_COMPILER_BACKEND=strict TJ_COMPILER_INTERNALS=1 TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
sh selfhost/build.sh
C0="$OUT/tjc-stage0"; C2="$OUT/tjc-stage2-rebuilt"; LTO="$OUT/tjc-stage2-lto"
go build -o "$C0" ./cmd/tjc
"$C0" build selfhost/compiler_driver.tj -O3 -o "$OUT/tjc-stage1"
"$OUT/tjc-stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/stage2.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/stage2.ll" "$OUT/tjc-stage2" -O3
"$OUT/tjc-stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/rebuilt.ll"
cmp "$OUT/stage2.ll" "$OUT/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/rebuilt.ll" "$C2" -O3
sh scripts/bootstrap/compare-binaries.sh "$OUT/tjc-stage2" "$C2"
shasum -a 256 "$OUT/stage2.ll" "$OUT/rebuilt.ll" > "$OUT/ir-hashes.txt"
echo bootstrap_exit=0 >> "$STATUS"
# Independent LTO correctness and timings on the same source and flags.
if TJ_NATIVE_LTO=1 sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/rebuilt.ll" "$LTO" -O3; then
    suite lto-compiler-emission "$LTO" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/lto.ll"
    suite lto-compiler-parity cmp "$OUT/rebuilt.ll" "$OUT/lto.ll"
    suite lto-benchmark python3 tests/native_phase6_compiler_performance.py "$C2" "$LTO" --sources selfhost/compiler_driver.tj --trials 3 --report-json "$OUT/lto-benchmark.json"
else
    echo lto-link_exit=1 >> "$STATUS"; FAILED=1
fi
suite function-allocations python3 tests/native_function_allocations.py "$C2" --report-json "$OUT/function-allocations.json"
if "$C2" build examples/native_string_fastpath_test.tj -O3 -o "$OUT/string-fastpath"; then
    for gc in full generational; do
        suite "string-fastpath-$gc" env TJ_GC_MODE="$gc" TJ_GC_STRESS=1 "$OUT/string-fastpath"
    done
else echo string-fastpath-build_exit=1 >> "$STATUS"; FAILED=1; fi
suite adaptive-arrays python3 tests/native_adaptive_array_compat.py "$C0" "$C2" --report-json "$OUT/adaptive-arrays.json"
LIBS=(-pthread -lm); if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
if clang -O1 tests/native_string_hash_unit.c "${LIBS[@]}" -o "$OUT/hash-unit"; then
    for gc in full generational; do for compact in 0 1; do for mode in serial parallel; do
        suite "hash-$gc-$compact-$mode" env TJ_GC_MODE="$gc" TJ_COMPACT_VALUES="$compact" TJ_REQUIRE_GC=1 "$OUT/hash-unit" "$mode"
    done; done; done
else echo hash-build_exit=1 >> "$STATUS"; FAILED=1; fi
suite root-elision bash scripts/test/test-native-arena-access.sh "$C0" "$C2" "$OUT"
suite security bash scripts/test/test-native-arena-security.sh "$C0" "$C2" "$OUT"
suite arrays bash scripts/test/test-native-unboxed-arrays.sh "$C0" "$C2" "$OUT"
suite persistent-arenas bash scripts/test/test-native-persistent-arenas.sh "$C2" "$OUT"
suite wide-waves env TJ_COMPILER_WIDE_WAVES=1 bash scripts/test/test-native-persistent-arenas.sh "$C2" "$OUT/wide-waves"
suite strict-coverage python3 tests/native_strict_coverage.py "$C0" "$C2" --expected-count "$STRICT_CORPUS_COUNT" --report-json "$OUT/strict-coverage.json"
suite strict-cfg python3 tests/native_strict_cfg_regression.py "$C0" "$C2" --report-json "$OUT/strict-cfg.json"
suite strict-dispatch python3 tests/native_strict_dispatch.py "$C0" "$C2" --report-json "$OUT/strict-dispatch.json"
suite strict-selfchecks python3 tests/native_strict_selfchecks.py "$C0" "$C2" --report-json "$OUT/strict-selfchecks.json"
suite strict-integrations python3 tests/native_strict_integrations.py "$C0" "$C2" --report-json "$OUT/strict-integrations.json"
# Run normal broad release tests with a clean environment (many scripts set
# their own strict policy; do not accidentally change legacy/VM tests).
while IFS= read -r name; do unset "$name"; done < <(compgen -v | grep '^TJ_' || true)
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
suite nightly-release bash test.sh nightly "$C0" "$C2"
exit "$FAILED"
