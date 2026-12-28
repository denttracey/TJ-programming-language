#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
export TJ_PATH="$PWD"
export TJ_COMPILER_WORKERS=${TJ_COMPILER_WORKERS:-auto}
export TJ_GC_MODE=${TJ_GC_MODE:-generational}
export TJ_GC_NURSERY_BYTES=${TJ_GC_NURSERY_BYTES:-33554432}
python3 scripts/bootstrap/generate-builtins.py --check
python3 tests/native_web.py "$@"
if [ "${TJ_WEB_SKIP_TLS:-0}" = 1 ]; then
    python3 tests/native_web_extended.py --skip-tls "$@"
    python3 tests/native_web_hardening.py --skip-tls "$@"
else
    python3 tests/native_web_extended.py "$@"
    python3 tests/native_web_hardening.py "$@"
fi
python3 tests/native_web_authority.py --strict "$@"
python3 tests/native_web_mvt.py "$@"
echo 'TJ Phase I local TCP/JSON/HTTP/web qualification: PASS'
