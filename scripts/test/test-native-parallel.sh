#!/bin/sh
# Both compiler stages must already have been bootstrapped.
set -eu
cd "$(dirname "$0")/../.."
python3 tests/native_parallel_integration.py "${1:-./tjc}" "${2:-./tjc-stage2-rebuilt}"
