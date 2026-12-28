#!/usr/bin/env bash
# Focused strict compiler performance qualification with the previous macOS/Linux
# unboxed-array compiler as the frozen reference. Not a full release certificate.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$PWD"
if [ "$#" != 2 ]; then
    echo "Usage: $0 /absolute/path/to/unboxed-arrays-report.tar.gz /absolute/path/to/unboxed-arrays-source.zip" >&2
    exit 2
fi
BASELINE="$1"
BASELINE_SOURCE="$2"
case "$BASELINE_SOURCE" in /*) ;; *) echo "Use an absolute baseline source archive path" >&2; exit 2;; esac
if [ ! -f "$BASELINE_SOURCE" ]; then echo "Missing baseline source archive: $BASELINE_SOURCE" >&2; exit 2; fi
case "$BASELINE" in /*) ;; *) echo 'Use an absolute baseline archive path' >&2; exit 2;; esac
if [ ! -f "$BASELINE" ]; then echo "Missing baseline archive: $BASELINE" >&2; exit 2; fi
OUT="$ROOT/verification/phase6-default-arrays"
mkdir -p "$OUT"
STATUS="$OUT/status.txt"
: > "$STATUS"
FAILED=0
package() {
    local rc=$?
    trap - EXIT
    echo "overall_exit=$rc" >> "$STATUS"
    echo 'release_certificate=focused_only_not_full_release' >> "$STATUS"
    local dest="$ROOT"
    if [ -d "$HOME/Desktop" ]; then dest="$HOME/Desktop"; fi
    local archive="$dest/tj-phase6-default-arrays-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$archive" -C "$ROOT" verification/phase6-default-arrays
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
# Record the actual reference and platform, including Mac power settings.
shasum -a 256 "$BASELINE" > "$OUT/baseline-archive.sha256"
uname -a > "$OUT/platform.txt"
if [ "$(uname -s)" = Darwin ]; then pmset -g custom > "$OUT/power-settings.txt" 2>&1 || true; fi
REF="$OUT/unboxed-arrays-reference"
tar -xOf "$BASELINE" verification/phase6-unboxed-arrays/tjc-stage2-rebuilt > "$REF"
chmod +x "$REF"
shasum -a 256 "$REF" > "$OUT/baseline-compiler.sha256"
# Benchmark frozen baseline source on both binaries. Default raw lowering
# changes the ABI calls; require determinism within each revision.
if unzip -Z1 "$BASELINE_SOURCE" | grep -Fx tj-src/selfhost/compiler_driver.tj >/dev/null; then
    unzip -p "$BASELINE_SOURCE" tj-src/selfhost/compiler_driver.tj > "$OUT/baseline-source.tj"
else
    TMPBASE=$(mktemp -d)
    unzip -q "$BASELINE_SOURCE" -d "$TMPBASE"
    (cd "$TMPBASE/tj-src" && sh selfhost/build.sh)
    cp "$TMPBASE/tj-src/selfhost/compiler_driver.tj" "$OUT/baseline-source.tj"
    rm -rf "$TMPBASE"
fi
test -s "$OUT/baseline-source.tj"
shasum -a 256 "$OUT/baseline-source.tj" > "$OUT/baseline-source.sha256"
# Isolate prior TJ_* environment settings for reproducible strict bootstrap.
while IFS= read -r name; do unset "$name"; done < <(compgen -v | grep '^TJ_' || true)
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
export TJ_PATH="$ROOT" TJ_COMPILER_BACKEND=strict TJ_COMPILER_INTERNALS=1 TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
python3 scripts/bootstrap/generate-builtins.py --check
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
python3 scripts/test/lint-allocators.py
suite go-test python3 -c 'import os,subprocess,sys;sys.exit(subprocess.call(["go","test","./..."],env={k:v for k,v in os.environ.items() if not k.startswith("TJ_")}))' 
sh selfhost/build.sh
C0="$OUT/tjc-stage0"
C2="$OUT/tjc-stage2-rebuilt"
go build -o "$C0" ./cmd/tjc
"$C0" build selfhost/compiler_driver.tj -O3 -o "$OUT/tjc-stage1" 2>&1 | tee "$OUT/stage1.log"
"$OUT/tjc-stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/stage2.ll" 2>&1 | tee "$OUT/stage2-emit.log"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/stage2.ll" "$OUT/tjc-stage2" -O3
"$OUT/tjc-stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/rebuilt.ll" 2>&1 | tee "$OUT/rebuilt-emit.log"
cmp "$OUT/stage2.ll" "$OUT/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/rebuilt.ll" "$C2" -O3
sh scripts/bootstrap/compare-binaries.sh "$OUT/tjc-stage2" "$C2" 2>&1 | tee "$OUT/binary-comparison.log"
shasum -a 256 "$OUT/stage2.ll" "$OUT/rebuilt.ll" > "$OUT/ir-hashes.txt"
echo bootstrap_exit=0 >> "$STATUS"
suite native-cli python3 tests/native_cli_usage.py "$C2"
suite target-verifier python3 tests/native_target_verifier.py "$C0" "$C2" --report-json "$OUT/target-verifier.json"
suite mutable-arena python3 tests/native_mutable_arena.py "$C0" "$C2" --report-json "$OUT/mutable-arena.json"
suite strict-cfg python3 tests/native_strict_cfg_regression.py "$C0" "$C2" --report-json "$OUT/strict-cfg.json"
suite strict-coverage python3 tests/native_strict_coverage.py "$C0" "$C2" --expected-count 270 --report-json "$OUT/strict-coverage.json"
suite streamed-ir python3 tests/native_streamed_ir.py "$C2" --report-json "$OUT/streamed-ir.json"
suite same-input-benchmark python3 tests/native_phase6_compiler_performance.py "$REF" "$C2" --trials 3 --allow-revision-ir-change --sources "$OUT/baseline-source.tj" --report-json "$OUT/same-input-benchmark.json"
suite auto-worker-regression python3 tests/native_auto_worker_regression.py "$C2" --constrain-pthread-stack --report-json "$OUT/auto-worker-regression.json"
suite fused-lowering python3 tests/native_fused_lowering.py "$C2" --report-json "$OUT/fused-lowering.json"
suite fusion-benchmark python3 tests/native_phase6_fusion_bench.py "$C2" --trials 3 --report-json "$OUT/fusion-benchmark.json"
suite deterministic-parallel python3 tests/native_phase_b_parallel.py "$C0" "$C2" --report-json "$OUT/deterministic-parallel.json"
suite arena-security bash scripts/test/test-native-arena-security.sh "$C0" "$C2" "$OUT"
suite packed-arena-abi bash scripts/test/test-native-arena-access.sh "$C0" "$C2" "$OUT"
suite unboxed-typed-arrays bash scripts/test/test-native-unboxed-arrays.sh "$C0" "$C2" "$OUT"
suite persistent-arenas bash scripts/test/test-native-persistent-arenas.sh "$C2" "$OUT"
suite scalar-defaults bash scripts/test/test-native-scalar-defaults.sh "$C0" "$C2" "$OUT"
suite native-lto bash scripts/test/test-native-lto.sh "$C0" "$C2" "$OUT"
suite optimization-modes python3 tests/native_phase6_optimization_modes.py "$C0" "$C2" --report-json "$OUT/optimization-modes.json"
exit "$FAILED"
