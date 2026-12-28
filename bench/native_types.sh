#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
command -v clang >/dev/null 2>&1 || { echo "clang is required" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 1; }
go build -o tjc ./cmd/tjc
TJ_DISABLE_NATIVE_TYPES=1 ./tjc build bench/native_types.tj -o /tmp/tj-boxed-bench
./tjc build bench/native_types.tj -o /tmp/tj-typed-bench
printf 'boxed binary bytes: '; wc -c </tmp/tj-boxed-bench
printf 'typed binary bytes: '; wc -c </tmp/tj-typed-bench
python3 bench/native_types.py
