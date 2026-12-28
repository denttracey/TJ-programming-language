#!/bin/sh
# Exercise the real OS event backend, not a silent poll fallback.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-reactor.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
case "$(uname -s)" in Linux) extra="-ldl -lm"; expected=epoll;; Darwin) extra=; expected=kqueue;; *) echo 'Native reactor tests require Linux or macOS' >&2; exit 2;; esac
python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "${CC:-clang}" -O2 -pthread tests/native_reactor_unit.c $extra -o "$work/unit"
python3 tests/run_bounded.py --timeout 30 -- "$work/unit"
for compiler in "$@"; do
  python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build examples/native_reactor_test.tj -o "$work/graph"
  python3 tests/native_reactor_integration.py "$work/graph"
  for fixture in native_poll_many_wait_test native_parked_io_test; do
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build "examples/$fixture.tj" -o "$work/parked"
    for workers in 1 4; do
      TJ_IO_BACKEND=native TJ_IO_TRACE=1 TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=$workers TJ_GC_STRESS_EVERY=1 TJ_REQUIRE_GC=1 python3 tests/run_bounded.py --timeout 30 -- "$work/parked" > "$work/out" 2>&1 || { cat "$work/out"; exit 1; }
      cat "$work/out"
      grep -q "TJ native I/O wait: $expected" "$work/out"
      grep -q 'PASS' "$work/out"
    done
  done
done
echo 'TJ native reactor matrix: PASS'
