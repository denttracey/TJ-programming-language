#!/usr/bin/env python3
"""Compare two compiler revisions on an identical straight-line corpus.

Usage: python3 bench/native_cfg_compiler_overhead.py /old/tjc-stage1 ./tjc-stage2-rebuilt
Both binaries must support -O3. This measures IR emission only; it is not a
whole-bootstrap measurement or an isolated ablation of the candidate cache.
"""
import hashlib, os, pathlib, statistics, subprocess, sys, tempfile, time
if len(sys.argv)!=3:
    raise SystemExit(__doc__)
compilers=[pathlib.Path(x).resolve(strict=True) for x in sys.argv[1:]]
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
with tempfile.TemporaryDirectory(prefix='tj-overhead-') as td:
    p=pathlib.Path(td); source=p/'corpus.tj'; out=p/'corpus.ll'
    text=[]
    for i in range(160):
        text.append(f'fn leaf{i}(n: int, f: int) -> int:\n    return n * f + 1\n\nfn caller{i}(n: int) -> int:\n    return leaf{i}(n, 7) + leaf{i}(n, 3)\n')
    text.append('fn main():\n    println(caller159(9))\n')
    source.write_text('\n'.join(text))
    rows=[[],[]]; digests={}
    print('Identical corpus: 320 typed functions, 320 direct call sites; -O3; 5 alternating emission trials',flush=True)
    for trial in range(5):
        for i in ((0,1) if trial%2==0 else (1,0)):
            start=time.perf_counter()
            subprocess.run([str(compilers[i]),'emit-ir',str(source),'-O3','-o',str(out)],env=base,check=True,capture_output=True,timeout=180)
            rows[i].append((time.perf_counter()-start)*1000)
            digest=hashlib.sha256(out.read_bytes()).hexdigest()
            assert i not in digests or digests[i]==digest, 'nondeterministic IR'
            digests[i]=digest
    for i in (0,1):
        print(f'{compilers[i]}: median {statistics.median(rows[i]):.3f} ms',flush=True)
    print(f'Output hashes match={digests[0]==digests[1]}')
