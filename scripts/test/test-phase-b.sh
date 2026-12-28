#!/bin/sh
# Extended strict Phase B qualification. Passing is not an architecture or
# release certificate: explicit remaining closeout gates are documented.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
out=${1:-$root/verification/phase-b}
mkdir -p "$out"
out=$(cd "$out" && pwd)
status=$out/phase-b-status.txt
: > "$status"
# The standard O3 bootstrap must produce matching binaries first. Every test
# below uses only those compilers, never the regular root executables.
sh scripts/test/test-strict-cfg.sh "$out" > "$out/development.log" 2>&1 || {
    printf "development_exit=1\narchitecture_release_certificate=blocked\n" >> "$status"
    tail -30 "$out/development.log" >&2
    exit 1
}
cat "$out/development.log"
c0=$out/tjc-stage0
c2=$out/tjc-stage2-rebuilt
jobs=${TJ_STRICT_JOBS:-2}
printf "development_exit=0\n" >> "$status"
failed=0
suite() {
    name=$1; shift
    echo "Running $name (log: $out/$name.log)"
    rc=0
    "$@" > "$out/$name.log" 2>&1 || rc=$?
    printf '%s_exit=%s\n' "$name" "$rc" >> "$status"
    if [ "$rc" -ne 0 ]; then
        failed=1
        tail -20 "$out/$name.log" >&2
    fi
    echo "$name: exit $rc"
}
# The existing development gate already checked O3. Complete the other profiles.
suite extra-coverage python3 tests/native_strict_coverage.py "$c0" "$c2" --expected-count 267 --profiles O0 O1 O2 Os --jobs "$jobs" --report-json "$out/extra-coverage.json"
suite extra-cfg python3 tests/native_strict_cfg_regression.py "$c0" "$c2" --profiles O0 O1 O2 Os --report-json "$out/extra-cfg.json"
suite extra-dispatch python3 tests/native_strict_dispatch.py "$c0" "$c2" --profiles O0 O1 O2 Os --jobs "$jobs" --report-json "$out/extra-dispatch.json"
suite extra-selfchecks python3 tests/native_strict_selfchecks.py "$c0" "$c2" --profiles O0 O1 O2 Os --jobs "$jobs" --report-json "$out/extra-selfchecks.json"
suite parallel-units python3 tests/native_parallel_runtime_units.py --report-json "$out/parallel-units.json"
suite parallel-units-tsan python3 tests/native_parallel_runtime_units.py --tsan --report-json "$out/parallel-units-tsan.json"
suite root-oracle python3 tests/native_root_state_oracle.py "$c0" "$c2" --report-json "$out/root-oracle.json"
suite allocator-lint python3 scripts/test/lint-allocators.py
suite yaml python3 tests/native_yaml.py "$c0" "$c2"
suite mvt python3 tests/native_web_mvt.py "$c0" "$c2"
suite migrated-retained python3 tests/native_stage0_retained.py "$c0" "$c2"
suite module-slots python3 tests/native_module_slots.py "$c0" "$c2" --report-json "$out/module-slots.json"
suite source-globals python3 tests/native_source_globals.py "$c0" "$c2" --report-json "$out/source-globals.json"
suite global-alias-edges python3 tests/native_global_alias_edges.py "$c0" "$c2" --report-json "$out/global-alias-edges.json"
suite mutable-arena python3 tests/native_mutable_arena.py "$c0" "$c2" --profiles O0 O3 --report-json "$out/mutable-arena.json"
suite final-architecture-audit python3 tests/native_phase_b_audit.py "$c0" "$c2" --report-json "$out/final-architecture-audit.json"
suite deterministic-parallel python3 tests/native_phase_b_parallel.py "$c0" "$c2" --report-json "$out/deterministic-parallel.json"
suite native-retirement python3 tests/native_retirement_qualification.py "$c0" "$c2" --report-json "$out/native-retirement.json"
suite target-verifier python3 tests/native_target_verifier.py "$c0" "$c2" --report-json "$out/target-verifier.json"
suite target-tape-ablation python3 tests/native_target_tape_ablation.py "$c0" --report-json "$out/target-tape-ablation.json"
suite native-target-tape-ablation python3 tests/native_target_tape_ablation.py "$c2" --native --skip-selfhost --report-json "$out/native-target-tape-ablation.json"
# Existing external test drivers may omit -O3 or reset their compiler env.
# The adapters require a fresh strict retained emission before every link.
python3 tests/native_strict_adapter.py --compiler "$c0" --make-adapter "$out/strict-stage0"
python3 tests/native_strict_adapter.py --compiler "$c2" --make-adapter "$out/strict-stage2"
for gc in full generational; do
    suite "network-$gc" env TJ_GC_MODE="$gc" TJ_REQUIRE_GC=1 TJ_REGRESSION_COMPILER0="$out/strict-stage0" TJ_REGRESSION_COMPILER2="$out/strict-stage2" sh scripts/test/test-network-regression.sh all
    suite "sanitizers-$gc" env TJ_GC_MODE="$gc" TJ_REQUIRE_GC=1 sh scripts/test/test-native-sanitizers.sh all "$out/strict-stage0" "$out/strict-stage2"
done
suite gc-policy python3 tests/native_gc_qualification.py "$out/strict-stage0" "$out/strict-stage2"
printf 'architecture_release_certificate=blocked\n' >> "$status"
cat "$status"
echo "Reports: $out"
if [ "$failed" -ne 0 ]; then
    echo 'EXTENDED STRICT QUALIFICATION: BLOCKED'
    exit 1
fi
echo 'EXTENDED STRICT QUALIFICATION: automated suites PASS; architecture and full release certificate remain separate'
