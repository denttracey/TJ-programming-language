#!/usr/bin/env python3
"""Check semantic rejection parity and native/VM execution, not diagnostic text identity."""
import os, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
negative=[
'fn main():\n    let x = 1\n    x = 2\n',
'fn main():\n    let x = 1\n    x += 1\n',
'fn f(x: int):\n    x = 2\n',
'let x = 1\nx = 2\n',
'fn f(x: bool) -> int:\n    if x:\n        return 1\n',
'fn main():\n    let x = []string{"a"}\n    let y: []any = x\n',
'fn main():\n    let x = []any{"a"}\n    let y: []int = x\n',
'fn main():\n    let x = []int{"a"}\n',
'fn main():\n    println("a"["0"])\n',
'fn main():\n    let x = 1 println(x)\n',
'fn main():\n    var x = 1\n    x := 2\n',
'fn main():\n    let x = [1]\n    x[0] := 2\n',
'fn main():\n    let m: map[string]int = {"x": 1}\n    println(mapGet(m, "x", "bad"))\n',
'fn main():\n    let m: map[string]int = {"x": 1}\n    println(mapHas(m, 1))\n',
'import "native/network"\nfn main():\n    tcpPollMany([1], [1], "bad")\n',
'import "native/gui"\nfn main():\n    guiNativeOpen("title", true, 20)\n',
'fn main():\n    println("\\x00")\n',
'import "strings"\nfn main():\n    println("old")\n',
]
positive='''fn alias(a: int64, b: float) -> float64:
    return b * a
fn main():
    let n = 7
    if true:
        n := 3
        n *= 2
        println(n)
    println(n)
    let v: float = 1.5
    println(alias(4, v))
    let xs: []int = []int{1, 2}
    xs[0] = 5
    println(xs[0], xs[1])
    let m: map[string]int = {"one": 1}
    println(mapHas(m, "one"), mapHas(m, "two"), mapGet(m, "two", 42))
    let t = "aé猫🙂"
    println(len(t), t[1], t[2], t[3], t.find("猫"))
'''
expected='6\n7\n6\n5 2\ntrue false 42\n4 é 猫 🙂 2\n'
invalid_reads=[('let a = []int{1}', 'a[99]', 'array index out of range'),('let a = []int{1}', 'a[-1]', 'array index out of range'),('let a = "a"','a[1]','string index out of range'),('let a: map[string]int = {"one": 1}', 'a["missing"]','map key does not exist')]
def run(args, fail=False, env=base):
 p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
 if (p.returncode!=0)!=fail:raise AssertionError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
 return p
with tempfile.TemporaryDirectory(prefix='tj-semantics-') as td:
 d=Path(td); src=d/'case.tj'; exe=d/'case'; pos=d/'positive.tj';pos.write_text(positive)
 if Path('tjc').exists():assert run(['./tjc','vm-run',pos]).stdout==expected
 for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
  for i,text in enumerate(negative):
   src.write_text(text)
   try:run([c,'check',src],fail=True)
   except AssertionError as e:raise AssertionError(f'negative case {i+1}: {text}\n{e}')
  for opt in ('-O0','-O3','-Os'):
   run([c,'build',pos,opt,'-o',exe])
   for gc in ('full','generational'):
    assert run([exe],env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==expected
   # Exercise all failures in a try block, including native scalar fallbacks.
   body='fn main():\n'
   for i,(decl,expr,diagnostic) in enumerate(invalid_reads):
    body+=f'    if true:\n        {decl}\n        try:\n            println({expr})\n        catch err:\n            println(toString(err))\n'
   src.write_text(body)
   run([c,'build',src,opt,'-o',exe])
   for gc in ('full','generational'):
    assert run([exe],env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==''.join(x[2]+'\n' for x in invalid_reads)
  for decl,expr,diagnostic in invalid_reads:
   src.write_text(f'fn main():\n    {decl}\n    println({expr})\n')
   run([c,'build',src,'-O3','-o',exe]);r=run([exe],fail=True);assert diagnostic in r.stderr
  print(f'{c}: {len(negative)} negative checks, 12 GC/profile executions and 4 uncaught failures PASS',flush=True)
