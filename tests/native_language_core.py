#!/usr/bin/env python3
"""Cross-backend language core qualification; no expected failures swallowed."""
import os,subprocess,sys,tempfile,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE['TJ_COMPILER_INTERNALS']='1'
EXPECTED='''true 42
finally f
bad
finally f
finally g
20 9 123
1
cleanup 1
cleanup 2
3
cleanup 3
cleanup 4
mismatch cleanup
caught 17
new
done
unicode STRASSE strasse école ǲabc
true true true false
é true true true
binary 21
bytes index out of range
97
0
29483
expected int in any
array index out of range
evaluation cleanup
return evaluation
2 3
inner cleanup
outer cleanup
9
'''.encode()
NEGATIVE=[
'fn main():\n    let x: any = 1\n    println(asType(x,"Missing"))\n',
'fn main():\n    let x: any = 1\n    let t = "int"\n    println(asType(x,t))\n',
'fn main():\n    let x: any = []int{1}\n    println(asType(x,"[]int"))\n',
'fn main():\n    let x: any = 1\n    println(asInt(x,1))\n',
'fn main():\n    for x in 42:\n        println(x)\n',
'fn main():\n    for x in []int{1}:\n        x = 2\n',
'fn main():\n    try:\n        throw 1\n    catch e: Missing:\n        println(e)\n',
'fn main():\n    try:\n        throw 1\n    catch e: int:\n        e = 2\n',
'fn f() -> int:\n    try:\n        println(1)\n    finally:\n        println(2)\nfn main():\n    println(f())\n',
'fn main():\n    let s = "a"\n    println(s.casefold(1))\n',
'fn main():\n    let s = "a"\n    println(s.find(1))\n',
'fn main():\n    let é = 1\n    println(é)\n',
]
EXTRA='''import "native/concurrency"
fn once() -> []int:
    println("once")
    return []int{1,2,3}
struct Failure:
    code: int
fn keep() -> int:
    try:
        throw Failure{code: 57}
    finally:
        var i: int = 0
        while i < 200:
            let tmp = []string{toString(i),"x"}
            i += len(tmp)
fn worker(i: int) -> int:
    return keep()
fn main():
    for x in once():
        println(x)
    try:
        keep()
    catch e: Failure:
        println(e.code)
    try:
        let t = spawn(worker, 1)
        println(join(t))
    catch e: Failure:
        println(e.code)
    try:
        let m: map[string]int = {"a": 1}
        println(m["missing"])
    finally:
        println("uncaught cleanup")
    println("UNREACHABLE")
'''
EXTRA_OUT=b'once\n1\n2\n3\n57\n57\nuncaught cleanup\n'
def run(args,env=BASE):return subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=240)
def ok(args,env=BASE):
 p=run(args,env);assert p.returncode==0,(args,p.returncode,p.stdout,p.stderr);return p
with tempfile.TemporaryDirectory(prefix='tj-core-') as tmp:
 d=Path(tmp);src=d/'source.tj';exe=d/'program';extra=d/'extra.tj';extra.write_text(EXTRA)
 rows=json.loads((ROOT/'runtime/builtins.json').read_text())
 methods=[r for r in rows if r.get('receiver')]
 samples={'string':'"a"','bytes':'bytes.fromhex("00")','bytearray':'bytearray(1)','int':'0','binary':'bytes.fromhex("00")'}
 compilers=sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']
 if './tjc' in compilers:
  p=ok(['./tjc','vm-run','examples/language_control_test.tj']);assert p.stdout==EXPECTED,(p.stdout,EXPECTED)
  print('Stage 0 VM language core: PASS',flush=True)
 for cc in compilers:
  prefix='fn main():\n'
  calls=[samples[r['receiver']]+'.'+r['method']+'('+', '.join(samples[t] for t in r['params'])+')' for r in methods]
  src.write_text(prefix+''.join('    '+call+'\n' for call in calls));ok([cc,'check',src])
  for r,call in zip(methods,calls):
   # Append a spurious argument; every receiver signature must reject it.
   wrong=call[:-1]+(', ' if r['params'] else '')+'true)'
   src.write_text(prefix+'    '+wrong+'\n');p=run([cc,'check',src]);assert p.returncode!=0,(cc,wrong,p.stdout)
  print(f'{cc}: {len(methods)} valid receiver methods and {len(methods)} invalid method arities PASS',flush=True)
  for i,code in enumerate(NEGATIVE):
   src.write_text(code);p=run([cc,'check',src]);assert p.returncode!=0,(cc,i,code,p.stdout)
  for opt in ['-O0','-O3','-Os']:
   ok([cc,'build','examples/language_control_test.tj',opt,'-o',exe]);
   for gc in ['full','generational']:
    p=ok([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));assert p.stdout==EXPECTED,(cc,opt,gc,p.stdout,EXPECTED)
   ok([cc,'build',extra,opt,'-o',exe]);
   for gc in ['full','generational']:
    p=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));assert p.returncode!=0 and p.stdout==EXTRA_OUT and b'map key does not exist' in p.stderr,(cc,opt,gc,p.stdout,p.stderr)
  print(f'{cc}: {len(NEGATIVE)} negative cases, 12 native GC/profile executions PASS',flush=True)
