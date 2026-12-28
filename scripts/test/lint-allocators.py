#!/usr/bin/env python3
"""No implicit GC/libc allocator selection: validate canonical runtime fragments."""
import re
from pathlib import Path
root = Path(__file__).resolve().parents[2]
comments = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
raw = re.compile(r'\b(?:malloc|calloc|realloc|free|strdup)\b')
allowed = {'return malloc(n);', 'return calloc(n, size);', 'return realloc(p, n);', 'free(p);'}
seen = set()
for path in sorted((root/'runtime/source').glob('*.inc')):
    body = comments.sub(lambda m: '\n'*m[0].count('\n'),path.read_text())
    for line_no,line in enumerate(body.splitlines(),1):
        if raw.search(line):
            key=line.strip()
            if path.name != '00_gc_core.inc' or key not in allowed or key in seen:
                raise SystemExit(f'{path}:{line_no}: ambiguous allocator: {line.strip()}')
            seen.add(key)
assert seen==allowed, (seen,allowed)
print('Explicit runtime allocator ownership lint: PASS')
