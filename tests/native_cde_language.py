#!/usr/bin/env python3
"""C/D/E preview: inference, propagation, callable arity, closures, namespaces.
Cross-compiler clean rejection, exact stdout and GC/profile qualification.
"""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH'] = str(ROOT)
CASES = {
    'examples/generic_inference_test.tj': '42 hello true -1 2.5\n42 ok hello param 7\n',
    'examples/callable_arity_test.tj': '7 42 sum=42\nping\n9 ok\n36 42\n',
    'examples/lambda_capture_test.tj': '42 40 42\n42 43 42\n42\ncallback ok\n',
    'examples/result_propagation_test.tj': 'cleanup\n42\ncleanup\nbad value\n6\nnone\n42 1\nfailure 2\ngeneric\n',
    'examples/namespaces/main.tj': '42 43\n',
}
ID = 'fn id[T](x: T) -> T:\n    return x\n'
RESULT = 'fn get() -> Result[int,string]:\n    return Result[int,string].Ok(1)\n'
NEG = [
    (ID+'fn main():\n    println(id(1+"x"))\n', 'cannot infer generic parameter'),
    ('fn same[T](a: T,b: T) -> T:\n    return a\nfn main():\n    println(same(1,"x"))\n', 'conflicting generic inference'),
    (ID+'fn main():\n    let n = 1+"x"\n    println(id(n))\n','cannot infer generic parameter'),
    ('fn make[T]() -> T:\n    throw Error("Failure", "bad")\nfn main():\n    println(make())\n','cannot infer generic parameter'),
    (RESULT+'fn main():\n    let x = get()?\n','postfix ? requires'),
    (RESULT+'fn bad() -> Result[string,int]:\n    let x = get()?\n    return Result[string,int].Ok("x")\n',''),
    (RESULT+'fn bad(a: int) -> Result[int,string]:\n    let x = get()?\n    let a = 3\n    return Result[int,string].Ok(x+a)\n','already declared'),
    (RESULT+'fn bad() -> Result[int,string]:\n    let x = get()?\n    let x = 3\n    return Result[int,string].Ok(x)\n','already declared'),
    (RESULT+'fn bad() -> Result[int,string]:\n    return get()?\n','postfix ? requires'),
    ('fn f(a: int,b: int) -> int:\n    return a+b\nfn main():\n    let c = fnref[int,int,int](f)\n    println(c.call(1))\n',''),
    ('fn f() -> int:\n    return 1\nfn main():\n    let c: Callable[void] = fnref[int](f)\n',''),
    ('fn main():\n    let c = lambda[int,int](a,b: a+b)\n','expected :'),
    ('fn main():\n    let c = lambda[int,int,int](a,a: a)\n','duplicate lambda parameter'),
    ('fn main():\n    let a = parseInt("3")\n    let c = lambda[int](: a)\n','requires a declared type'),
    ('fn generic[T](x: T) -> Callable[T]:\n    return lambda[T](: x)\n','direct non-generic free-function body'),
    ('fn main():\n    let c = lambda[int](: local())\n    fn local() -> int:\n        return 1\n','local function declarations cannot share'),
    ('namespace sample\nfn main():\n    println(1)\n','namespace modules cannot declare main'),
    ('fn f() -> int:\n    return 1\nnamespace sample\n','namespace must be'),
    ('import "'+str(ROOT/'examples/namespaces/first.tj')+'"\nimport "'+str(ROOT/'examples/namespaces/second.tj')+'"\nfn main():\n    let a: first::Box[int] = second::make(2)\n',''),
    ('fn main():\n    let c: Callable[] = 1\n','Callable requires'),
    ('fn main():\n    let c = fnref[int,int,int,int,int,int,int,int,int,int](missing)\n','callable requires'),
]
def run(args,env=ENV):
    return subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=300)
with tempfile.TemporaryDirectory(prefix='tj-cde-') as tmp:
    d=Path(tmp); src=d/'negative.tj'; binary=d/'program'
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for i,(source,expect) in enumerate(NEG):
            src.write_text(source)
            r=run([compiler,'check',src]); diagnostic=(r.stdout+r.stderr).strip()
            assert r.returncode==1 and diagnostic and not any(x in diagnostic.lower() for x in (b'panic:',b'fatal error:',b'segmentation fault',b'addresssanitizer',b'traceback')), (compiler,i,r.returncode,diagnostic)
            if expect: assert expect.lower().encode() in diagnostic.lower(),(compiler,i,diagnostic)
        count=0
        for source,expected in CASES.items():
            for profile in ['-O0','-O3','-Os']:
                r=run([compiler,'build',source,profile,'-o',binary]);assert r.returncode==0,(compiler,source,profile,r.stdout,r.stderr)
                for gc in ['full','generational']:
                    r=run([binary],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))
                    assert r.returncode==0 and r.stdout==expected.encode(),(compiler,source,profile,gc,r.returncode,r.stdout,r.stderr)
                    count+=1
        print(f'{compiler}: {len(NEG)} clean rejections, {count} profile/GC executions PASS',flush=True)
