#!/bin/sh
# Compile the actual assembly switch routine for Linux and Darwin ABI targets.
# Cross-assembly is not a substitute for running the full runtime on each OS.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-context.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
python3 - "$work/context.c" <<'PY'
from pathlib import Path
import re, sys
s = Path('runtime/tj_runtime.c').read_text()
context = re.search(r'typedef\s+struct\s*\{\s*uint64_t\s+words\s*\[\s*24\s*\]\s*;\s*\}\s*TJContext\s*;', s)
if not context:
    raise SystemExit('TJContext declaration not found')
start = context.start()
boundary = re.search(r'\benum\s*\{\s*TJ_FIBER_NEW\b', s[context.end():])
if not boundary:
    raise SystemExit('TJ fiber enum boundary not found')
end = context.end() + boundary.start()
# The extracted assembly uses the same parameter annotation as the full runtime.
# Copy its canonical definition rather than silently stripping the annotation.
unused = re.findall(r'^#define[ \t]+TJ_MAYBE_UNUSED[ \t]+[^\r\n]+$', s, re.MULTILINE)
if len(unused) != 1:
    raise SystemExit('expected one TJ_MAYBE_UNUSED definition')
Path(sys.argv[1]).write_text('typedef unsigned long long uint64_t;\n' + unused[0] + '\n' + s[start:end] + '\nvoid smoke(TJContext *a,TJContext *b){tj_context_switch(a,b);}\n')
PY
for target in x86_64-unknown-linux-gnu aarch64-unknown-linux-gnu x86_64-apple-macos11 arm64-apple-macos11; do
    "${CC:-clang}" -target "$target" -ffreestanding -O2 -c "$work/context.c" -o "$work/$target.o"
    test -s "$work/$target.o"
    printf '%s context assembly: PASS\n' "$target"
done
