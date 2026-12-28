#!/usr/bin/env sh
# Compare existing Stage 2 binaries and run bootstrap smoke/conformance tests.
# This does not rebuild or prove freshness of the supplied executables.
set -eu
cd "$(dirname "$0")/../.."
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-bootstrap.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM
for compiler in tjc tjc-stage2 tjc-stage2-rebuilt; do
  [ -x "$compiler" ] || { echo "missing $compiler; run selfhost/bootstrap.sh first" >&2; exit 1; }
done

sh scripts/bootstrap/compare-binaries.sh tjc-stage2 tjc-stage2-rebuilt

./tjc-stage2 examples/classes.tj "$TMPBASE/tj-bootstrap-classes"
"$TMPBASE/tj-bootstrap-classes"
./tjc-stage2 examples/typed_methods.tj "$TMPBASE/tj-bootstrap-typed-methods"
"$TMPBASE/tj-bootstrap-typed-methods"
./tjc-stage2 examples/typed_aggregates.tj "$TMPBASE/tj-bootstrap-typed-aggregates"
"$TMPBASE/tj-bootstrap-typed-aggregates"
./tjc-stage2 examples/modules/main.tj "$TMPBASE/tj-bootstrap-modules"
"$TMPBASE/tj-bootstrap-modules"
./tjc-stage2 examples/modules_nested/main.tj "$TMPBASE/tj-bootstrap-modules-nested"
NESTED_MODULE_OUTPUT=$("$TMPBASE/tj-bootstrap-modules-nested")
[ "$NESTED_MODULE_OUTPUT" = "12" ] || { echo "nested imported-function/class test failed: $NESTED_MODULE_OUTPUT" >&2; exit 1; }
./tjc-stage2 build examples/btclient.tj -o "$TMPBASE/tj-bootstrap-btclient-imported"
./tjc-stage2 examples/hello.tj "$TMPBASE/tj-bootstrap-hello"
"$TMPBASE/tj-bootstrap-hello"
python3 tests/native_nested_loop_control.py ./tjc ./tjc-stage2 ./tjc-stage2-rebuilt
sh selfhost/cli_test.sh
printf '%s\n' "stage-0 -> stage-1 -> stage-2 bootstrap verified"
