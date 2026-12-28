#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
exec go test ./internal/tj -run '^$' -bench '^BenchmarkTJ' -benchmem -benchtime=1s -count=5 "$@"
