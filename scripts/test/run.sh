#!/bin/sh
# Stable entry point for routine native qualification; individual drivers remain callable.
set -eu
cd "$(dirname "$0")/../.."
tier=${1:-fast}
if [ "$#" -gt 0 ]; then shift; fi
case "$tier" in fast|full|nightly) ;; *) echo 'Usage: sh test.sh [fast|full|nightly] [--platform-format] [seed selfhost]' >&2; exit 2;; esac
format_check=scripts/test/format-runtime.py
if [ "${1:-}" = --platform-format ]; then
    format_check=scripts/test/platform-format-runtime.py
    shift
fi
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
[ "$#" -eq 2 ] && [ -x "$1" ] && [ -x "$2" ] || { echo 'Provide two bootstrapped executable compilers' >&2; exit 2; }
export TJ_PATH="$PWD"
export TJ_REGRESSION_COMPILER0="$1" TJ_REGRESSION_COMPILER2="$2"
echo "=== $tier: source integrity, formatting and correctness ==="
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
python3 scripts/bootstrap/generate-builtins.py --check
python3 scripts/bootstrap/generate-unicode.py --check
python3 "$format_check"
clang -fsyntax-only -pthread -Werror=logical-op-parentheses -Werror=misleading-indentation runtime/tj_runtime.c
go test ./...
python3 tests/test_run_bounded.py
python3 tests/native_numeric_map_keys.py "$@"
python3 tests/native_api_contracts.py "$@"
python3 tests/native_yaml.py "$@"
python3 tests/native_abi_audit.py "$@"
python3 tests/native_web_authority.py --strict "$@"
if [ "$tier" != fast ]; then
    python3 tests/native_language_architecture.py "$@"
    python3 tests/native_architecture_generic_scopes.py "$@"
    python3 tests/native_architecture_iii.py "$@"
    python3 tests/native_architecture_iv.py "$@"
    python3 tests/native_compiler_tuning.py "$@"
    python3 tests/native_architecture_v.py "$@"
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
    python3 tests/native_standard_libraries.py "$@"
    python3 tests/native_crypto_words.py "$@"
    sh scripts/test/test-native-gui.sh "$@"
    python3 tests/native_gui_sanitizers.py "$@"
    sh scripts/test/test-native-torrent-gui.sh "$@"
    python3 tests/native_propagation_edges.py "$@"
    sh scripts/test/test-network-regression.sh all
fi
if [ "$tier" = nightly ]; then
    TJ_SANITIZER_FIXTURES='native_phase6_root_handoff_test native_phase6_calls_test native_phase6_broader_regions_test phase_i_callable_parallel_test af_numeric_map_key_test' sh scripts/test/test-native-sanitizers.sh all "$@"
    sh scripts/test/test-native-gc-qualification.sh "$@"
    python3 tests/native_web_sanitizers.py "$@"
    mkdir -p verification
    python3 tests/native_scoreboard.py "$2" --report-json verification/scoreboard.json
fi
echo "TJ $tier qualification: PASS"
