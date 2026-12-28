#!/usr/bin/env bash
# Run from the freshly extracted tj-src directory on macOS.
set -e
set -o pipefail
cd "$(dirname "$0")/../.."
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
export TJ_PATH="$PWD" TJ_COMPILER_BACKEND=strict TJ_COMPILER_INTERNALS=1 TJ_COMPILER_WORKERS=1 TJ_COMPILER_FINAL_TRACE=1
export OUT="$PWD/verification/phase6-worker-stack"
export C0="$OUT/tjc-stage0" C2="$OUT/tjc-stage2-rebuilt"
mkdir -p "$OUT"
STATUS="$OUT/phase6-status.txt"
FAILED=0
: > "$STATUS"
package_reports() {
    rc=$?
    trap - EXIT
    echo "overall_exit=$rc" >> "$STATUS"
    echo 'release_certificate=blocked_pending_cross_platform_review' >> "$STATUS"
    ARCHIVE="$HOME/Desktop/tj-phase6-worker-stack-macos-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$ARCHIVE" -C "$TJ_PATH" verification/phase6-worker-stack
    cat "$STATUS"
    printf '\nSource: %s\nUpload: %s\n' "$TJ_PATH" "$ARCHIVE"
    exit "$rc"
}
trap package_reports EXIT
suite() {
    name=$1; shift
    echo "========== $name =========="
    if "$@" 2>&1 | tee "$OUT/$name.log"; then
        echo "${name}_exit=0" >> "$STATUS"
    else
        rc=$?
        echo "${name}_exit=$rc" >> "$STATUS"
        FAILED=1
    fi
}
pmset -g custom > "$OUT/power-settings.txt" 2>&1 || true
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
python3 scripts/test/lint-allocators.py
python3 -c 'import os,subprocess,sys;sys.exit(subprocess.call(["go","test","./..."],env={k:v for k,v in os.environ.items() if not k.startswith("TJ_")}))' 2>&1 | tee "$OUT/go-test.log"
sh selfhost/build.sh
go build -o "$C0" ./cmd/tjc
"$C0" build selfhost/compiler_driver.tj -O3 -o "$OUT/tjc-stage1" 2>&1 | tee "$OUT/stage1.log"
"$OUT/tjc-stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/stage2.ll" 2>&1 | tee "$OUT/stage2-emit.log"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/stage2.ll" "$OUT/tjc-stage2" -O3 2>&1 | tee "$OUT/stage2-link.log"
"$OUT/tjc-stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/rebuilt.ll" 2>&1 | tee "$OUT/rebuilt-emit.log"
cmp "$OUT/stage2.ll" "$OUT/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/rebuilt.ll" "$C2" -O3 2>&1 | tee "$OUT/rebuilt-link.log"
sh scripts/bootstrap/compare-binaries.sh "$OUT/tjc-stage2" "$C2" 2>&1 | tee "$OUT/binary-comparison.log"
shasum -a 256 "$OUT/stage2.ll" "$OUT/rebuilt.ll" | tee "$OUT/ir-hashes.txt"
echo 'STRICT SELFHOST: PASS' | tee "$OUT/bootstrap-status.txt"
echo bootstrap_exit=0 >> "$STATUS"
# Independently test the preserved Phase B native seed on the new source.
SEED="$OUT/frozen-seed"
unzip -p "$HOME/Desktop/tj-phase-b-qualified-seeds.zip" macos/tjc-stage2-rebuilt > "$SEED"
chmod +x "$SEED"
suite seed-bootstrap sh scripts/bootstrap/from-seed.sh "$SEED" c476b548bb61288a0cb65054f872b7fbf799e6ba383c20031a3d1f9ffc705bad -O3
suite frozen-seed-benchmark python3 tests/native_phase6_same_input.py "$SEED" "$C2" --trials 3 --report-json "$OUT/frozen-seed-benchmark.json"
# Build the immediately previous source with matching Go Stage 0/O3 settings.
PREV="$HOME/Desktop/tj-src-phase6-graph-parallel-preview.zip"
build_previous() {
    printf '%s  %s\n' '7f6c29c531f272f1ee8d6976074dc51b9bc33b497beabaef670ab94bbe75f713' "$PREV" | shasum -a 256 -c - || return $?
    local prior
    prior=$(mktemp -d "$HOME/Desktop/tj-phase6-baseline.XXXXXX") || return $?
    unzip -q "$PREV" -d "$prior" || return $?
    (cd "$prior/tj-src" && sh selfhost/build.sh && go build -o "$OUT/previous-stage0" ./cmd/tjc && TJ_PATH="$PWD" "$OUT/previous-stage0" build selfhost/compiler_driver.tj -O3 -o "$OUT/previous-stage1")
}
if [ -f "$PREV" ]; then
    suite previous-baseline build_previous
    if [ -x "$OUT/previous-stage1" ]; then
        suite same-input-benchmark python3 tests/native_phase6_same_input.py "$OUT/previous-stage1" "$OUT/tjc-stage1" --trials 3 --report-json "$OUT/same-input-benchmark.json"
    fi
else
    echo 'previous-baseline=not_run_missing_zip' >> "$STATUS"
fi
suite auto-worker-regression python3 tests/native_auto_worker_regression.py "$C2" --constrain-pthread-stack --report-json "$OUT/auto-worker-regression.json"
suite lowering-benchmark python3 tests/native_phase6_lowering_bench.py "$C2" --trials 3 --report-json "$OUT/lowering-benchmark.json"
suite fused-lowering python3 tests/native_fused_lowering.py "$C2" --report-json "$OUT/fused-lowering.json"
suite fusion-benchmark python3 tests/native_phase6_fusion_bench.py "$C2" --trials 3 --report-json "$OUT/fusion-benchmark.json"
suite packed-benchmark python3 tests/native_packed_representation_bench.py "$C0" "$C2" --trials 3 --timeout 300 --report-json "$OUT/packed-benchmark.json"
suite yaml python3 tests/native_yaml.py "$C0" "$C2"
suite yaml-projection python3 tests/native_yaml_conformance.py "$C0" "$C2" --report-json "$OUT/yaml-projection.json"
UPSTREAM="$HOME/Desktop/yaml-test-suite-data-2022-01-17.tar.gz"
yaml_upstream() {
    printf '%s  %s\n' 'ccae49c1d010d27c20d315969a97752f95b14642fc1e73755db4eb2df4bb0256' "$UPSTREAM" | shasum -a 256 -c - || return $?
    local data
    data=$(mktemp -d "${TMPDIR:-/tmp}/tj-yaml-suite.XXXXXX") || return $?
    tar -xzf "$UPSTREAM" -C "$data" || { rm -rf "$data"; return 1; }
    local rc=0
    python3 tests/native_yaml_graph.py "$C0" "$C2" --suite "$data/yaml-test-suite-data-2022-01-17" --report-json "$OUT/yaml-graph-events.json" || rc=$?
    python3 tests/native_yaml_graph_emit.py "$C0" "$C2" --suite "$data/yaml-test-suite-data-2022-01-17" --report-json "$OUT/yaml-graph-emitter.json" || rc=$?
    python3 tests/native_yaml_conformance.py "$C0" "$C2" --graph-projection --suite "$data/yaml-test-suite-data-2022-01-17" --report-json "$OUT/yaml-graph-projection.json" || rc=$?
    python3 tests/native_yaml_conformance.py "$C0" "$C2" --core-constructor --suite "$data/yaml-test-suite-data-2022-01-17" --report-json "$OUT/yaml-safe-policy.json" || rc=$?
    rm -rf "$data"
    return "$rc"
}
if [ -f "$UPSTREAM" ]; then
    suite yaml-upstream yaml_upstream
else
    echo 'yaml-upstream=not_run_missing_pinned_archive' >> "$STATUS"
    FAILED=1
fi
suite mvt python3 tests/native_web_mvt.py "$C0" "$C2"
suite root-oracle python3 tests/native_root_state_oracle.py "$C0" "$C2" --report-json "$OUT/root-oracle.json"
suite parallel-units python3 tests/native_parallel_runtime_units.py --report-json "$OUT/parallel-units.json"
suite parallel-units-tsan python3 tests/native_parallel_runtime_units.py --tsan --report-json "$OUT/parallel-units-tsan.json"
suite compiler-tsan sh tests/native_compiler_parallel_sanitize.sh "$C0"
suite migrated-retained python3 tests/native_stage0_retained.py "$C0" "$C2"
suite strict-coverage python3 tests/native_strict_coverage.py "$C0" "$C2" --expected-count 267 --profiles O0 O1 O2 O3 Os --jobs 2 --report-json "$OUT/strict-coverage.json"
suite strict-cfg python3 tests/native_strict_cfg_regression.py "$C0" "$C2" --profiles O0 O1 O2 O3 Os --report-json "$OUT/strict-cfg.json"
suite strict-dispatch python3 tests/native_strict_dispatch.py "$C0" "$C2" --profiles O0 O1 O2 O3 Os --jobs 2 --report-json "$OUT/strict-dispatch.json"
suite strict-selfchecks python3 tests/native_strict_selfchecks.py "$C0" "$C2" --profiles O0 O1 O2 O3 Os --jobs 2 --report-json "$OUT/strict-selfchecks.json"
suite source-globals python3 tests/native_source_globals.py "$C0" "$C2" --report-json "$OUT/source-globals.json"
suite global-alias-edges python3 tests/native_global_alias_edges.py "$C0" "$C2" --report-json "$OUT/global-alias-edges.json"
suite stack-sanitizers python3 tests/native_retained_stack_sanitizers.py "$C0" "$C2" --report-json "$OUT/stack-sanitizers.json"
suite module-slots python3 tests/native_module_slots.py "$C0" "$C2" --report-json "$OUT/module-slots.json"
suite mutable-arena python3 tests/native_mutable_arena.py "$C0" "$C2" --profiles O0 O3 --report-json "$OUT/mutable-arena.json"
suite final-architecture-audit python3 tests/native_phase_b_audit.py "$C0" "$C2" --report-json "$OUT/final-architecture-audit.json"
suite deterministic-parallel python3 tests/native_phase_b_parallel.py "$C0" "$C2" --report-json "$OUT/deterministic-parallel.json"
suite native-retirement python3 tests/native_retirement_qualification.py "$C0" "$C2" --report-json "$OUT/native-retirement.json"
suite target-verifier python3 tests/native_target_verifier.py "$C0" "$C2" --report-json "$OUT/target-verifier.json"
suite go-target-tape python3 tests/native_target_tape_ablation.py "$C0" --report-json "$OUT/go-target-tape.json"
suite native-target-tape python3 tests/native_target_tape_ablation.py "$C2" --native --report-json "$OUT/native-target-tape.json"
suite columnar-type-arena python3 tests/native_target_tape_ablation.py "$C2" --columnar --report-json "$OUT/columnar-type-arena.json"
python3 tests/native_strict_adapter.py --compiler "$C0" --make-adapter "$OUT/strict-stage0"
python3 tests/native_strict_adapter.py --compiler "$C2" --make-adapter "$OUT/strict-stage2"
for GC in full generational; do
    suite "network-$GC" env TJ_GC_MODE="$GC" TJ_REQUIRE_GC=1 TJ_REGRESSION_COMPILER0="$OUT/strict-stage0" TJ_REGRESSION_COMPILER2="$OUT/strict-stage2" bash scripts/test/test-network-regression.sh all
    suite "sanitizers-$GC" env TJ_GC_MODE="$GC" TJ_REQUIRE_GC=1 bash scripts/test/test-native-sanitizers.sh all "$OUT/strict-stage0" "$OUT/strict-stage2"
    suite "library-sanitizers-$GC" env TJ_GC_MODE="$GC" TJ_REQUIRE_GC=1 TJ_SANITIZER_FIXTURES='yaml_test web_mvt_test' bash scripts/test/test-native-sanitizers.sh all "$OUT/strict-stage0" "$OUT/strict-stage2"
done
suite gc-policy python3 tests/native_gc_qualification.py "$OUT/strict-stage0" "$OUT/strict-stage2"
suite strict-integrations python3 tests/native_strict_integrations.py "$C0" "$C2" --report-json "$OUT/strict-integrations.json"
echo 'APPKIT: follow each prompt. For button fixtures click exactly twice and close the window.'
suite appkit-interactive python3 -u tests/native_appkit_interactive.py "$C0" "$C2" --report-json "$OUT/appkit-interactive.json"
exit "$FAILED"
