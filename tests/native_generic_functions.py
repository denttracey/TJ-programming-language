#!/usr/bin/env python3
"""Explicit templates, cross-module nominal types, two-result returns, bound callables."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH'] = str(ROOT)
EXPECTED = b'42\nhello\n3\n2 99 1\npair cleanup\n17 success\npair cleanup\npair rejected\n42\nanswer: 42 other: 7 3\nanswer: 5\noriginal\ncallback cleanup\ncallback rejected\ngeneric functions: PASS\n'
PREFIX='''struct Box[T]:
    value: T

enum Choice[T,E]:
    Good(value: T)
    Bad(error: E)

fn identity[T](value: T) -> T:
    return value

fn add(x: int) -> int:
    return x+1

fn bound(x: string, y: int) -> string:
    return x+toString(y)

fn pair() -> (int,string):
    return 1, "a"
'''
NEG=[
 PREFIX+'fn main():\n    let x: Box[int] = Box[string]{value: "a"}\n',
 PREFIX+'fn main():\n    let x = identity[int]("wrong")\n',
 PREFIX+'fn main():\n    let x = identity[int,string](1)\n',
 PREFIX+'fn main():\n    let x = identity[Missing](1)\n',
 PREFIX+'fn main():\n    let x: Box[[]Missing] = Box[[]Missing]{value: []Missing{}}\n',
 PREFIX+'fn main():\n    let x: Box[void] = 0\n',
 PREFIX+'fn main():\n    match Choice[int,string].Good(1):\n        Good(n):\n            println(n)\n',
 PREFIX+'fn main():\n    let x = Choice[int,string].Bad(1)\n',
 PREFIX+'fn main():\n    let x: Callable[int,int] = fnref[string,int](add)\n',
 PREFIX+'fn main():\n    let x = bind[string,int,string](bound, 3)\n',
 PREFIX+'fn main():\n    let x = fnref[int,int](add)\n    println(x.call("bad"))\n',
 PREFIX+'fn main():\n    let a,b = 1\n',
 PREFIX+'fn main():\n    let a,a = pair()\n',
 'fn fail() -> (int,string):\n    return 1, 2\n',
 'fn fail() -> (int,int,int):\n    return 1,2\n',
 'fn fail() -> int:\n    return 1,2\n',
 'struct Bad:\n    field: []Missing\n',
 'fn bad() -> Missing:\n    throw Error("Failure", "bad")\n',
 'fn bad(x: map[string][]Missing):\n    println(x)\n',
 'fn main():\n    let x = []Missing{}\n',
 'fn main():\n    let x: map[string]int = {"a":"wrong"}\n',
 'fn main():\n    let x = {"a":1}\n    let y: map[string]any = x\n',
 'fn main():\n    let x = []int{1}\n    let y: []any = x\n',
 'class C:\n    x: int\n    fn init(self, x: int):\n        self.x = x\nfn main():\n    let x = C("bad")\n',
 'struct Bad[T,T]:\n    field: T\n',
]
NEG += [
 'struct Bad[T]:\n    T: int\n',
 'fn bad() -> (int,int,int):\n    return 1,2,3,4\n',
 'fn triple() -> (int,int,int):\n    return 1,2,3\nfn main():\n    let a,b = triple()\n',
 'fn triple() -> (int,int,int):\n    return 1,2,3\nfn main():\n    let a,b,a = triple()\n',
 'fn triple() -> (int,string,int):\n    return 1,"x",3\nfn main():\n    var a = 0\n    var b = 0\n    var c = 0\n    a,b,c = triple()\n',
 'fn bad() -> (int,int,int,int,int,int,int,int,int,int,int,int,int,int,int,int,int):\n    return 0\n',
]
NEG += [
 'fn main():\n    var a = 1\n    a,a = pair()\n',
 PREFIX+'fn main():\n    let a = 1\n    var b = ""\n    a,b = pair()\n',
 PREFIX+'fn main():\n    var a = ""\n    var b = 1\n    a,b = pair()\n',
 PREFIX+'fn main():\n    var a = 1\n    var b = 2\n    a,b = 1\n',
 'struct Grow[T]:\n    field: Grow[[]T]\nfn main():\n    let x: Grow[int] = 0\n',
]
# Architecture III intentionally permits value/type name reuse on its AST path.
# Exercise the old negative cases as concrete specializations, not merely unused declarations.
SHADOW = """fn local[T](value: T) -> T:
    let T = value
    return T
fn parameter[T](T: int) -> int:
    return T
fn main():
    println(local[int](42), local[string]("ok"), parameter[string](7))
"""
def clean_reject(compiler, i, r):
    diagnostic = (r.stderr + r.stdout).strip()
    forbidden = (b'panic:', b'fatal error:', b'segmentation fault', b'addresssanitizer', b'traceback (most recent call last)')
    assert r.returncode == 1 and diagnostic and not any(x in diagnostic.lower() for x in forbidden), (compiler, i, r.returncode, diagnostic)
    if i == len(NEG)-5:
        assert b'duplicate tuple assignment target' in diagnostic, (compiler,i,diagnostic)
    if i == len(NEG)-1:
        assert b'generic specialization limit (256) exceeded' in diagnostic, (compiler,i,diagnostic)

def run(args,env=ENV):
    return subprocess.run([str(x) for x in args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=300)
with tempfile.TemporaryDirectory(prefix='tj-generic-functions-') as tmp:
    d=Path(tmp); src=d/'source.tj';binary=d/'program';helper=d/'helper.tj';main=d/'main.tj'
    helper.write_text('struct Shared[T]:\n    value: T\nfn shared[T](value: T) -> Shared[T]:\n    return Shared[T]{value: value}\nfn fromModule() -> Shared[int64]:\n    return shared[int64](42)\n')
    main.write_text('import "helper"\nfn main():\n    let x: Shared[int] = fromModule()\n    let y: Shared[int64] = shared[int](x.value)\n    println(y.value)\n')
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for i,text in enumerate(NEG):
            src.write_text(text);r=run([compiler,'check',src]);clean_reject(compiler,i,r)
        r=run([compiler,'build',main,'-O3','-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
        r=run([binary],dict(ENV,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==b'42\n',(compiler,r.stdout,r.stderr)
        src.write_text(SHADOW)
        r=run([compiler,'build',src,'-O3','-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
        for mode in ['full','generational']:
            r=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'))
            assert r.returncode==0 and r.stdout==b'42 ok 7\n',(compiler,mode,r.stdout,r.stderr)
        n=0
        for profile in ['-O0','-O1','-O2','-O3','-Os']:
            r=run([compiler,'build','examples/generic_functions_test.tj',profile,'-o',binary]);assert r.returncode==0,(compiler,profile,r.stdout,r.stderr)
            for mode in ['full','generational']:
                r=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==EXPECTED,(compiler,profile,mode,r.stdout,r.stderr);n+=1
        for profile in ['-O0','-O3','-Os']:
            r=run([compiler,'build','examples/tuple_assignment_test.tj',profile,'-o',binary]);assert r.returncode==0,(compiler,profile,r.stdout,r.stderr)
            for mode in ['full','generational']:
                r=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==b'tuple assignment and result composition: PASS\n',(compiler,profile,mode,r.stdout,r.stderr)
                n+=1
        print(f'{compiler}: {len(NEG)} negative cases, cross-module specialization, 2 shadowing GC executions, {n} GC/profile executions PASS',flush=True)
