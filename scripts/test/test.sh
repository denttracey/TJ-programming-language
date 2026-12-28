#!/usr/bin/env sh
set -eu
export TJ_COMPILER_INTERNALS=1
cd "$(dirname "$0")/../.."
export TJ_BUILD_SCRIPTS_ROOT="$PWD"

TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-test.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM

# Rebuild generated TJ sources from the canonical self-hosted components.
sh selfhost/build.sh

go build -o "$TMPBASE/tjc-test" ./cmd/tjc

# Assert the real user-facing output of every shipped example. This catches
# regressions where aggregates silently print as <object> or values become null.
run_example() {
  file="$1"
  expected="$2"
  echo "Checking $file"
  "$TMPBASE/tjc-test" check "$file"
  echo "Running $file"
  actual="$("$TMPBASE/tjc-test" run "$file")"
  if [ "$actual" != "$expected" ]; then
    echo "Output mismatch for $file" >&2
    echo "Expected:" >&2
    printf '%s\n' "$expected" >&2
    echo "Actual:" >&2
    printf '%s\n' "$actual" >&2
    exit 1
  fi
  printf '%s\n' "$actual"
}

run_example examples/collections.tj 'ADA
GRACE
LINUS'
run_example examples/conditions.tj 'A
B
C'
run_example examples/factorial.tj '5! = 120'
run_example examples/hello.tj 'Hello from TJ!'
run_example examples/string_methods.tj 'User.Name@Example.COM
user.name@example.com
true true
2 11
true true true true
x     x'
run_example examples/native_collections.tj '[10, 20, 30]
["Ada", "Grace", "Linus"]
Ada
{"name": "Ada", "role": "Engineer"}'
run_example examples/structs.tj 'Ada
36
Person{age: 36, name: "Ada"}'
run_example examples/classes.tj 'Rex says woof
4
Rex'
run_example examples/modules/main.tj '42'
run_example examples/errors.tj 'caught: deliberate failure
cleanup
recovered'

# An uncaught throw must be reported and produce a non-zero exit status.
if "$TMPBASE/tjc-test" run examples/uncaught_error.tj >"$TMPBASE/tj-uncaught.out" 2>"$TMPBASE/tj-uncaught.err"; then
  echo "uncaught throw unexpectedly succeeded" >&2
  exit 1
fi
grep -q 'TJ uncaught error: unhandled failure' "$TMPBASE/tj-uncaught.err"

printf 'fn main():\n\tprint("tab indentation works")\n' > "$TMPBASE/tj-tabs.tj"
"$TMPBASE/tjc-test" run "$TMPBASE/tj-tabs.tj"
"$TMPBASE/tjc-test" emit-ir examples/hello.tj -o "$TMPBASE/tj-hello.ll"
grep -q 'define ptr @tj_fn_main' "$TMPBASE/tj-hello.ll"
"$TMPBASE/tjc-test" build examples/hello.tj -o "$TMPBASE/tj-hello-native"
"$TMPBASE/tj-hello-native"

# TJ-written AST/checker coverage: maps, structs, lexical scopes, for/while,
# break/continue, typed arrays, map and field assignments, and diagnostics.
"$TMPBASE/tjc-test" check selfhost/compiler_frontend.tj
TJ_COMPILER_WORKERS=1 TJ_COMPILER_SEAL_AST=0 "$TMPBASE/tjc-test" run selfhost/compiler_frontend.tj
"$TMPBASE/tjc-test" check selfhost/checker_smoke.tj
"$TMPBASE/tjc-test" run selfhost/checker_smoke.tj

# These embedded emitter smoke programs are already in runtime parallel mode
# due to their linked task helpers. Use serial compilation without graph
# sealing; normal driver bootstrap separately validates the sealing path.
# Exercise the TJ-written LLVM emitter, assemble its output with clang, and
# execute the resulting native program against the bundled TJ runtime.
"$TMPBASE/tjc-test" check selfhost/llvm_smoke.tj
TJ_COMPILER_WORKERS=1 TJ_COMPILER_SEAL_AST=0 "$TMPBASE/tjc-test" run selfhost/llvm_smoke.tj > "$TMPBASE/tj-selfhost-generated.ll"
if command -v clang >/dev/null 2>&1; then
  clang -Wno-override-module -O2 "$TMPBASE/tj-selfhost-generated.ll" runtime/tj_runtime.c -lm -pthread -o "$TMPBASE/tj-selfhost-generated"
  result="$("$TMPBASE/tj-selfhost-generated")"
  expected='ADA 10 3 4 true 2 Z ell 65 true true true 5 5 120 1'
  if [ "$result" != "$expected" ]; then
    echo "TJ-written LLVM backend output mismatch: $result" >&2
    exit 1
  fi
  "$TMPBASE/tjc-test" check selfhost/string_methods_smoke.tj
  TJ_COMPILER_WORKERS=1 TJ_COMPILER_SEAL_AST=0 "$TMPBASE/tjc-test" run selfhost/string_methods_smoke.tj > "$TMPBASE/tj-selfhost-string-methods.ll"
  clang -Wno-override-module -O2 "$TMPBASE/tj-selfhost-string-methods.ll" runtime/tj_runtime.c -lm -pthread -o "$TMPBASE/tj-selfhost-string-methods"
  result="$("$TMPBASE/tj-selfhost-string-methods")"
  expected='Hello TJ true true
mixed MIXED Mixed mixed
user.name@example.com true true
2 2
true true true true'
  if [ "$result" != "$expected" ]; then
    echo "TJ-written string method backend output mismatch" >&2
    printf 'Expected:\n%s\nActual:\n%s\n' "$expected" "$result" >&2
    exit 1
  fi
else
  echo "Skipping self-hosted LLVM assembly test: clang not installed"
fi

echo "All TJ compiler and self-hosted frontend/backend tests passed."

# Build and execute the TJ-written compiler driver with stage 0. The resulting
# compiler performs lex -> parse -> check -> emitLLVM -> clang entirely through
# TJ code and the native file/process runtime APIs.
"$TMPBASE/tjc-test" build selfhost/compiler_driver.tj -o "$TMPBASE/tjc-selfhost-driver"
"$TMPBASE/tjc-selfhost-driver" build examples/hello.tj -o "$TMPBASE/tj-selfhost-hello"
selfhost_output="$("$TMPBASE/tj-selfhost-hello")"
if [ "$selfhost_output" != 'Hello from TJ!' ]; then
  echo "TJ-written compiler driver output mismatch: $selfhost_output" >&2
  exit 1
fi

# The stage-1 self-hosted compiler must compile and execute native string
# instance methods, including chains and methods on computed receivers.
"$TMPBASE/tjc-selfhost-driver" build examples/string_methods.tj -o "$TMPBASE/tj-selfhost-string-methods-example"
selfhost_string_output="$("$TMPBASE/tj-selfhost-string-methods-example")"
expected_string_output='User.Name@Example.COM
user.name@example.com
true true
2 11
true true true true
x     x'
if [ "$selfhost_string_output" != "$expected_string_output" ]; then
  echo "TJ-written compiler string-method output mismatch" >&2
  printf 'Expected:\n%s\nActual:\n%s\n' "$expected_string_output" "$selfhost_string_output" >&2
  exit 1
fi

# The self-hosted compiler must use its own checker before invoking clang.
cat > "$TMPBASE/tj-selfhost-invalid.tj" <<'TJ'
fn main():
    let count: int = "not an integer"
TJ
if invalid_output="$("$TMPBASE/tjc-selfhost-driver" build "$TMPBASE/tj-selfhost-invalid.tj" -o "$TMPBASE/tj-invalid" 2>&1)"; then
  echo "self-hosted compiler unexpectedly accepted a type error" >&2
  exit 1
fi
case "$invalid_output" in
  *"TJ:"*) ;;
  *) echo "self-hosted compiler failed to report a type error: $invalid_output" >&2; exit 1 ;;
esac

# A second end-to-end compile checks function calls and recursive control flow.
"$TMPBASE/tjc-selfhost-driver" build examples/factorial.tj -o "$TMPBASE/tj-selfhost-factorial"
selfhost_factorial="$("$TMPBASE/tj-selfhost-factorial")"
if [ "$selfhost_factorial" != '5! = 120' ]; then
  echo "TJ-written compiler factorial output mismatch: $selfhost_factorial" >&2
  exit 1
fi

# CLI contract and diagnostics: token inspection, invalid source, bad extension,
# missing files, and unsupported commands must fail with useful diagnostics.
"$TMPBASE/tjc-test" tokens examples/hello.tj > "$TMPBASE/tj-tokens.out"
grep -q 'IDENT.*main' "$TMPBASE/tj-tokens.out"
cat > "$TMPBASE/tj-invalid-type.tj" <<'TJ'
fn main():
    let count: int = "not an integer"
TJ
if "$TMPBASE/tjc-test" check "$TMPBASE/tj-invalid-type.tj" >"$TMPBASE/tj-invalid-type.out" 2>&1; then
  echo "type-invalid source unexpectedly passed check" >&2
  exit 1
fi
grep -Eq 'TJ:|cannot initialize' "$TMPBASE/tj-invalid-type.out"
if "$TMPBASE/tjc-test" check "$TMPBASE/tj-invalid-type.txt" >"$TMPBASE/tj-bad-extension.out" 2>&1; then
  echo "non-.tj source unexpectedly accepted" >&2
  exit 1
fi
grep -q 'source file must use .tj extension' "$TMPBASE/tj-bad-extension.out"
if "$TMPBASE/tjc-test" check "$TMPBASE/tj-does-not-exist.tj" >"$TMPBASE/tj-missing.out" 2>&1; then
  echo "missing source unexpectedly accepted" >&2
  exit 1
fi
grep -q 'no such file' "$TMPBASE/tj-missing.out"
if "$TMPBASE/tjc-test" unsupported examples/hello.tj >"$TMPBASE/tj-command.out" 2>&1; then
  echo "unsupported command unexpectedly accepted" >&2
  exit 1
fi
grep -q 'Usage: tjc' "$TMPBASE/tj-command.out"

echo "CLI contract and diagnostic tests passed."
