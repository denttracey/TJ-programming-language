#!/usr/bin/env bash
# Clean-source qualification: never reuse a previous run's binaries or objects.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD
MODE=${1:-nightly}
FORMAT=${2:-}
[ -z "$FORMAT" ] || [ "$FORMAT" = --platform-format ] || exit 2
case "$MODE" in nightly|fast) ;; *) echo 'Usage: qualify-consolidated.sh [nightly|fast] [--platform-format]' >&2; exit 2;; esac
mkdir -p verification
OUT=$(mktemp -d "$ROOT/verification/consolidated.XXXXXX")
STATUS="$OUT/status.tsv"
: > "$STATUS"
finish() {
    rc=$?; trap - EXIT
    # A successful process exit is not enough: every required gate must finish.
    if [ "$rc" = 0 ] && ! grep -q '^qualification_complete[[:space:]]PASS$' "$STATUS"; then rc=1; fi
    printf 'overall\t%s\n' "$rc" >> "$STATUS"
    DEST=$ROOT; [ ! -d "$HOME/Desktop" ] || DEST=$HOME/Desktop
    archive="$DEST/tj-consolidated-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
    tar -czf "$archive" -C "$ROOT" "${OUT#"$ROOT/"}"
    cat "$STATUS"; echo "Upload: $archive"; exit "$rc"
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
run() {
    local name=$1; shift
    if "$@" 2>&1 | tee "$OUT/$name.log"; then printf '%s\tPASS\n' "$name" >> "$STATUS"
    else local rc=$?; printf '%s\tFAIL (%s)\n' "$name" "$rc" >> "$STATUS"; return "$rc"; fi
}
while IFS= read -r name; do unset "$name"; done < <(compgen -v | grep '^TJ_' || true)
export TJ_PATH="$ROOT" TJ_BUILD_SCRIPTS_ROOT="$ROOT"
# Keep object caches outside the evidence tarball.
CACHE=$(mktemp -d "$ROOT/verification/consolidated-cache.XXXXXX")
export TJ_CACHE_DIR="$CACHE"
{ uname -a; clang --version; go version; python3 --version; } > "$OUT/platform.txt"
run manifest python3 scripts/test/check-consolidated-manifest.py
run r24-release-policy-unit python3 tests/native_r24_release_policy.py
python3 -c 'import hashlib; print(hashlib.sha256(open("docs/releases/CONSOLIDATED_MANIFEST.json","rb").read()).hexdigest())' > "$OUT/source-manifest.sha256"
run r24-root-graph-build clang -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -pthread -DNDEBUG tests/native_r24_root_graph_unit.c -lm -o "$OUT/r24-root-graph"
for gc in full generational; do
    run "r24-root-graph-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 "$OUT/r24-root-graph"
done
run r26-workspace-build clang -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -pthread -DNDEBUG tests/native_r26_workspace.c -lm -o "$OUT/r26-workspace"
run r26-workspace env ASAN_OPTIONS=detect_leaks=0 "$OUT/r26-workspace"
run native-gui-backends python3 tests/native_gui_backends.py
run r25-graph-build clang -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -pthread -DNDEBUG tests/native_r25_graph_unit.c -lm -o "$OUT/r25-graph"
for gc in full generational; do
    run "r25-graph-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 "$OUT/r25-graph"
done
# Keep the expected count explicit; a corpus change must be reviewed.
STRICT_CORPUS_COUNT=312
if [ "$MODE" = nightly ]; then
    run strict-corpus-preflight python3 tests/native_strict_coverage.py --corpus-only --expected-count "$STRICT_CORPUS_COUNT"
fi
if [ "$FORMAT" = --platform-format ]; then
    run platform-format python3 scripts/test/platform-format-runtime.py
    run formatting python3 scripts/test/check-consolidated-manifest.py
else
    run formatting python3 scripts/test/format-runtime.py
fi
run runtime-hygiene python3 scripts/test/check-runtime-hygiene.py
run doc-status python3 scripts/test/check-doc-status.py
run go-test go test ./...
run r231-parallel-runtime-asan python3 tests/native_parallel_runtime_units.py --asan --report-json "$OUT/r231-parallel-asan.json"
if [ "$MODE" = nightly ]; then
    run r231-parallel-gc-tsan python3 tests/native_parallel_runtime_units.py --tsan --units native_gc_parallel_unit --report-json "$OUT/r231-parallel-tsan.json"
fi
run r11-native-audit-build clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r11_audit_unit.c -lm -o "$OUT/r11-native-audit"
run r11-native-audit env ASAN_OPTIONS=detect_leaks=0 "$OUT/r11-native-audit"
run r12-native-audit-generational env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE=generational TJ_GC_STRESS_EVERY=1 "$OUT/r11-native-audit"
run db-handle-build clang -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -pthread tests/native_db_handle_unit.c -lm -o "$OUT/db-handle"
run db-handle env ASAN_OPTIONS=detect_leaks=0 "$OUT/db-handle"
run db-handle-generational env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE=generational TJ_GC_STRESS_EVERY=1 "$OUT/db-handle"
if [ "$MODE" = nightly ]; then
    run db-handle-tsan-build clang -O1 -g -fsanitize=thread -pthread tests/native_db_handle_unit.c -lm -o "$OUT/db-handle-tsan"
    run db-handle-tsan env TSAN_OPTIONS=halt_on_error=1 python3 tests/run_bounded.py --retry-tsan -- "$OUT/db-handle-tsan"
fi
run r15-gc-policy-build clang -O1 -g -fsanitize=address,undefined -pthread tests/native_gc_policy_unit.c -lm -o "$OUT/r15-gc-policy"
run r15-gc-policy env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE=generational TJ_GC_NURSERY_ADAPTIVE=1 TJ_GC_NURSERY_BYTES=4096 "$OUT/r15-gc-policy"
run r18-ownership-build clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r18_ownership_unit.c -lm -o "$OUT/r18-ownership"
for gc in full generational; do
    run "r18-ownership-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 "$OUT/r18-ownership"
done
run r19-packed-fill-build clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r19_packed_fill_unit.c -lm -o "$OUT/r19-packed-fill"
for gc in full generational; do
    run "r19-packed-fill-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_RUNTIME_PROFILE=1 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 "$OUT/r19-packed-fill"
done
run r20-timing-validation python3 tests/native_r20_timing.py
for profile in enabled disabled; do
    # macOS Bash 3.2 with nounset rejects expansion of an empty array.
    # Use explicit branches so both builds run without optional array expansion.
    if [ "$profile" = disabled ]; then
        run "r20-immutable-${profile}-build" clang -O1 -g -fsanitize=address,undefined -pthread -DTJ_DISABLE_PACKED_PROFILE tests/native_r20_immutable_rows_unit.c -lm -o "$OUT/r20-immutable-$profile"
    else
        run "r20-immutable-${profile}-build" clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r20_immutable_rows_unit.c -lm -o "$OUT/r20-immutable-$profile"
    fi
    for gc in full generational; do
        run "r20-immutable-${profile}-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_RUNTIME_PROFILE=1 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 "$OUT/r20-immutable-$profile"
    done
done
for profile in enabled disabled; do
    if [ "$profile" = disabled ]; then
        run "r21-transfer-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread -DTJ_DISABLE_PACKED_PROFILE tests/native_r21_transfer_unit.c -lm -o "$OUT/r21-transfer-$profile"
    else
        run "r21-transfer-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r21_transfer_unit.c -lm -o "$OUT/r21-transfer-$profile"
    fi
    for gc in full generational; do
        run "r21-transfer-$profile-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 TJ_COMPILER_R6_VECTORS=1 "$OUT/r21-transfer-$profile"
    done
done
for profile in enabled disabled; do
    if [ "$profile" = disabled ]; then
        run "r22-remap-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread -DTJ_DISABLE_PACKED_PROFILE tests/native_r22_remap_unit.c -lm -o "$OUT/r22-remap-$profile"
    else
        run "r22-remap-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r22_remap_unit.c -lm -o "$OUT/r22-remap-$profile"
    fi
    for gc in full generational; do
        run "r22-remap-$profile-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_RUNTIME_PROFILE=1 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 "$OUT/r22-remap-$profile"
    done
done
for profile in enabled disabled; do
    if [ "$profile" = disabled ]; then
        run "r23-cfg-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread -DTJ_DISABLE_PACKED_PROFILE tests/native_r23_cfg_unit.c -lm -o "$OUT/r23-cfg-$profile"
    else
        run "r23-cfg-$profile-build" clang -O1 -g -fsanitize=address,undefined -pthread tests/native_r23_cfg_unit.c -lm -o "$OUT/r23-cfg-$profile"
    fi
    for gc in full generational; do
        run "r23-cfg-$profile-$gc" env ASAN_OPTIONS=detect_leaks=0 TJ_RUNTIME_PROFILE=1 TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_ENABLE_FIBERS=0 "$OUT/r23-cfg-$profile"
    done
done
if [ "$MODE" = nightly ]; then
    run r25-malformed-source-fuzz go test ./internal/tj -run '^$' -fuzz '^FuzzR25MalformedFrontend$' -fuzztime=10s -parallel=2
    run r11-sugar-fuzz go test ./internal/tj -run '^$' -fuzz '^FuzzR11TokenSugar$' -fuzztime=8s -parallel=2
fi
run generate sh selfhost/build.sh
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1
C0="$OUT/tjc-stage0"; C2="$OUT/tjc-stage2-rebuilt"
# Install trusted assets alongside out-of-tree compiler binaries. Tests that
# intentionally clear TJ_* still resolve assets from the compiler location.
# Copy instead of linking: the installation resolver rejects redirected assets.
assets=("$ROOT/runtime" "$ROOT/dist")
if [ -d "$ROOT/third_party" ]; then
    assets+=("$ROOT/third_party")
fi
run r231-stage-install-assets cp -R "${assets[@]}" "$OUT/"
run stage0 go build -o "$C0" ./cmd/tjc
run r18-production-no-text-finalizer python3 tests/native_r18_no_text_finalizer.py "$C0"
run stage1 "$C0" build selfhost/compiler_driver.tj -O3 -o "$OUT/tjc-stage1"
run stage2-ir "$OUT/tjc-stage1" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/stage2.ll"
run stage2-link sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/stage2.ll" "$OUT/tjc-stage2" -O3
run rebuilt-ir "$OUT/tjc-stage2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/rebuilt.ll"
run ir-parity cmp "$OUT/stage2.ll" "$OUT/rebuilt.ll"
run rebuilt-link sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/rebuilt.ll" "$C2" -O3
run binary-parity sh scripts/bootstrap/compare-binaries.sh "$OUT/tjc-stage2" "$C2"
run r25-graph-selfhost-emit env TJ_COMPILER_R25_GRAPH=1 TJ_COMPILER_WORKERS=4 "$C2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/r25-graph-selfhost.ll"
run r25-graph-selfhost-parity cmp "$OUT/rebuilt.ll" "$OUT/r25-graph-selfhost.ll"
run r231-native-install-security python3 tests/native_r231_install_security.py "$C0" "$C2"
run r24-artifacts python3 tests/native_r24_artifacts.py "$C0" "$C2"
run r24-cache-integrity python3 tests/native_r24_cache.py "$C0" "$C2"
for compiler in "$C0" "$C2"; do
    role=$(basename "$compiler")
    run "r24-root-graph-model-$role" python3 tests/native_r24_root_model.py "$compiler"
    run "r25-graph-model-$role" python3 tests/native_r25_graph_model.py "$compiler"
done
run r25-graph-execution python3 tests/native_strict_selfchecks.py "$C0" "$C2" --native-graph --cases native_gc_roots_test native_cfg_call_test native_nested_loop_control_test native_structured_managed_test native_managed_parallel_test --report-json "$OUT/r25-graph-execution.json"
run r19-native-packed-fill python3 tests/native_r19_packed_fill.py "$C0" "$C2"
run r21-transfer-parity python3 tests/native_r21_transfer.py "$C0" "$C2" --report-json "$OUT/r21-transfer-parity.json"
run r22-block-primitives python3 tests/native_r22_block_primitives.py "$C0" "$C2" --report-json "$OUT/r22-block-primitives.json"
run r23-native-abi python3 tests/native_r23_abi.py "$C0" "$C2" --report-json "$OUT/r23-native-abi.json"
for compiler in "$C0" "$C2"; do
    role=$(basename "$compiler")
    run "r23-cfg-model-build-$role" "$compiler" build tests/structured_r23_cfg_model_test.tj -O3 -o "$OUT/r23-cfg-model-$role"
    for gc in full generational; do
        run "r23-cfg-model-$role-$gc" env TJ_GC_MODE="$gc" TJ_GC_STRESS_EVERY=1 "$OUT/r23-cfg-model-$role"
    done
done
run r20-frozen-render python3 tests/native_target_tape_ablation.py "$C2" --frozen-render --skip-selfhost --report-json "$OUT/r20-frozen-render.json"
run r20-columnar-render python3 tests/native_target_tape_ablation.py "$C2" --columnar --skip-selfhost --report-json "$OUT/r20-columnar-render.json"
run signatures python3 tests/native_signature_dispatch.py "$C0" "$C2"
run r12-typed-http python3 tests/native_http_result.py "$C0" "$C2"
# Catch unnamespaced tracker/library regressions before the expensive nightly matrix.
run r131-tracker-selfchecks python3 tests/native_strict_selfchecks.py "$C0" "$C2" --constructor-lifetimes --cases af_network_policy_test af_protocol_validation_test bt_buffered_frames_test bt_network_test bt_peer_manager_test bt_typed_tracker_test --report-json "$OUT/r131-tracker-selfchecks.json"
run r131-https-tracker python3 tests/https_tracker_integration.py "$C0" "$C2"
run r132-https-client python3 tests/native_web.py --https-only "$C0" "$C2"
run r133-propagation-diagnostic python3 tests/native_propagation_edges.py --only '^user_name_collides_with_generated$' "$C0" "$C2"
run r13-compiler-profile python3 tests/native_compilation_profile.py "$C0" "$C2" --sources examples/hello.tj examples/native_cfg_mutable_aggregate_test.tj --trials 2 --gc full --require-profile --report-json "$OUT/compiler-profile.json"
run r14-statement-abi bash -c 'for name in sirStatements sirScopedStatements sirBadStmt; do grep -q "^define i64 @tj_fn_$name(" "$1" || exit 1; done' _ "$OUT/rebuilt.ll"
run r14-control-flow python3 tests/native_strict_selfchecks.py "$C0" "$C2" --cases native_nested_loop_control_test native_structured_effects_test native_cfg_call_test --report-json "$OUT/r14-control-flow.json"
run r15-packed-lowering python3 tests/native_strict_selfchecks.py "$C0" "$C2" --cases native_cfg_call_test native_structured_managed_test chained_methods_test native_compound_aggregate_test map_keys_test --report-json "$OUT/r15-packed-lowering.json"
run r15-worker-reuse bash scripts/test/test-native-persistent-arenas.sh "$C2" "$OUT/r15-worker-reuse"
run r16-packed-cfg-calls python3 tests/native_strict_selfchecks.py "$C0" "$C2" --cases native_call_opt_test native_cfg_call_test native_nested_loop_control_test native_structured_effects_test native_private_cfg_test architecture_backend_test architecture_direct_backend_test generic_results_test --report-json "$OUT/r16-packed-cfg-calls.json"
run r17-structured-effects python3 tests/native_strict_selfchecks.py "$C0" "$C2" --cases native_gc_roots_test native_managed_parallel_test native_dynamic_sync_test --report-json "$OUT/r17-structured-effects.json"
for compiler in "$C0" "$C2"; do
    role=$(basename "$compiler")
    run "r17-root-layout-$role" "$compiler" build tests/structured_root_cfg_model_test.tj -O3 -o "$OUT/r17-root-layout-$role"
    for collector in full generational; do
        run "r17-root-layout-$role-$collector" env TJ_GC_MODE="$collector" TJ_GC_STRESS_EVERY=1 "$OUT/r17-root-layout-$role"
    done
done
for compiler in "$C0" "$C2"; do
    role=$(basename "$compiler")
    run "verifier-$role" "$compiler" build tests/structured_ir_model_test.tj -O0 -o "$OUT/verifier-$role"
    for collector in full generational; do
        run "verifier-$role-$collector" env TJ_GC_MODE="$collector" TJ_GC_STRESS_EVERY=1 "$OUT/verifier-$role"
    done
done
run critical-allocations python3 tests/native_critical_allocations.py "$C0" "$C2"
run source-allocations python3 tests/native_allocation_sources.py "$C0" "$C2"
run direct-fields python3 tests/native_direct_fields.py "$C0" "$C2" --benchmark --report-json "$OUT/direct-fields.json"
run scalar-constructors python3 tests/native_scalar_constructors.py "$C0" "$C2" --report-json "$OUT/scalar-constructors.json"
run typed-cfg-lifetimes python3 tests/native_typed_cfg_lifetimes.py "$C0" "$C2" --report-json "$OUT/typed-cfg-lifetimes.json"
run temporary-lifetimes python3 tests/native_temporary_lifetimes.py "$C0" "$C2" --report-json "$OUT/temporary-lifetimes.json"
run virtual-dispatch python3 tests/native_virtual_dispatch.py "$C0" "$C2"
run collection-mutation python3 tests/native_collection_mutation.py "$C0" "$C2"
run phase5-native python3 tests/native_phase5.py "$C0" "$C2"
run phase5-automatic python3 tests/native_automatic_buffers.py "$C0" "$C2"
run phase6-ffi python3 tests/native_phase6_ffi.py "$C0" "$C2"
run private-aggregate-calls python3 tests/native_private_aggregate_calls.py "$C0" "$C2" --report-json "$OUT/private-aggregate-calls.json"
run private-aggregate-abi python3 tests/native_private_aggregate_abi.py "$C0" "$C2" --report-json "$OUT/private-aggregate-abi.json"
run reference-mutable-abi python3 tests/native_reference_mutable_abi.py "$C0" "$C2" --report-json "$OUT/reference-mutable-abi.json"
run direct-reference-return python3 tests/native_direct_reference_return.py "$C0" "$C2" --report-json "$OUT/direct-reference-return.json"
run direct-reference-return-sanitizers python3 tests/native_direct_reference_return.py "$C0" "$C2" --sanitize --report-json "$OUT/direct-reference-return-sanitizers.json"
run revision-critical python3 tests/native_revision_critical.py "$C0" "$C2" --report-json "$OUT/revision-critical.json"
run raw-reference-index python3 tests/native_raw_reference_index.py "$C0" "$C2" --report-json "$OUT/raw-reference-index.json"
run compiler-cache bash scripts/test/test-r4-cache.sh
run inline-fields bash scripts/test/test-r5-inline.sh
run r10-parser python3 tests/native_r10_parser.py "$C0" "$C2" --report-json "$OUT/r10-parser.json"
run r9-numeric bash scripts/test/test-r9-numeric.sh "$C0" "$C2"
run r9-expression bash scripts/test/test-r9-expression.sh "$C0" "$C2"
run r8-numeric-ownership bash scripts/test/test-r8-numeric.sh "$C0" "$C2"
run r7-worker-regions bash scripts/test/test-r7-workers.sh
run r7-variable-stream bash scripts/test/test-r7-stream.sh
run inline-vectors bash scripts/test/test-r6-vectors.sh
run direct-stream-unit bash scripts/test/test-r6-stream-unit.sh
run direct-stream python3 tests/native_r6_stream.py "$C2" --report-json "$OUT/direct-stream.json"
run raw-format-span python3 tests/native_raw_format_span.py "$C0" "$C2" --report-json "$OUT/raw-format-span.json"
# Separately bootstrap with the experimental features actually enabled.
# Never reuse the default IR or assert binary parity across different modes.
FEATURES=(TJ_COMPILER_SCALAR_CONSTRUCTOR_IR=1 TJ_COMPILER_SCALAR_FIELD_IR=1 TJ_COMPILER_DIRECT_FIELDS=1 TJ_COMPILER_CLASS_NULL_REUSE=1 TJ_COMPILER_LOOP_ROOT_LIFETIME=1 TJ_COMPILER_CROSS_BLOCK_LIFETIME=1 TJ_COMPILER_PRIVATE_AGGREGATE_CALLS=1 TJ_COMPILER_NATIVE_AGGREGATE_ABI=1 TJ_COMPILER_NATIVE_AGGREGATE_REFS=1 TJ_COMPILER_NATIVE_AGGREGATE_MUTATION=1)
run enabled-ir env "${FEATURES[@]}" "$C2" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/enabled.ll"
run enabled-link sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/enabled.ll" "$OUT/tjc-enabled" -O3
run enabled-rebuilt-ir env "${FEATURES[@]}" "$OUT/tjc-enabled" emit-ir selfhost/compiler_driver.tj -O3 -o "$OUT/enabled-rebuilt.ll"
run enabled-ir-parity cmp "$OUT/enabled.ll" "$OUT/enabled-rebuilt.ll"
run enabled-rebuilt-link sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/enabled-rebuilt.ll" "$OUT/tjc-enabled-rebuilt" -O3
run enabled-binary-parity sh scripts/bootstrap/compare-binaries.sh "$OUT/tjc-enabled" "$OUT/tjc-enabled-rebuilt"
run enabled-compiler-constructors python3 tests/native_scalar_constructors.py "$OUT/tjc-enabled-rebuilt" --report-json "$OUT/enabled-compiler-constructors.json"

run enabled-compiler-cfg-lifetimes python3 tests/native_typed_cfg_lifetimes.py "$OUT/tjc-enabled-rebuilt" --report-json "$OUT/enabled-compiler-cfg-lifetimes.json"
run enabled-compiler-private-aggregate-calls python3 tests/native_private_aggregate_calls.py "$OUT/tjc-enabled-rebuilt" --report-json "$OUT/enabled-compiler-private-aggregate-calls.json"
run enabled-compiler-private-aggregate-abi python3 tests/native_private_aggregate_abi.py "$OUT/tjc-enabled-rebuilt" --report-json "$OUT/enabled-compiler-private-aggregate-abi.json"
run enabled-compiler-reference-mutable-abi python3 tests/native_reference_mutable_abi.py "$OUT/tjc-enabled-rebuilt" --report-json "$OUT/enabled-compiler-reference-mutable-abi.json"
# The historical optimization-ablation nightly intentionally tests defaults.
# Execute the explicit independent self-check corpus with every new switch set.
if [ "$MODE" = nightly ]; then
    run enabled-cfg-execution python3 tests/native_strict_cfg_regression.py "$C0" "$OUT/tjc-enabled-rebuilt" --constructor-lifetimes --report-json "$OUT/enabled-cfg-execution.json"
    run enabled-selfcheck-execution python3 tests/native_strict_selfchecks.py "$C0" "$OUT/tjc-enabled-rebuilt" --constructor-lifetimes --report-json "$OUT/enabled-selfcheck-execution.json"
fi
# Release tests choose their own backend settings. Keep fresh cache isolation.
unset TJ_COMPILER_INTERNALS TJ_COMPILER_BACKEND TJ_COMPILER_WORKERS
run "$MODE" bash test.sh "$MODE" ${FORMAT:+"$FORMAT"} "$C0" "$C2"
if [ "$MODE" = nightly ]; then cp verification/scoreboard.json "$OUT/scoreboard.json"; cp verification/native-retirement.json "$OUT/native-retirement.json"; fi
# Newly added random/UDP probe additionally proves patched code reached IR.
if [ "$MODE" = nightly ]; then
    run random-provenance python3 scripts/test/network-random-retest.py "$C0" "$C2"
    probe=$(sed -n 's/^Evidence directory: //p' "$OUT/random-provenance.log" | tail -1)
    cp "$probe/status.json" "$OUT/network-random-status.json"
    run strict-coverage python3 tests/native_strict_coverage.py "$C0" "$C2" --expected-count "$STRICT_CORPUS_COUNT" --report-json "$OUT/strict-coverage.json"
    run graph-strict-coverage python3 tests/native_strict_coverage.py "$C0" "$C2" --native-graph --expected-count "$STRICT_CORPUS_COUNT" --report-json "$OUT/graph-strict-coverage.json"
    run enabled-strict-coverage python3 tests/native_strict_coverage.py "$C0" "$OUT/tjc-enabled-rebuilt" --constructor-lifetimes --expected-count "$STRICT_CORPUS_COUNT" --report-json "$OUT/enabled-strict-coverage.json"
    # Functional integrations are independent of the default optimization-ablation
    # nightly. Compiler wrappers reapply the features after subprocess env filtering.
    E0="$OUT/enabled-stage0-driver"; E2="$OUT/enabled-stage2-driver"
    run enabled-driver0 python3 scripts/test/make-enabled-compiler.py "$C0" "$E0" "${FEATURES[@]}"
    run enabled-driver2 python3 scripts/test/make-enabled-compiler.py "$OUT/tjc-enabled-rebuilt" "$E2" "${FEATURES[@]}"
    run enabled-network env TJ_REGRESSION_COMPILER0="$E0" TJ_REGRESSION_COMPILER2="$E2" sh scripts/test/test-network-regression.sh all
    run enabled-web sh scripts/test/test-web-library.sh "$E0" "$E2"
    run enabled-standard-libraries python3 tests/native_standard_libraries.py "$E0" "$E2"
    run enabled-gui sh scripts/test/test-native-gui.sh "$E0" "$E2"
    run enabled-archive-gui python3 tests/native_archive_gui.py "$E0" "$E2"
    run enabled-gui-sanitizers python3 tests/native_gui_sanitizers.py "$E0" "$E2"
    run enabled-torrent-gui sh scripts/test/test-native-torrent-gui.sh "$E0" "$E2"
    run enabled-native-sanitizers env TJ_SANITIZER_FIXTURES='native_phase6_root_handoff_test native_phase6_calls_test native_phase6_broader_regions_test phase_i_callable_parallel_test af_numeric_map_key_test' sh scripts/test/test-native-sanitizers.sh all "$E0" "$E2"
    run enabled-generational python3 tests/native_generational_gc.py "$E0" "$E2"
    run enabled-gc-tuning python3 tests/native_gc_qualification.py "$E0" "$E2"
    run enabled-web-sanitizers python3 tests/native_web_sanitizers.py "$E0" "$E2"
    run enabled-scoreboard python3 tests/native_scoreboard.py "$E2" --report-json "$OUT/enabled-scoreboard.json"
fi
printf 'scope\t%s automated; interactive GUI and other platforms separate\n' "$MODE" >> "$STATUS"
printf 'qualification_complete\tPASS\n' >> "$STATUS"
