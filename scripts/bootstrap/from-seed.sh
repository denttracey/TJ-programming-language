#!/bin/sh
# Rebuild solely from a separately retained, hash-pinned native TJ compiler.
set -eu
[ "$#" -ge 2 ] && [ "$#" -le 3 ] || { echo 'Usage: sh scripts/bootstrap/from-seed.sh /absolute/native-seed expected-sha256 [-O3]' >&2; exit 2; }
seed=$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$1")
[ -x "$seed" ] || exit 2
python3 - "$seed" "$2" <<'PY'
import hashlib,sys
with open(sys.argv[1],'rb') as f: actual=hashlib.sha256(f.read()).hexdigest()
if actual!=sys.argv[2].lower(): raise SystemExit('Seed SHA-256 mismatch')
print('Pinned native seed SHA-256:',actual)
PY
level=${3:--O3}
case "$level" in -O0|-O1|-O2|-O3|-Os) ;; *) exit 2;; esac
cd "$(dirname "$0")/../.."
case "$seed" in "$PWD/tjc-stage1"|"$PWD/tjc-stage2"|"$PWD/tjc-stage2-rebuilt") echo 'Keep the frozen seed outside output paths' >&2; exit 2;; esac
export TJ_BUILD_SCRIPTS_ROOT="$PWD" TJ_PATH="$PWD" TJ_RUNTIME="$PWD/runtime/tj_runtime.c" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_PHASE_TRACE=1
unset TJ_DISABLE_GC TJ_GC_STRESS_EVERY TJ_DISABLE_TLAB TJ_RUNTIME_PROFILE TJ_ENABLE_FIBERS
python3 scripts/bootstrap/amalgamate-runtime.py --check
cmp runtime/tj_runtime.c internal/tj/tj_runtime.c.txt
sh selfhost/build.sh
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-native-seed.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
# Compile in the current source tree; explicitly link the current runtime.
"$seed" emit-ir selfhost/compiler_driver.tj "$level" -o "$work/stage1.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/stage1.ll" "$work/stage1" "$level"
"$work/stage1" emit-ir selfhost/compiler_driver.tj "$level" -o "$work/stage2.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/stage2.ll" "$work/stage2" "$level"
"$work/stage2" emit-ir selfhost/compiler_driver.tj "$level" -o "$work/rebuilt.ll"
cmp "$work/stage2.ll" "$work/rebuilt.ll"
sh dist/scripts/link-native.sh runtime/tj_runtime.c "$work/rebuilt.ll" "$work/rebuilt" "$level"
sh scripts/bootstrap/compare-binaries.sh "$work/stage2" "$work/rebuilt"
"$work/rebuilt" build examples/hello.tj "$level" -o "$work/hello"
[ "$("$work/hello")" = 'Hello from TJ!' ]
mv "$work/stage1" tjc-stage1
mv "$work/stage2" tjc-stage2
mv "$work/rebuilt" tjc-stage2-rebuilt
echo 'Native-only pinned seed bootstrap: PASS'
