#!/bin/sh
# Compare two source revisions with identical graph fixture and compiler stage.
# Usage: sh scripts/test/test-native-gc-compare.sh /path/to/previous/tj-src [tjc|tjc-stage2-rebuilt]
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || { echo 'usage: scripts/test/test-native-gc-compare.sh previous-source-dir [compiler-name]' >&2; exit 2; }
old=$(CDPATH= cd -- "$1" && pwd)
compiler=${2:-tjc-stage2-rebuilt}
case "$compiler" in tjc|tjc-stage2-rebuilt) ;; *) echo 'expected tjc or tjc-stage2-rebuilt' >&2; exit 2;; esac
[ "$old" != "$root" ] || { echo 'previous source must be a separate directory' >&2; exit 2; }
[ -x "$old/$compiler" ] && [ -x "$root/$compiler" ] || { echo 'bootstrap both trees before comparing' >&2; exit 2; }
cmp "$old/examples/native_gc_parallel_test.tj" "$root/examples/native_gc_parallel_test.tj" || { echo 'graph fixtures differ; comparison refused' >&2; exit 2; }
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-gc-compare.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
(cd "$old"; python3 "$root/tests/run_bounded.py" --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "./$compiler" build examples/native_gc_parallel_test.tj -o "$work/old")
(cd "$root"; python3 "$root/tests/run_bounded.py" --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "./$compiler" build examples/native_gc_parallel_test.tj -o "$work/new")
python3 "$root/tests/native_gc_compare.py" "$work/old" "$work/new"
