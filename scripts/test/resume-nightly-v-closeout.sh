#!/bin/sh
# Continuation only: run after the earlier nightly gates through Architecture V
# and compiler tuning have passed in the same source tree and compiler revision.
set -eu
cd "$(dirname "$0")/../.."
[ "$#" -eq 2 ] && [ -x "$1" ] && [ -x "$2" ] || { echo 'Provide Stage 0 and Stage 2 executable paths' >&2; exit 2; }
export TJ_PATH="$PWD"
export TJ_REGRESSION_COMPILER0="$1" TJ_REGRESSION_COMPILER2="$2"
echo '=== nightly continuation: Architecture V closeout onward ==='
echo 'Earlier nightly gates are not repeated; retain the prior successful log.'
python3 tests/native_architecture_v_closeout.py "$@"
python3 tests/native_architecture_v_structural.py "$@"
# Historical compatibility ablations remain available for Go Stage 0.
# Native retirement is qualified using retained-only rendering and execution.
mkdir -p verification
python3 tests/native_retirement_qualification.py "$@" --report-json verification/native-retirement.json
python3 tests/native_strict_cfg_regression.py "$@"
python3 tests/native_strict_dispatch.py "$@"
python3 tests/native_strict_selfchecks.py "$@"
python3 tests/native_retained_format.py "$@"
python3 tests/native_phase6_compact_handoff.py "$1" --selfhost "$2"
python3 tests/native_phase6_packed_compiler.py "$@"
python3 tests/native_phase6_ir_qualification.py "$@"
python3 tests/native_phase6_broader_regions.py "$@"
python3 tests/native_phase6_calls.py "$@"
sh scripts/test/test-af-closeout.sh "$@"
sh scripts/test/test-math-library.sh "$@"
sh scripts/test/test-web-library.sh "$@"
sh scripts/test/test-native-gui.sh "$@"
python3 tests/native_gui_sanitizers.py "$@"
sh scripts/test/test-native-torrent-gui.sh "$@"
python3 tests/native_propagation_edges.py "$@"
sh scripts/test/test-network-regression.sh all
TJ_SANITIZER_FIXTURES='native_phase6_root_handoff_test native_phase6_calls_test native_phase6_broader_regions_test phase_i_callable_parallel_test af_numeric_map_key_test' sh scripts/test/test-native-sanitizers.sh all "$@"
sh scripts/test/test-native-gc-qualification.sh "$@"
python3 tests/native_web_sanitizers.py "$@"
mkdir -p verification
python3 tests/native_scoreboard.py "$2" --report-json verification/scoreboard.json
echo 'TJ nightly continuation: PASS (combine with earlier gate results)'
