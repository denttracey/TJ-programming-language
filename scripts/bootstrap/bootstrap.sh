#!/usr/bin/env sh
# Explicit compiler profile, native self-rebuild and exact IR comparison.
set -eu
export TJ_COMPILER_INTERNALS=1
cd "$(dirname "$0")/../.."
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
level=${1:--O3}
if [ "$#" -gt 1 ]; then echo 'Usage: sh selfhost/bootstrap.sh [-O0|-O1|-O2|-O3|-Os]' >&2; exit 2; fi
case "$level" in -O0|-O1|-O2|-O3|-Os) ;; *) echo "Invalid optimization level: $level" >&2; exit 2;; esac
command -v go >/dev/null 2>&1 || { echo 'go is required' >&2; exit 1; }
command -v clang >/dev/null 2>&1 || { echo 'clang is required' >&2; exit 1; }
# These are runtime diagnostics, not compiler policy. Do not let stress
# settings affect the compiler process. Preserve toolchain and I/O settings.
unset TJ_DISABLE_GC TJ_DISABLE_TLAB TJ_GC_STRESS_EVERY TJ_REQUIRE_GC TJ_GC_MIN_BYTES TJ_DISABLE_OWNERSHIP TJ_GC_WORKERS TJ_GC_PARALLEL_MIN_OBJECTS TJ_ENABLE_FIBERS TJ_POOL_INITIAL_WORKERS TJ_RUNTIME_PROFILE TJ_PARALLEL_TRACE TJ_COMPILER_PASS_TRACE
# The legacy conformance tests intentionally use the reference path. Explicit
# -O levels do not consult these variables at all.
unset TJ_DISABLE_NATIVE_OPT TJ_DISABLE_NATIVE_TYPES TJ_PRECISE_ROOTS TJ_ROOT_LIVENESS TJ_STACK_BOXES TJ_SCALAR_REPLACE TJ_INTERPROCEDURAL_ESCAPE TJ_STRUCTURED_IR TJ_UNIFIED_RUNTIME TJ_CALL_CONSTANTS TJ_CALL_SPECIALIZE TJ_CALL_INLINE TJ_PRIVATE_OBJECTS
export TJ_COMPILER_PHASE_TRACE=${TJ_COMPILER_PHASE_TRACE:-1}
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-architecture-bootstrap.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
rm -f tjc-stage1 tjc-stage2 tjc-stage2-rebuilt
printf 'TJ bootstrap profile: %s\n' "$level"
echo "=== bootstrap: Stage 0 build ==="
time go build -o tjc ./cmd/tjc
time sh selfhost/build.sh
echo "=== bootstrap: Stage 1 build ==="
time ./tjc build selfhost/compiler_driver.tj "$level" -o tjc-stage1
# Keep separate emit/link measurements and prove exact IR reproducibility.
echo "=== bootstrap: Stage 2 emit ==="
time ./tjc-stage1 emit-ir selfhost/compiler_driver.tj "$level" -o "$work/stage2.ll"
echo "=== bootstrap: Stage 2 link ==="
time sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/stage2.ll" tjc-stage2 "$level"
echo "=== bootstrap: rebuilt emit ==="
time ./tjc-stage2 emit-ir selfhost/compiler_driver.tj "$level" -o "$work/rebuilt.ll"
cmp "$work/stage2.ll" "$work/rebuilt.ll"
echo 'Stage-2 LLVM IR matches (byte-for-byte)'
echo "=== bootstrap: rebuilt link ==="
time sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/rebuilt.ll" tjc-stage2-rebuilt "$level"
echo "=== bootstrap: verification ==="
time sh selfhost/verify-bootstrap.sh
