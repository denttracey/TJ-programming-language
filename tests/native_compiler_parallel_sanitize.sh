#!/bin/sh
# Instrument the compiler itself, not just programs it emits.
# Usage: sh tests/native_compiler_parallel_sanitize.sh [stage0]
set -eu
export TJ_COMPILER_INTERNALS=1
cd "$(dirname "$0")/.."
compiler=${1:-./tjc};cc=${CC:-clang}
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-compiler-tsan.XXXXXX");trap 'rm -rf "$work"' EXIT HUP INT TERM
[ -f selfhost/compiler_driver.tj ] || sh scripts/bootstrap/generate.sh
TJ_COMPILER_WORKERS=1 python3 tests/run_bounded.py --compiler --timeout 180 -- "$compiler" emit-ir selfhost/compiler_driver.tj -O3 -o "$work/raw.ll"
python3 - "$work/raw.ll" "$work/instrumented.ll" <<'PY'
import re,sys
s=open(sys.argv[1]).read();s,n=re.subn(r'(?m)^(define [^\n]*?)\s*\{$',r'\1 sanitize_thread {',s);assert n;open(sys.argv[2],'w').write(s)
PY
"$cc" -O0 -g -Wno-override-module -fno-omit-frame-pointer -fsanitize=thread -c "$work/instrumented.ll" -o "$work/compiler.o"
"$cc" -O1 -g -fsanitize=thread -pthread -c runtime/tj_runtime.c -o "$work/runtime.o"
swift_lib=$(dirname "$(command -v "$cc")")/../lib/swift/linux
if [ "$(uname -s)" = Linux ]; then
 if [ -f "$swift_lib/libdispatch.so" ]; then
  "$cc" -fsanitize=thread "$work/compiler.o" "$work/runtime.o" -pthread -ldl -lm -L"$swift_lib" -Wl,-rpath,"$swift_lib" -ldispatch -lBlocksRuntime -o "$work/compiler"
 else
  "$cc" -fsanitize=thread "$work/compiler.o" "$work/runtime.o" -pthread -ldl -lm -o "$work/compiler"
 fi
else
 "$cc" -fsanitize=thread "$work/compiler.o" "$work/runtime.o" -pthread -o "$work/compiler"
fi
export TSAN_OPTIONS="halt_on_error=1${TSAN_OPTIONS:+:$TSAN_OPTIONS}"
export TJ_COMPILER_WORKER_TRACE=1 TJ_COMPILER_MEMORY_BUDGET_MB=768 TJ_GC_NURSERY_BYTES=1048576
TJ_COMPILER_WORKERS=1 TJ_GC_MODE=full python3 tests/run_bounded.py --timeout 180 --retry-tsan -- "$work/compiler" emit-ir examples/native_phase6_calls_test.tj -O3 -o "$work/reference.ll"
for gc in full generational; do
 for fibers in 0 1; do
  TJ_COMPILER_WORKERS=4 TJ_GC_MODE=$gc TJ_ENABLE_FIBERS=$fibers python3 tests/run_bounded.py --timeout 180 --retry-tsan -- "$work/compiler" emit-ir examples/native_phase6_calls_test.tj -O3 -o "$work/out.ll"
  cmp "$work/reference.ll" "$work/out.ll"
 done
done
# Managed candidates force the fused worker path, unlike the scalar-only fixture.
python3 tests/native_fused_lowering.py --write-fixture "$work/mixed.tj"
TJ_COMPILER_WORKERS=1 TJ_GC_MODE=full python3 tests/run_bounded.py --timeout 180 --retry-tsan -- "$work/compiler" emit-ir "$work/mixed.tj" -O3 -o "$work/mixed-reference.ll"
for gc in full generational; do
 for fibers in 0 1; do
  TJ_COMPILER_WORKERS=4 TJ_COMPILER_FUSED_LOWER=1 TJ_COMPILER_MEMORY_BUDGET_MB=2048 TJ_COMPILER_DYNAMIC_WORKERS=0 TJ_GC_MODE=$gc TJ_ENABLE_FIBERS=$fibers TJ_PARALLEL_TRACE=1 python3 tests/run_bounded.py --timeout 180 --retry-tsan -- "$work/compiler" emit-ir "$work/mixed.tj" -O3 -o "$work/mixed-out.ll" > "$work/mixed-trace.log" 2>&1 || { cat "$work/mixed-trace.log"; exit 1; }
  cat "$work/mixed-trace.log"
  grep -Eq 'fused=[1-9][0-9]*' "$work/mixed-trace.log"
  cmp "$work/mixed-reference.ll" "$work/mixed-out.ll"
 done
done
echo 'Parallel compiler ThreadSanitizer: PASS (8 configurations, including actual fused lowering)' 
