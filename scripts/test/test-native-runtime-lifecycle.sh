#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-lifecycle.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
cc=${CC:-clang}
"$cc" -O2 -pthread tests/native_runtime_lifecycle_unit.c -o "$work/unit"
run_unit() {
 TJ_GC_STRESS_EVERY=1 TJ_GC_WORKERS=1 TJ_SHUTDOWN_TRACE=1 python3 tests/run_bounded.py --timeout 30 -- "$1" legacy
 TJ_GC_STRESS_EVERY=1 TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=1 TJ_ENABLE_FIBERS=1 TJ_SHUTDOWN_TRACE=1 python3 tests/run_bounded.py --timeout 30 -- "$1" parallel
 TJ_GC_STRESS_EVERY=1 TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=1 TJ_ENABLE_FIBERS=0 TJ_SHUTDOWN_TRACE=1 python3 tests/run_bounded.py --timeout 30 -- "$1" parallel
}
run_unit "$work/unit"
if [ "${TJ_LIFECYCLE_SANITIZE:-1}" = 1 ]; then
 "$cc" -O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined -pthread tests/native_runtime_lifecycle_unit.c -o "$work/asan"
 printf 'int main(void){return 0;}\n' > "$work/probe.c"
 "$cc" -fsanitize=address "$work/probe.c" -o "$work/probe"
 if ASAN_OPTIONS=detect_leaks=1 "$work/probe" >"$work/probe.log" 2>&1; then
  export ASAN_OPTIONS=detect_leaks=1:halt_on_error=1
  echo 'Lifecycle LeakSanitizer enabled'
 else
  export ASAN_OPTIONS=detect_leaks=0:halt_on_error=1
  echo 'Lifecycle LeakSanitizer unavailable; running ASan/UBSan only'
 fi
 run_unit "$work/asan"
fi
for compiler in ${*:-./tjc ./tjc-stage2-rebuilt}; do
 TJ_UNIFIED_RUNTIME=1 "$compiler" emit-ir examples/hello.tj -o "$work/hello.ll"
 grep -q 'call void @tj_parallel_enable()' "$work/hello.ll"
 TJ_UNIFIED_RUNTIME=1 "$compiler" build examples/hello.tj -o "$work/hello"
 TJ_SHUTDOWN_TRACE=1 "$work/hello" >"$work/hello.log" 2>&1
 cat "$work/hello.log"
 grep -q 'Hello from TJ!' "$work/hello.log"
 grep -q 'TJ runtime shutdown: quiescent cleanup complete' "$work/hello.log"
 "$compiler" build examples/native_immutable_gate_test.tj -o "$work/immutable"
 (unset TJ_ENABLE_FIBERS TJ_IO_BACKEND; TJ_GC_STRESS_EVERY=100 TJ_SHUTDOWN_TRACE=1 TJ_PARALLEL_TRACE=1 python3 tests/run_bounded.py --timeout 30 -- "$work/immutable") >"$work/immutable.log" 2>&1
 cat "$work/immutable.log"
 grep -q 'Native immutable operations: PASS checksum=120' "$work/immutable.log"
 grep -q 'TJ runtime shutdown: quiescent cleanup complete' "$work/immutable.log"
done
echo 'TJ runtime lifecycle matrix: PASS'
