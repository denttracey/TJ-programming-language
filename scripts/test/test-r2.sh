#!/usr/bin/env bash
# R2 execution and packed representation qualification; optional frozen R1 comparison.
set -u
cd "$(dirname "$0")/../.."
if [ "$#" -ne 2 ] && [ "$#" -ne 4 ]; then echo 'Usage: test-r2.sh STAGE0 STAGE2 [R1_COMPILER R1_SOURCE_TREE]' >&2; exit 2; fi
mkdir -p verification/r2
OUT=verification/r2
STATUS="$OUT/status.tsv"
: > "$STATUS"
failed=0
run(){
    local name=$1; shift
    if (set -o pipefail; "$@" 2>&1 | tee "$OUT/$name.log"); then printf '%s\tPASS\n' "$name" >> "$STATUS"; else printf '%s\tFAIL\n' "$name" >> "$STATUS"; failed=1; fi
}
C0=$1; C2=$2
run revision bash scripts/test/test-revision.sh "$C0" "$C2"
run packed python3 tests/native_phase6_packed_compiler.py "$C0" "$C2"
run columnar python3 tests/native_target_tape_ablation.py "$C2" --columnar --report-json "$OUT/columnar.json"
run compact-target python3 tests/native_target_tape_ablation.py "$C2" --native --report-json "$OUT/compact-target.json"
if [ "$#" -eq 4 ]; then
    run allocation python3 tests/native_allocation_revision.py "$3" "$C2" --source-tree "$4" --trials 3 --report-json "$OUT/allocation.json"
else
    printf 'allocation\tNOT_RUN (R1 compiler and frozen tree not supplied)\n' >> "$STATUS"
fi
printf 'overall\t%s\n' "$failed" >> "$STATUS"
cat "$STATUS"
DEST=$PWD; [ ! -d "$HOME/Desktop" ] || DEST=$HOME/Desktop
archive="$DEST/tj-r2-execution-$(uname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
# Include only JSON/log evidence, not binaries or object caches.
files=(verification/r2)
for f in verification/revision-critical.json verification/reference-mutable-abi.json verification/example-execution.json verification/example-fixtures.json verification/example-fixtures-logs; do [ ! -e "$f" ] || files+=("$f"); done
tar -czf "$archive" "${files[@]}" || exit 1
echo "Upload: $archive"
exit "$failed"
