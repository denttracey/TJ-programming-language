#!/usr/bin/env bash
# Exercise the new lowering-only native result representation with both emitters.
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tj-r9-expr.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
export TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_PATH="$PWD"
cat > "$TMP/expr.tj" <<'TJ'
struct Box:
    n: int
    text: string
fn compute(x:int)->int:
    var b=Box{n:x,text:"hello"}
    b.n+=3
    let a:[]int=[b.n,2,3]
    a[1]+=b.n
    let m:map[float64]int={1.0:4}
    m[1]+=a[1]
    let s=b.text+"!"
    let f:float64=x
    if f>=2.0 && len(s)==6:
        return m[1]+len(a)
    return -1
fn main():
    println(compute(2),compute(1))
TJ
for c in "$C0" "$C2"; do
    for opt in -O0 -O3; do
        "$c" build "$TMP/expr.tj" "$opt" -o "$TMP/expr"
        for gc in full generational; do
            test "$(TJ_GC_MODE=$gc TJ_GC_STRESS_EVERY=1 "$TMP/expr")" = '14 -1'
        done
    done
    echo "$c: R9 numeric expression and compound mutation 4/4 PASS"
done
# The self-hosted bootstrap must use the actual scalar return interface.
IR="$(dirname "$C2")/rebuilt.ll"
if [ -f "$IR" ]; then
    grep -q '^define i64 @tj_fn_sirExpr(' "$IR"
    grep -q '^define i64 @tj_fn_sirExprResult(' "$IR"
    grep -q '^define i64 @tj_fn_sirExprID(' "$IR"
    echo 'R9 self-hosted scalar expression ABI: PASS'
else
    echo 'R9 scalar expression ABI: not checked (rebuilt.ll not supplied)'
fi
