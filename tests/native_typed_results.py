#!/usr/bin/env python3
"""Typed sum, error, numeric and metadata qualification, both native compilers."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
EXPECTED=b'''9
0
cleanup
7
42
9223372036854775807
-9223372036854775808
-9223372036854775808
9223372036854775807
true
parse rejected
parse rejected
parse rejected
parse rejected
parse rejected
invalid bencode or integer outside signed 64-bit range
invalid field length
total file length exceeds signed 64-bit range
typed results: PASS
'''
PREFIX='enum E:\n    A(n: int)\n    B\n'
NEGATIVE=[
 'enum int:\n    A\nfn main():\n    println(int.A)\n',
 PREFIX+'fn main():\n    println(E{})\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A(n):\n            println(n)\n',
 PREFIX+'fn main():\n    match E.B:\n        A(n):\n            println(n)\n        A(m):\n            println(m)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    println(E.A("no"))\n',
 PREFIX+'fn main():\n    println(E.A())\n',
 PREFIX+'fn main():\n    println(E.C)\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A:\n            println(1)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    match 1:\n        A(n):\n            println(n)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A(n):\n            n = 2\n        B:\n            println(0)\n',
 'enum E:\n    A\n    A\nfn main():\n    println(1)\n',
 'enum E:\n    A(n: int, n: int)\nfn main():\n    println(1)\n',
 PREFIX+'enum F:\n    A(n: int)\n    B\nfn main():\n    match E.A(1):\n        A(n):\n            println(n)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    println(E{__tj_local_enum_tag: 0, __tj_local_enum_payload: false})\n',
]
def run(args,env=ENV):return subprocess.run(list(map(str,args)),env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-sums-') as tmp:
 d=Path(tmp);src=d/'bad.tj';binary=d/'program'
 for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
  for i,text in enumerate(NEGATIVE):
   src.write_text(text);r=run([compiler,'check',src]);assert r.returncode!=0,(compiler,'accepted negative',i,r.stdout,r.stderr)
  n=0
  for profile in ['-O0','-O3','-Os']:
   r=run([compiler,'build','examples/typed_results_test.tj',profile,'-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
   for gc in ['full','generational']:
    r=run([binary],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==EXPECTED,(compiler,profile,gc,r.stdout,r.stderr);n+=1
  print(f'{compiler}: {len(NEGATIVE)} negative enum cases, {n} native GC/profile executions PASS',flush=True)
