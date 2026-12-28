#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
python3 tests/native_managed_parallel_integration.py "${1:-./tjc}" "${2:-./tjc-stage2-rebuilt}"
go test ./internal/tj -run 'TestVM(QueuedTasksAndRoots|ChannelsAndMutexes)$'
echo 'TJ managed parallel runtime: PASS'
