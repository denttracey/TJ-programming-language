#!/usr/bin/env bash
# R10 execution, inline-field GC, worker determinism, and frozen-source comparison.
set -u
cd "$(dirname "$0")/../.."
if [ "$#" -ne 2 ] && [ "$#" -ne 4 ]; then echo 'Usage: test-r10.sh STAGE0 STAGE2 [R9_COMPILER R9_SOURCE_TREE]' >&2; exit 2; fi
mkdir -p verification
OUT=$(mktemp -d "$PWD/verification/r10.XXXXXX")
STATUS="$OUT/status.tsv"
: > "$STATUS"
failed=0
run(){
    local name=$1; shift
    if (set -o pipefail; "$@" 2>&1 | tee "$OUT/$name.log"); then printf '%s\tPASS\n' "$name" >> "$STATUS"; else printf '%s\tFAIL\n' "$name" >> "$STATUS"; failed=1; fi
}
C0=$1; C2=$2
run r10-parser python3 tests/native_r10_parser.py "$C0" "$C2" --report-json "$OUT/r10-parser.json"
run r9-numeric bash scripts/test/test-r9-numeric.sh "$C0" "$C2"
run r9-expression bash scripts/test/test-r9-expression.sh "$C0" "$C2"
run numeric-ownership bash scripts/test/test-r8-numeric.sh "$C0" "$C2"
run worker-regions bash scripts/test/test-r7-workers.sh
run variable-stream bash scripts/test/test-r7-stream.sh
run inline-vectors bash scripts/test/test-r6-vectors.sh
run direct-stream-unit bash scripts/test/test-r6-stream-unit.sh
run direct-stream python3 tests/native_r6_stream.py "$C2" --selfhost --report-json "$OUT/direct-stream.json"
run resource-policy python3 tests/native_phase6_resource.py "$C0" "$C2"
run ir-regions python3 tests/native_phase6_ir_pipeline.py "$C0" "$C2"
run inline-fields bash scripts/test/test-r5-inline.sh
run compiler-cache bash scripts/test/test-r4-cache.sh
run parallel-determinism python3 tests/native_phase6_parallel.py "$C0" "$C2"
run raw-format python3 tests/native_raw_format_span.py "$C0" "$C2" --report-json "$OUT/raw-format.json"
run raw-reference-index python3 tests/native_raw_reference_index.py "$C0" "$C2" --report-json "$OUT/raw-reference-index.json"
run revision bash scripts/test/test-revision.sh "$C0" "$C2"
run packed python3 tests/native_phase6_packed_compiler.py "$C0" "$C2"
run columnar python3 tests/native_target_tape_ablation.py "$C2" --columnar --report-json "$OUT/columnar.json"
run compact-target python3 tests/native_target_tape_ablation.py "$C2" --native --report-json "$OUT/compact-target.json"
run blocking-io python3 tests/native_blocking_io_diagnostic.py "$PWD" "$C0" "$C2" --revision R10 --trials 100 --report-json "$OUT/blocking-io.json"
if [ "$#" -eq 4 ]; then
    # Freeze output flags so the comparison measures the compiler executable,
    # not a change in the generated program.
    run allocation python3 tests/native_allocation_revision.py "$3" "$C2" --source-tree "$4" --trials 3 --raw-ref-index 0 --raw-format-span 0 --require-equal-ir --peak-rss --report-json "$OUT/allocation.json"
    run parallel-benchmark python3 tests/native_r5_parallel.py "$3" "$C2" --source-tree "$4" --workers 1 2 4 6 --trials 3 --report-json "$OUT/parallel-benchmark.json"
    run adaptive-workers python3 tests/native_r10_worker_policy.py "$C2" --source-tree "$4" --trials 3 --report-json "$OUT/adaptive-workers.json"
    run lock-profile python3 bench/native_r7_lock_profile.py "$3" "$C2" --source-tree "$4" --ablations --report-json "$OUT/lock-profile.json"
    run memory-policy python3 tests/native_r4_memory_policy.py "$C2" --source-tree "$4" --report-json "$OUT/memory-policy.json"
else
    printf 'allocation\tNOT_RUN (R9 compiler and frozen tree not supplied)\n' >> "$STATUS"
fi
printf 'overall\t%s\n' "$failed" >> "$STATUS"
cat "$STATUS"
DEST=$PWD; [ ! -d "$HOME/Desktop" ] || DEST=$HOME/Desktop
archive="$DEST/tj-r10-execution-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
files=("${OUT#"$PWD/"}")
for f in verification/revision-critical.json verification/reference-mutable-abi.json verification/example-execution.json verification/example-fixtures.json verification/example-fixtures-logs; do [ ! -e "$f" ] || files+=("$f"); done
tar -czf "$archive" "${files[@]}" || exit 1
echo "Upload: $archive"
exit "$failed"
