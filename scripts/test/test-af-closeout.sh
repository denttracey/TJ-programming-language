#!/bin/sh
# Run from the source root after bootstrap. Fail closed on any failed check.
set -eu
cd "$(dirname "$0")/../.."
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
export TJ_COMPILER_WORKERS=${TJ_COMPILER_WORKERS:-auto}
export TJ_GC_MODE=${TJ_GC_MODE:-generational}
export TJ_GC_NURSERY_BYTES=${TJ_GC_NURSERY_BYTES:-33554432}
python3 scripts/bootstrap/generate-builtins.py --check
python3 tests/native_abi_audit.py "$@"
sh scripts/test/test-native-context-abi.sh
python3 tests/native_af_closeout.py "$@"
python3 tests/native_af_remaining.py "$@"
python3 tests/native_af_completion.py "$@"
python3 tests/native_af_followup.py "$@"
python3 tests/native_cde_language.py "$@"
python3 tests/native_generic_functions.py "$@"
python3 tests/native_ad_e_followup.py "$@"
python3 tests/check_source_tree.py "$@"
go test ./...
printf '%s\n' 'TJ A–F language/ABI closeout suite: PASS'
