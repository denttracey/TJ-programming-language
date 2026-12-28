#!/usr/bin/env sh
# Stage-2 command-line compatibility regression tests. Run from the repository root.
set -eu
# Phase diagnostics are optional stderr output, not language diagnostics.
unset TJ_COMPILER_PHASE_TRACE TJ_COMPILER_PASS_TRACE TJ_COMPILER_FRONTEND_TRACE TJ_COMPILER_FRONTEND_DETAIL TJ_COMPILER_FINAL_TRACE
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$root"
tmp=${TMPDIR:-/tmp}/tj-stage2-cli-$$
mkdir -p "$tmp"
trap 'rm -rf "$tmp"' EXIT HUP INT TERM

./tjc-stage2 check examples/hello.tj >"$tmp/check.out"
grep -q '^OK examples/hello.tj$' "$tmp/check.out"
./tjc-stage2 tokens examples/hello.tj >"$tmp/tokens.out"
grep -q 'IDENT     \"main\"' "$tmp/tokens.out"
./tjc tokens examples/hello.tj >"$tmp/stage0-tokens.out"
cmp "$tmp/stage0-tokens.out" "$tmp/tokens.out"
./tjc-stage2 emit-ir examples/hello.tj -o "$tmp/hello.ll" >"$tmp/ir.out"
test -s "$tmp/hello.ll"
./tjc-stage2 build examples/hello.tj -o "$tmp/hello" >"$tmp/build.out"
test -x "$tmp/hello"
"$tmp/hello" >"$tmp/program.out"
grep -q '^Hello from TJ!$' "$tmp/program.out"
./tjc-stage2 run examples/hello.tj >"$tmp/run.out"
grep -q '^Hello from TJ!$' "$tmp/run.out"
./tjc-stage2 check examples/modules/main.tj >"$tmp/module.out"
grep -q '^OK examples/modules/main.tj$' "$tmp/module.out"

# CLI failures must produce the same conventional exit status as Stage 0.
set +e
./tjc-stage2 >"$tmp/noargs.out" 2>&1
stage2_noargs=$?
./tjc >"$tmp/stage0-noargs.out" 2>&1
stage0_noargs=$?
set -e
test "$stage2_noargs" -eq 2
test "$stage2_noargs" -eq "$stage0_noargs"
set +e
./tjc-stage2 unsupported examples/hello.tj >"$tmp/unsupported.out" 2>&1
stage2_unsupported=$?
./tjc unsupported examples/hello.tj >"$tmp/stage0-unsupported.out" 2>&1
stage0_unsupported=$?
set -e
test "$stage2_unsupported" -eq 2
test "$stage2_unsupported" -eq "$stage0_unsupported"
grep -q 'Usage: tjc' "$tmp/unsupported.out"

cat >"$tmp/invalid.tj" <<'TJ'
fn main():
    let count: int = "wrong"
TJ
set +e
./tjc-stage2 check "$tmp/invalid.tj" >"$tmp/invalid.out" 2>&1
invalid_status=$?
set -e
test "$invalid_status" -eq 1
grep -q 'TJ:' "$tmp/invalid.out"

cat >"$tmp/nonzero.tj" <<'TJ'
fn main():
    exit(7)
TJ
set +e
./tjc-stage2 run "$tmp/nonzero.tj" >"$tmp/nonzero.out" 2>&1
status=$?
set -e
test "$status" -eq 7

# Directory module entry points and TJ_PATH search roots.
mkdir -p "$tmp/project/localpkg" "$tmp/searchroot/sharedpkg"
cat >"$tmp/project/main.tj" <<'TJ'
import "localpkg"
fn main():
    println(localValue())
TJ
cat >"$tmp/project/localpkg/mod.tj" <<'TJ'
fn localValue() -> string:
    return "local-mod"
TJ
./tjc-stage2 check "$tmp/project/main.tj" >/dev/null
cat >"$tmp/project/pathmain.tj" <<'TJ'
import "sharedpkg"
fn main():
    println(sharedValue())
TJ
cat >"$tmp/searchroot/sharedpkg/index.tj" <<'TJ'
fn sharedValue() -> string:
    return "path-index"
TJ
TJ_PATH="$tmp/searchroot" ./tjc-stage2 check "$tmp/project/pathmain.tj" >/dev/null

# Runtime lookup is anchored to the compiler executable, not the caller cwd.
(cd "$tmp" && "$OLDPWD/tjc-stage2" build "$OLDPWD/examples/hello.tj" -o "$tmp/from-outside")
test -x "$tmp/from-outside"
"$tmp/from-outside" >"$tmp/outside-program.out"
(cd "$tmp" && PATH="$OLDPWD:$PATH" tjc-stage2 check "$OLDPWD/examples/hello.tj" >/dev/null)
grep -q '^Hello from TJ!$' "$tmp/outside-program.out"

# Compiler diagnostics go to stderr, matching Stage 0's stream contract.
set +e
./tjc-stage2 check "$tmp/invalid.tj" >"$tmp/diag.stdout" 2>"$tmp/diag.stderr"
diag_status=$?
set -e
test "$diag_status" -eq 1
test ! -s "$tmp/diag.stdout"
grep -q 'TJ:' "$tmp/diag.stderr"

# Import-cycle diagnostics must report the complete active chain. Repeated
# imports through a diamond remain legal and are loaded once.
mkdir -p "$tmp/cycles"
cat >"$tmp/cycles/a.tj" <<'TJ'
import "b"
TJ
cat >"$tmp/cycles/b.tj" <<'TJ'
import "c"
TJ
cat >"$tmp/cycles/c.tj" <<'TJ'
import "a"
TJ
set +e
./tjc-stage2 check "$tmp/cycles/a.tj" >"$tmp/cycle.out" 2>"$tmp/cycle.err"
cycle_status=$?
set -e
test "$cycle_status" -eq 1
test ! -s "$tmp/cycle.out"
grep -q 'TJ module import cycle:' "$tmp/cycle.err"
grep -q '/a.tj -> ' "$tmp/cycle.err"
grep -q '/b.tj -> ' "$tmp/cycle.err"
grep -q '/c.tj -> ' "$tmp/cycle.err"
set +e
./tjc check "$tmp/cycles/a.tj" >"$tmp/stage0.cycle.out" 2>"$tmp/stage0.cycle.err"
stage0_cycle_status=$?
set -e
test "$stage0_cycle_status" -eq "$cycle_status"
# macOS exposes /var through the /private/var symlink. Stage 0 may
# preserve the user-visible path while Stage 2 resolves the physical path;
# normalize that platform alias before comparing diagnostic text.
sed -e 's#/private/var/#/var/#g' "$tmp/stage0.cycle.err" >"$tmp/stage0.cycle.normalized.err"
sed -e 's/^error: //' -e 's#/private/var/#/var/#g' "$tmp/cycle.err" >"$tmp/cycle.normalized.err"
cmp "$tmp/stage0.cycle.normalized.err" "$tmp/cycle.normalized.err"

mkdir -p "$tmp/diamond"
cat >"$tmp/diamond/main.tj" <<'TJ'
import "left"
import "right"
fn main():
    println(shared())
TJ
cat >"$tmp/diamond/left.tj" <<'TJ'
import "common"
fn left() -> int:
    return shared()
TJ
cat >"$tmp/diamond/right.tj" <<'TJ'
import "common"
fn right() -> int:
    return shared()
TJ
cat >"$tmp/diamond/common.tj" <<'TJ'
fn shared() -> int:
    return 23
TJ
./tjc-stage2 run "$tmp/diamond/main.tj" >"$tmp/diamond.out"
grep -q '^23$' "$tmp/diamond.out"

# Differential Stage 0/Stage 2 conformance on the supported example corpus:
# token streams, check status/output, and runtime stdout/stderr/status.
for source in examples/collections.tj examples/conditions.tj examples/factorial.tj \
              examples/hello.tj examples/native_collections.tj examples/structs.tj \
              examples/classes.tj examples/errors.tj examples/modules/main.tj; do
    ./tjc tokens "$source" >"$tmp/stage0.tokens"
    ./tjc-stage2 tokens "$source" >"$tmp/stage2.tokens"
    cmp "$tmp/stage0.tokens" "$tmp/stage2.tokens"
    ./tjc check "$source" >"$tmp/stage0.check" 2>"$tmp/stage0.check.err"
    ./tjc-stage2 check "$source" >"$tmp/stage2.check" 2>"$tmp/stage2.check.err"
    cmp "$tmp/stage0.check" "$tmp/stage2.check"
    cmp "$tmp/stage0.check.err" "$tmp/stage2.check.err"
    set +e
    ./tjc run "$source" >"$tmp/stage0.run" 2>"$tmp/stage0.run.err"
    stage0_status=$?
    ./tjc-stage2 run "$source" >"$tmp/stage2.run" 2>"$tmp/stage2.run.err"
    stage2_status=$?
    set -e
    test "$stage0_status" -eq "$stage2_status"
    cmp "$tmp/stage0.run" "$tmp/stage2.run"
    cmp "$tmp/stage0.run.err" "$tmp/stage2.run.err"
done

# Uncaught runtime errors preserve exit status and stderr payload.
set +e
./tjc run examples/uncaught_error.tj >"$tmp/stage0.throw.out" 2>"$tmp/stage0.throw.err"
stage0_throw_status=$?
./tjc-stage2 run examples/uncaught_error.tj >"$tmp/stage2.throw.out" 2>"$tmp/stage2.throw.err"
stage2_throw_status=$?
set -e
test "$stage0_throw_status" -eq "$stage2_throw_status"
cmp "$tmp/stage0.throw.out" "$tmp/stage2.throw.out"
# The Go CLI appends its own `exit status N` line when returning an error;
# compare the actual TJ runtime diagnostic payload, not that host wrapper text.
sed '/^exit status [0-9][0-9]*$/d' "$tmp/stage0.throw.err" >"$tmp/stage0.throw.normalized.err"
cmp "$tmp/stage0.throw.normalized.err" "$tmp/stage2.throw.err"

# Stage 0 and Stage 2 must agree on invalid-program status and stderr routing.
cat >"$tmp/bad-syntax.tj" <<'TJ'
fn main():
    let = 1
TJ
set +e
./tjc check "$tmp/bad-syntax.tj" >"$tmp/stage0.bad.out" 2>"$tmp/stage0.bad.err"
stage0_bad=$?
./tjc-stage2 check "$tmp/bad-syntax.tj" >"$tmp/stage2.bad.out" 2>"$tmp/stage2.bad.err"
stage2_bad=$?
set -e
test "$stage0_bad" -eq "$stage2_bad"
test ! -s "$tmp/stage0.bad.out"
test ! -s "$tmp/stage2.bad.out"
cat >"$tmp/bad-type.tj" <<'TJ'
fn main():
    let count: int = "wrong"
TJ
set +e
./tjc check "$tmp/bad-type.tj" >"$tmp/stage0.type.out" 2>"$tmp/stage0.type.err"
stage0_type_status=$?
./tjc-stage2 check "$tmp/bad-type.tj" >"$tmp/stage2.type.out" 2>"$tmp/stage2.type.err"
stage2_type_status=$?
set -e
test "$stage0_type_status" -eq "$stage2_type_status"
test ! -s "$tmp/stage0.type.out"
test ! -s "$tmp/stage2.type.out"
test -s "$tmp/stage0.type.err"
test -s "$tmp/stage2.type.err"
cmp "$tmp/stage0.type.err" "$tmp/stage2.type.err"

printf '%s\n' "Stage-2 CLI compatibility tests passed."

# Interactive input and lowercase built-ins must agree across compiler stages.
printf 'Ada\nLovelace\nada@example.org\nADA@example.org\n12345\n' | ./tjc run examples/signup_validator.tj >"$tmp/signup.stage0.out"
printf 'Ada\nLovelace\nada@example.org\nADA@example.org\n12345\n' | ./tjc-stage2 run examples/signup_validator.tj >"$tmp/signup.stage2.out"
cmp "$tmp/signup.stage0.out" "$tmp/signup.stage2.out"
grep -q '^User name suggestion: alovelace45$' "$tmp/signup.stage2.out"

# Generated arithmetic corpus expands differential coverage beyond hand-written examples.
python3 selfhost/conformance_fuzz.py


# Stage-2 typed LLVM ABI: inferred locals, typed parameters, and typed returns.
cat >"$tmp/typed-native.tj" <<'TJ'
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
    while i < 5:
        total += addOne(i)
        i += 1
    unset = 2
    if isPositive(unset):
        println(total)
    println(scale(1.5))
TJ
./tjc-stage2 emit-ir "$tmp/typed-native.tj" -o "$tmp/typed-native.ll" >/dev/null
grep -q 'define i64 @tj_fn_addOne(i64 %arg0)' "$tmp/typed-native.ll"
grep -q 'define double @tj_fn_scale(double %arg0)' "$tmp/typed-native.ll"
grep -q 'define i1 @tj_fn_isPositive(i64 %arg0)' "$tmp/typed-native.ll"
grep -q 'fmul double' "$tmp/typed-native.ll"
grep -q 'add i64' "$tmp/typed-native.ll"
grep -q 'alloca i64' "$tmp/typed-native.ll"
./tjc-stage2 build "$tmp/typed-native.tj" -o "$tmp/typed-native" >/dev/null
"$tmp/typed-native" >"$tmp/typed-native.out"
grep -q '^15$' "$tmp/typed-native.out"
grep -q '^3' "$tmp/typed-native.out"

# print() must not add a newline; println() must.
cat >"$tmp/print-semantics.tj" <<'TJ'
fn main():
    print("A")
    println("B")
    print("C")
    println("D")
TJ
printf 'AB\nCD\n' >"$tmp/print-semantics.expected"
./tjc run "$tmp/print-semantics.tj" >"$tmp/print-stage0-vm.out"
cmp "$tmp/print-semantics.expected" "$tmp/print-stage0-vm.out"
./tjc build "$tmp/print-semantics.tj" -o "$tmp/print-stage0" >/dev/null
"$tmp/print-stage0" >"$tmp/print-stage0.out"
cmp "$tmp/print-semantics.expected" "$tmp/print-stage0.out"
./tjc-stage2 build "$tmp/print-semantics.tj" -o "$tmp/print-stage2" >/dev/null
"$tmp/print-stage2" >"$tmp/print-stage2.out"
cmp "$tmp/print-semantics.expected" "$tmp/print-stage2.out"
echo "print/println semantics passed (Stage 0 VM, Stage 0 native, Stage 2 native)"
