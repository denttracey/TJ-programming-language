#!/usr/bin/env sh
# The Python tests deliberately isolate the TJ_* environment, then construct
# each exact compiler/runtime combination. Sanitizers are opt-in explicitly.
set -eu
cd "$(dirname "$0")/../.."
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
python3 tests/native_nested_loop_control.py "$@"
python3 tests/native_escape_summaries.py "$1"
mkdir -p verification
python3 tests/native_retirement_qualification.py "$@" --report-json verification/native-retirement.json
python3 tests/native_array_mutation.py "$@"
python3 bench/native_escape_bench.py "$@"
go test -count=1 ./...
