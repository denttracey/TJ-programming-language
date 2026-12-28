#!/bin/sh
# Standalone revision gate; continue independent groups so evidence survives a failure.
set -u
cd "$(dirname "$0")/../.."
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
[ "$#" -eq 2 ] && [ -x "$1" ] && [ -x "$2" ] || { echo 'Bootstrap first: sh selfhost/bootstrap.sh -O3' >&2; exit 2; }
mkdir -p verification
status=0
python3 tests/native_revision_critical.py "$@" --report-json verification/revision-critical.json || status=1
python3 tests/native_reference_mutable_abi.py "$@" --report-json verification/reference-mutable-abi.json || status=1
python3 tests/native_example_execution.py "$@" --jobs "${TJ_TEST_JOBS:-2}" --report-json verification/example-execution.json || status=1
python3 tests/native_example_fixtures.py "$@" --jobs "${TJ_TEST_JOBS:-2}" --report-json verification/example-fixtures.json || status=1
exit "$status"
