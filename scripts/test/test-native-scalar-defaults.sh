#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
C0=$1; C2=$2; OUT=$3
mkdir -p "$OUT"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
export TJ_PATH="$PWD" TJ_COMPILER_INTERNALS=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_WORKERS=1
cat > "$TMP/scalar-defaults.tj" <<'TJ'
fn addOne(value: int) -> int:
    let next = value + 1
    return next
fn scale(value: float64) -> float64:
    let result = value * 2.0
    return result
fn isPositive(value: int) -> bool:
    return value > 0
fn main():
    var total: int = 0
    var i = 0
    var unset: int
    var real: float64
    var flag: bool
    if unset != 0 || real != 0.0 || flag:
        throw Error("Failure", "scalar default mismatch")
    while i < 5:
        total += addOne(i)
        i += 1
    unset = 2
    if isPositive(unset):
        println(total)
    println(scale(1.5))
TJ
printf '15\n3\n' > "$TMP/expected"
"$C0" vm-run "$TMP/scalar-defaults.tj" > "$TMP/vm"
cmp "$TMP/expected" "$TMP/vm"
for c in "$C0" "$C2"; do
    name=$(basename "$c")
    "$c" emit-ir "$TMP/scalar-defaults.tj" -O3 -o "$OUT/$name-scalar-defaults.ll"
    sh dist/scripts/link-native.sh runtime/tj_runtime.c "$OUT/$name-scalar-defaults.ll" "$TMP/native" -O3
    for gc in full generational; do
        TJ_GC_MODE=$gc TJ_REQUIRE_GC=1 TJ_GC_STRESS_EVERY=1 "$TMP/native" > "$TMP/actual"
        cmp "$TMP/expected" "$TMP/actual"
        echo "$name $gc scalar defaults PASS"
    done
done
