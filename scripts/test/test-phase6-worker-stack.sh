#!/usr/bin/env bash
# Focused cross-platform requalification of the worker-stack correction.
# With --appkit, also repeat the manual macOS GUI gate.
set -euo pipefail
cd "$(dirname "$0")/../.."
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
case "${1:-}" in ''|--appkit) ;; *) echo "Usage: $0 [--appkit]" >&2; exit 2;; esac
export TJ_PATH="$PWD" TJ_COMPILER_BACKEND=strict TJ_COMPILER_INTERNALS=1 TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
OUT="$PWD/verification/phase6-worker-stack-focused"
mkdir -p "$OUT"
STATUS="$OUT/status.txt"
: > "$STATUS"
FAILED=0
package() {
    local rc=$?
    trap - EXIT
    echo "overall_exit=$rc" >> "$STATUS"
    echo 'release_certificate=focused_only_not_full_release' >> "$STATUS"
    local dest="$PWD"
    if [ -d "$HOME/Desktop" ]; then dest="$HOME/Desktop"; fi
    local archive="$dest/tj-phase6-worker-stack-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$archive" -C "$PWD" verification/phase6-worker-stack-focused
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
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
python3 scripts/test/lint-allocators.py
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
echo bootstrap_exit=0 >> "$STATUS"
suite auto-worker-regression python3 tests/native_auto_worker_regression.py "$C2" --constrain-pthread-stack --report-json "$OUT/auto-worker-regression.json"
suite fused-lowering python3 tests/native_fused_lowering.py "$C2" --report-json "$OUT/fused-lowering.json"
suite fusion-benchmark python3 tests/native_phase6_fusion_bench.py "$C2" --trials 3 --report-json "$OUT/fusion-benchmark.json"
suite deterministic-parallel python3 tests/native_phase_b_parallel.py "$C0" "$C2" --report-json "$OUT/deterministic-parallel.json"
suite parallel-units python3 tests/native_parallel_runtime_units.py --report-json "$OUT/parallel-units.json"
if [ "${1:-}" = --appkit ]; then
    suite appkit-interactive python3 -u tests/native_appkit_interactive.py "$C0" "$C2" --report-json "$OUT/appkit-interactive.json"
fi
exit "$FAILED"
