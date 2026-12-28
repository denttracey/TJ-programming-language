#!/bin/sh
# Instrument both the generated LLVM functions and the C runtime. These
# are focused runtime fixtures, not a claim that all applications are clean.
# Usage: sh scripts/test/test-native-sanitizers.sh [asan|tsan|all] [compiler ...]
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH="$PWD${TJ_PATH:+:$TJ_PATH}"
mode=${1:-all}
if [ "$#" -gt 0 ]; then shift; fi
case "$mode" in asan|tsan|all) ;; *) echo 'Expected asan, tsan or all' >&2; exit 2;; esac
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-sanitizers.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
unset TJ_DISABLE_GC TJ_DISABLE_OWNERSHIP TJ_DISABLE_TLAB TJ_GC_MIN_BYTES TJ_GC_STRESS_EVERY TJ_RUNTIME_PROFILE TJ_PARALLEL_TRACE
export TJ_REQUIRE_GC=1
export ASAN_OPTIONS="detect_stack_use_after_return=1:detect_leaks=${TJ_SANITIZER_LEAKS:-0}:halt_on_error=1${ASAN_OPTIONS:+:$ASAN_OPTIONS}"
export UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1${UBSAN_OPTIONS:+:$UBSAN_OPTIONS}"
export TSAN_OPTIONS="halt_on_error=1${TSAN_OPTIONS:+:$TSAN_OPTIONS}"
cc=${CC:-clang}
# Swift's Linux clang ships a TSan runtime with libdispatch interceptors.
# Use its own libraries only if present; ordinary Clang needs neither.
swift_lib=$(dirname "$(command -v "$cc")")/../lib/swift/linux
# A subshell confines temporary environment assignments on all POSIX shells.
run_checked() (
    if [ "$sanitizer" = tsan ]; then
        python3 tests/run_bounded.py --timeout "${TJ_TEST_TIMEOUT:-180}" --retry-tsan -- "$@"
    else
        python3 tests/run_bounded.py --timeout "${TJ_TEST_TIMEOUT:-180}" -- "$@"
    fi
)
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$@"
)
fixtures=${TJ_SANITIZER_FIXTURES:-"native_managed_parallel_test native_pool_test native_parallel_buffers_test native_parked_io_test native_tasks_test native_ownership_test native_task_cancellation_test native_cancel_wait_test native_cancel_sync_test native_poll_many_wait_test language_control_test typed_results_test generic_results_test generic_functions_test"}
failures=0
for sanitizer in asan tsan; do
    [ "$mode" = all ] || [ "$mode" = "$sanitizer" ] || continue
    if [ "$sanitizer" = asan ]; then flags='-fsanitize=address,undefined -fno-sanitize-recover=all'; attr=sanitize_address
    else flags='-fsanitize=thread'; attr=sanitize_thread; fi
    compile_checked "$cc" -O1 -g -fno-omit-frame-pointer $flags -pthread -c runtime/tj_runtime.c -o "$work/runtime.o"
    for compiler in "$@"; do
        for fixture in $fixtures; do
            compile_checked "$compiler" emit-ir "examples/$fixture.tj" -o "$work/raw.ll"
            python3 - "$work/raw.ll" "$work/instrumented.ll" "$attr" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
s, count = re.subn(r'(?m)^(define [^\n]*?)\s*\{$', lambda m: m[1] + ' ' + sys.argv[3] + ' {', s)
if not count:
    raise SystemExit('no LLVM function definitions instrumented')
open(sys.argv[2], 'w').write(s)
PY
            compile_checked "$cc" -O1 -g -Wno-override-module -fno-omit-frame-pointer $flags -c "$work/instrumented.ll" -o "$work/program.o"
            if [ "$(uname -s)" = Linux ]; then
                if [ "$sanitizer" = tsan ] && [ -f "$swift_lib/libdispatch.so" ]; then
                    compile_checked "$cc" $flags "$work/program.o" "$work/runtime.o" -pthread -ldl -lm -L"$swift_lib" -Wl,-rpath,"$swift_lib" -ldispatch -lBlocksRuntime -o "$work/program"
                else
                    compile_checked "$cc" $flags "$work/program.o" "$work/runtime.o" -pthread -ldl -lm -o "$work/program"
                fi
            else
                compile_checked "$cc" $flags "$work/program.o" "$work/runtime.o" -pthread -o "$work/program"
            fi
            run_fixture() (
                if [ "$fixture" = native_blocking_io_test ]; then
                    rm -f "$work/io-file" "$work/io-file.release" "$work/io-file.started"
                    TJ_BLOCKING_WORKERS=2 run_checked "$work/program" "$work/io-file"
                else
                    run_checked "$work/program"
                fi
            )
            printf '%s %s %s fiber/4:\n'  "$compiler" "$sanitizer" "$fixture"
            TJ_GC_STRESS_EVERY=${TJ_SANITIZER_STRESS_EVERY:-1} TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=4 run_fixture || { failures=$((failures + 1)); echo "[FAIL] $compiler $sanitizer $fixture execution" >&2; }
            printf '%s %s %s fiber/1 (no TLAB):\n' "$compiler" "$sanitizer" "$fixture"
            TJ_GC_STRESS_EVERY=${TJ_SANITIZER_STRESS_EVERY:-1} TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=1 TJ_DISABLE_TLAB=1 run_fixture || { failures=$((failures + 1)); echo "[FAIL] $compiler $sanitizer $fixture execution" >&2; }
            printf '%s %s %s pthread (no TLAB):\n' "$compiler" "$sanitizer" "$fixture"
            TJ_GC_STRESS_EVERY=${TJ_SANITIZER_STRESS_EVERY:-1} TJ_ENABLE_FIBERS=0 TJ_DISABLE_TLAB=1 run_fixture || { failures=$((failures + 1)); echo "[FAIL] $compiler $sanitizer $fixture execution" >&2; }
        done
    done
done
if [ "$failures" -ne 0 ]; then
    echo "TJ focused native sanitizer matrix: FAIL ($failures execution failures)" >&2
    exit 1
fi
echo 'TJ focused native sanitizer matrix: PASS' 
