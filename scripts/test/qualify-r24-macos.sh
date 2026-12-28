#!/bin/bash
set -euo pipefail
DEST="$HOME/Desktop/tj-phase6-r24-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DEST/performance" "$DEST/baseline"
LOG="$DEST/qualification-output.log"
: > "$LOG"
RC=0
finish() {
    local status=$?
    trap - EXIT
    if [ "$RC" -eq 0 ]; then RC=$status; fi
    local output="$HOME/Desktop/tj-r24-output-$(date +%Y%m%d-%H%M%S).tar.gz"
    local items=(qualification-output.log performance)
    [ ! -d "$DEST/tj-src/verification" ] || items+=(tj-src/verification)
    tar -czf "$output" -C "$DEST" "${items[@]}" || RC=1
    printf '\nFinal exit code: %s\nSource: %s\nUpload: %s\n' "$RC" "$DEST/tj-src" "$output"
    exit "$RC"
}
trap finish EXIT
find_file() {
    for dir in "$HOME/Desktop" "$HOME/Downloads"; do
        if [ -f "$dir/$1" ]; then printf '%s\n' "$dir/$1"; return 0; fi
    done
    echo "Missing file: $1" >&2; return 1
}
run_logged() {
    local logfile="$1"; shift
    "$@" 2>&1 | tee "$logfile" || { local status=$?; if [ "$RC" -eq 0 ]; then RC=$status; fi; }
}
ZIP=$(find_file tj-src-phase6-r24-architecture-preview.zip)
unzip -q "$ZIP" -d "$DEST"
cd "$DEST/tj-src"
run_logged "$LOG" bash scripts/test/qualify-consolidated.sh nightly --platform-format
if [ "$RC" -ne 0 ]; then echo 'Nightly incomplete; preserving logs.'; exit "$RC"; fi
NEW=$(find "$PWD/verification" -type f -name tjc-stage2-rebuilt -print -quit)
test -n "$NEW"; test -x "$NEW"
IR="$(dirname "$NEW")/rebuilt.ll"
test -s "$IR"
OLDZIP=$(find_file tj-src-phase6-r23.1-security-hardening-preview.zip)
BASELINE=$(find_file tj-r23.1-output-20261211-200531.tar.gz)
OLD="$DEST/performance/baseline-timed"
OLDPROFILE="$DEST/performance/baseline-profile"
FAST="$DEST/performance/candidate-timed"
MEMBER=$(tar -tzf "$BASELINE" | awk '/\/tjc-stage2-rebuilt$/ && !found {print; found=1}')
test -n "$MEMBER"
tar -xOf "$BASELINE" "$MEMBER" > "$OLDPROFILE"
tar -xOf "$BASELINE" "${MEMBER%/*}/rebuilt.ll" > "$DEST/baseline/rebuilt.ll"
chmod +x "$OLDPROFILE"
unzip -q "$OLDZIP" -d "$DEST/baseline"
COMMON="$DEST/baseline/tj-src"
(cd "$COMMON" && sh selfhost/build.sh)
test -s "$COMMON/selfhost/compiler_driver.tj"
mkdir -m 700 "$DEST/bench-cache"
export TJ_CACHE_DIR="$DEST/bench-cache"
run_logged "$DEST/performance/baseline-link.log" env TJ_NATIVE_PACKED_PROFILE=0 sh "$COMMON/dist/scripts/link-native.sh" "$COMMON/runtime/tj_runtime.c" "$DEST/baseline/rebuilt.ll" "$OLD" -O3
run_logged "$DEST/performance/candidate-link.log" env TJ_NATIVE_PACKED_PROFILE=0 sh dist/scripts/link-native.sh runtime/tj_runtime.c "$IR" "$FAST" -O3
if [ "$RC" -ne 0 ] || [ ! -x "$FAST" ] || [ ! -x "$OLD" ]; then exit 1; fi
for workers in 1 auto; do
    run_logged "$DEST/performance/revision-$workers.log" python3 tests/native_compilation_profile.py "$OLD" "$FAST" --profile-compilers "$OLDPROFILE" "$NEW" --source-tree "$COMMON" --sources selfhost/compiler_driver.tj --workers "$workers" --trials 7 --timing-retries 3 --require-profile --report-json "$DEST/performance/revision-$workers.json"
done
run_logged "$DEST/performance/root-graph-ablation.log" python3 tests/native_compilation_profile.py "$FAST" "$FAST" --profile-compilers "$NEW" "$NEW" --candidate-root-graph --source-tree "$COMMON" --sources selfhost/compiler_driver.tj --workers auto --gc full generational --trials 7 --timing-retries 3 --require-profile --require-identical-ir --report-json "$DEST/performance/root-graph-ablation.json"
exit "$RC"
