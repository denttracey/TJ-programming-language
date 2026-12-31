#!/usr/bin/env bash
# Native/VM packed-edge validation and lexical slot reuse in both frontends.
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r8-numeric.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_PATH="$PWD"
"$C0" vm-run tests/structured_packed_ir_test.tj
cat >"$TMP/scope.tj" <<'TJ'
fn first(x:int)->int:
    var n=x
    if n>0:
        let n="shadow"
        if len(n)!=6:
            throw Error("Failure", "wrong shadow")
    n+=2
    return n
fn second(x:string)->int:
    let n=len(x)
    if n>0:
        var n=40
        n+=2
        if n!=42:
            throw Error("Failure", "wrong reused scope")
    return n
fn main():
    println(first(5),second("abc"),first(3))
TJ
cat >"$TMP/invalid.tj" <<'TJ'
fn main():
    if true:
        let hidden=17
    println(hidden)
TJ
cat >"$TMP/duplicate.tj" <<'TJ'
fn main():
    let n=1
    let n=2
    println(n)
TJ
for c in "$C0" "$C2"; do
  "$c" build tests/structured_packed_ir_test.tj -O3 -o "$TMP/packed"
  "$c" build "$TMP/scope.tj" -O3 -o "$TMP/scope"
  for gc in full generational; do
    TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 "$TMP/packed"
    test "$(TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 "$TMP/scope")" = '7 3 5'
  done
  for bad in invalid duplicate; do
    if "$c" check "$TMP/$bad.tj" >"$TMP/$bad.log" 2>&1; then
      cat "$TMP/$bad.log"; echo "Invalid lexical scope accepted: $bad" >&2; exit 1
    fi
  done
  # Ordinary programs must retain their default writer behavior.
  env -u TJ_COMPILER_FAST_WRITER "$c" emit-ir examples/native_managed_parallel_test.tj -O3 -o "$TMP/default.ll"
  TJ_COMPILER_FAST_WRITER=0 "$c" emit-ir examples/native_managed_parallel_test.tj -O3 -o "$TMP/legacy.ll"
  cmp "$TMP/default.ll" "$TMP/legacy.ll"
  echo "$c: packed copy, lexical slot reuse, scope rejection and ordinary writer parity PASS"
done
