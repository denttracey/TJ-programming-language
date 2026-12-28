#!/usr/bin/env python3
"""Normalize C formatting with the local formatter, refusing token changes."""
import hashlib,pathlib,re,subprocess,sys
root=pathlib.Path(__file__).resolve().parents[2]
parts=[*sorted((root/'runtime/source').glob('*.inc')),root/'runtime/tj_runtime.c',root/'internal/tj/tj_runtime.c.txt']
old={p:p.read_bytes() for p in parts}
def tokens():
    pre=subprocess.run(['clang','-E','-P','-pthread',str(root/'runtime/tj_runtime.c')],capture_output=True,check=True)
    proc=subprocess.run(['clang','-x','c','-fsyntax-only','-Xclang','-dump-tokens','-'],input=pre.stdout,capture_output=True,check=True)
    result=[]
    for line in proc.stderr.splitlines():
        if b'Loc=<' not in line:
            if line.strip(): raise RuntimeError('unexpected token dump diagnostic: '+repr(line))
            continue
        # Clang prints token kind and spelling, followed by flags and location.
        result.append(re.split(rb'\t+ *(?=\[|Loc=<)',line,maxsplit=1)[0])
    if not result or not result[-1].startswith(b'eof '):raise RuntimeError('incomplete token dump')
    return result
before=tokens()
try:
    subprocess.run([sys.executable,str(root/'scripts/test/format-runtime.py'),'--write'],check=True)
    if before!=tokens():raise RuntimeError('preprocessed C token stream changed')
    subprocess.run([sys.executable,str(root/'scripts/test/format-runtime.py')],check=True)
    for p,content in old.items():
        if p.read_bytes()!=content:print(f'{p.relative_to(root)}: formatter difference verified')
finally:
    for p,content in old.items():p.write_bytes(content)
if any(p.read_bytes()!=content for p,content in old.items()):
    raise RuntimeError('canonical runtime restoration failed')
print('Platform formatting: preprocessed C token stream identical, canonical files restored')
