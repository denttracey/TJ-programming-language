#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
export TJ_PATH="$PWD"
export TJ_COMPILER_WORKERS=${TJ_COMPILER_WORKERS:-auto}
export TJ_GC_MODE=${TJ_GC_MODE:-generational}
export TJ_GC_NURSERY_BYTES=${TJ_GC_NURSERY_BYTES:-33554432}
python3 scripts/bootstrap/generate-builtins.py --check
python3 tests/native_abi_audit.py "$@"
python3 tests/native_math.py "$@"
python3 tests/native_math_edges.py "$@"
echo 'TJ Phase G math local qualification: PASS'
