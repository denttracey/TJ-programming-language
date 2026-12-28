#!/usr/bin/env python3
"""Closed generic sums, nullable types and strict conversion/error edges."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
EXPECTED=b'42\nabsent\n123\nbad number\n8\n-1\n'+b'conversion rejected\ncleanup\n'*5+b'5\ngeneric results: PASS\n'
NEGATIVE=[
 'let v: Option[int] = Option[string].Some("a")',
 'let v: Option[int] = Option[int].Some("a")',
 'let v: Result[int,string] = Result[int,string].Err(4)',
 'let v: Result[int] = 0',
 'let v: Option[int,string] = 0',
 'let v: Option[void] = 0',
 'let v: void? = 0',
 'let v: int? = 1',
 'let v: Option[Missing] = Option[Missing].None',
 'match Option[int].Some(1):\n        Some(n):\n            println(n)',
 'match Result[int,string].Ok(1):\n        Ok(n):\n            println(n)\n        Err:\n            println("bad")',
]
def run(args,env=ENV):
 return subprocess.run(list(map(str,args)),env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-generic-') as tmp:
 d=Path(tmp);src=d/'bad.tj';binary=d/'program'
 module=d/'helper.tj';main=d/'main.tj'
 module.write_text('fn helper() -> Option[int64]:\n    return Option[int64].Some(23)\n')
 main.write_text('import "helper"\nfn main():\n    let value: int? = helper()\n    match value:\n        Option[int].Some(n):\n            println(n)\n        None:\n            println(0)\n')
 for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
  for i,text in enumerate(NEGATIVE):
   src.write_text('fn main():\n    '+text+'\n');r=run([compiler,'check',src]);assert r.returncode!=0,(compiler,'accepted negative',i,r.stdout,r.stderr)
  r=run([compiler,'build',main,'-O3','-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
  r=run([binary],dict(ENV,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==b'23\n',(compiler,r.stdout,r.stderr)
  n=0
  for profile in ['-O0','-O3','-Os']:
   r=run([compiler,'build','examples/generic_results_test.tj',profile,'-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
   for gc in ['full','generational']:
    r=run([binary],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==EXPECTED,(compiler,profile,gc,r.stdout,r.stderr);n+=1
  print(f'{compiler}: {len(NEGATIVE)} negative cases, cross-module alias, {n} native GC/profile executions PASS',flush=True)
