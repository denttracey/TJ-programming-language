#!/bin/sh
# Continue after successful nightly gates through Phase 6 IR qualification.
# Optional third argument explicitly selects a later gate; keep prior logs.
set -eu
cd "$(dirname "$0")/../.."
gates='regions calls af-closeout math web gui gui-sanitizers torrent-gui propagation network sanitizers gc web-sanitizers scoreboard'
if [ "${1:-}" = --list ]; then printf '%s\n' $gates; exit 0; fi
[ "$#" -ge 2 ] && [ "$#" -le 3 ] && [ -x "$1" ] && [ -x "$2" ] || { echo 'Usage: resume-nightly-regions.sh STAGE0 STAGE2 [START_GATE]' >&2; exit 2; }
c0="$1"; c2="$2"; start=${3:-regions}
case " $gates " in *" $start "*) ;; *) echo "Unknown gate: $start; use --list" >&2; exit 2;; esac
export TJ_PATH="$PWD" TJ_REGRESSION_COMPILER0="$c0" TJ_REGRESSION_COMPILER2="$c2"
mkdir -p verification/nightly-regions-continuation
status=verification/nightly-regions-continuation/status.tsv
active=0
run_gate() {
    gate=$1; shift
    [ "$gate" != "$start" ] || active=1
    if [ "$active" = 0 ]; then return 0; fi
    printf '\n=== nightly gate: %s ===\n' "$gate"
    if "$@"; then
        printf '%s\tPASS\n' "$gate" >> "$status"
        echo "GATE PASS: $gate"
    else
        rc=$?
        printf '%s\tFAIL (%s)\n' "$gate" "$rc" >> "$status"
        echo "GATE FAILED: $gate (exit $rc); resume with third argument: $gate" >&2
        exit "$rc"
    fi
}
echo "=== nightly continuation: $start onward; retain earlier successful logs ==="
run_gate regions python3 tests/native_phase6_broader_regions.py "$c0" "$c2"
run_gate calls python3 tests/native_phase6_calls.py "$c0" "$c2"
run_gate af-closeout sh scripts/test/test-af-closeout.sh "$c0" "$c2"
run_gate math sh scripts/test/test-math-library.sh "$c0" "$c2"
run_gate web sh scripts/test/test-web-library.sh "$c0" "$c2"
run_gate gui sh scripts/test/test-native-gui.sh "$c0" "$c2"
run_gate gui-sanitizers python3 tests/native_gui_sanitizers.py "$c0" "$c2"
run_gate torrent-gui sh scripts/test/test-native-torrent-gui.sh "$c0" "$c2"
run_gate propagation python3 tests/native_propagation_edges.py "$c0" "$c2"
run_gate network sh scripts/test/test-network-regression.sh all
run_gate sanitizers env TJ_SANITIZER_FIXTURES='native_phase6_root_handoff_test native_phase6_calls_test native_phase6_broader_regions_test phase_i_callable_parallel_test af_numeric_map_key_test' sh scripts/test/test-native-sanitizers.sh all "$c0" "$c2"
run_gate gc sh scripts/test/test-native-gc-qualification.sh "$c0" "$c2"
run_gate web-sanitizers python3 tests/native_web_sanitizers.py "$c0" "$c2"
run_gate scoreboard python3 tests/native_scoreboard.py "$c2" --report-json verification/scoreboard.json
echo "TJ nightly continuation: PASS ($start onward; not a standalone release certification)"
