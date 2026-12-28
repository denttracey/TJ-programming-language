#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH=.
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-bytearray.XXXXXX")
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
./tjc build examples/native_bytearray_test.tj -o "$TMP/stage0"
./tjc-stage2-rebuilt build examples/native_bytearray_test.tj -o "$TMP/stage2"
python3 tests/native_bytearray_integration.py "$TMP/stage0" "$TMP/stage2"
python3 tests/native_scalar_bytearray.py ./tjc ./tjc-stage2-rebuilt
go test ./internal/tj -run '^TestVMBytearrayContainerAndGC$'
