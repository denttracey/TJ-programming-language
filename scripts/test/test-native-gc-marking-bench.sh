#!/bin/sh
# Feature ablations and short-lived heap benchmark; optional previous tree.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
cd "$root"
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-mark-bench.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
case "$(uname -s)" in Linux) extra="-ldl -lm";; *) extra=;; esac
compiler=${TJ_GC_BENCH_COMPILER:-./tjc-stage2-rebuilt}
python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build examples/native_gc_parallel_test.tj -o "$work/graph"
python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "${CC:-clang}" -O2 -pthread bench/native_gc_transient.c $extra -o "$work/transient"
if [ "$#" -gt 0 ]; then
  old=$(CDPATH= cd -- "$1" && pwd)
  python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "${CC:-clang}" -O2 -pthread "-DTJ_RUNTIME_SOURCE=\"$old/runtime/tj_runtime.c\"" bench/native_gc_transient.c $extra -o "$work/old"
  python3 bench/native_gc_marking_bench.py "$work/graph" "$work/transient" "$work/old"
else
  python3 bench/native_gc_marking_bench.py "$work/graph" "$work/transient"
fi
