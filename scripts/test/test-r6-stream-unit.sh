#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r6-stream-unit.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
LIBS=(-pthread -lm)
if [ "$(uname -s)" != Darwin ]; then LIBS+=(-ldl); fi
clang -O1 tests/native_r6_stream_unit.c "${LIBS[@]}" -o "$TMP/stream"
for gc in full generational; do TJ_GC_MODE=$gc "$TMP/stream"; done
