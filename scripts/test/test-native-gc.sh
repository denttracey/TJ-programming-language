#!/usr/bin/env sh
# Build and stress-test both current native compiler stages. Bootstrap first.
set -eu
cd "$(dirname "$0")/../.."
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$@"
)
export TJ_PATH=.
if [ ! -x ./tjc ] || [ ! -x ./tjc-stage2-rebuilt ]; then
    echo 'Run sh selfhost/bootstrap.sh first.' >&2; exit 1
fi
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-gc-roots.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM
compile_checked ./tjc build examples/native_gc_roots_test.tj -o "$TMPBASE/roots0"
compile_checked ./tjc-stage2-rebuilt build examples/native_gc_roots_test.tj -o "$TMPBASE/roots2"
python3 tests/native_gc_roots_integration.py "$TMPBASE/roots0" "$TMPBASE/roots2"
