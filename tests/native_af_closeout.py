#!/usr/bin/env python3
"""Focused A–F closeout checks (both compiler generations)."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH']=str(ROOT)
CENV=dict(ENV,TJ_COMPILER_WORKERS='auto',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432')
CASES={
 'examples/af_numeric_map_key_test.tj': b'Numeric map keys: PASS\n',
 'examples/af_scalar_widening_test.tj': b'Scalar widening: PASS\n',
 'examples/af_callable_resolution_test.tj': b'42 42 42 42 42 42\n',
 'examples/af_nested_statement_test.tj': b'42 42\n',
 'examples/af_inference_scopes_test.tj': b'42 42 yes 42 42\nok\n42\n',
 'examples/af_retry_policy_test.tj': b'retry policy: PASS\n',
 'examples/namespaces/visibility.tj': b'42\n',
}
NEG=[
 ('fn main():\n    let n = 1\n    n()\n','not callable'),
 ('fn make() -> Callable[int,int]:\n    return lambda[int,int](x: x)\nfn main():\n    make()()\n','wrong argument count'),
 ('fn make() -> Callable[int,int]:\n    return lambda[int,int](x: x)\nfn main():\n    make()("bad")\n','argument type mismatch'),
 ('namespace hidden\nprivate struct Record:\n    value: int\npublic fn leak() -> hidden::Record:\n    return hidden::Record{value:42}\n','public declaration exposes private module type'),
 ('namespace hidden\nprivate struct Record:\n    value: int\npublic struct Wrapper:\n    records: []hidden::Record\n','public declaration exposes private module type'),
 ('import "examples/namespaces/visibility_lib"\nfn main():\n    println(isType(42,"__tj_local_ns_10_visibility_Hidden"))\n','reserved compiler type literal'),
 ('fn id[T](x: T) -> T:\n    return x\nfn main():\n    if true:\n        let hidden = 42\n    println(id(hidden))\n','cannot infer generic parameter'),
 ('fn main():\n    let f = lambda[Callable[int]]():\n        let n = 1\n        return lambda[int]():\n            n = 2\n            return n\n','cannot rebind a snapshot capture'),
]
def run(args,env=CENV):
    return subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-closeout-') as temp:
    src=Path(temp)/'negative.tj'; binary=Path(temp)/'program'
    for cc in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for source,expect in NEG:
            src.write_text(source); p=run([cc,'check',src]); msg=(p.stdout+p.stderr).lower()
            assert p.returncode==1 and expect.encode() in msg and not any(x in msg for x in (b'panic:',b'fatal error:',b'segmentation fault',b'addresssanitizer',b'traceback')),(cc,source,p.returncode,msg)
        count=0
        for path,want in CASES.items():
            print(f'{cc}: {path}',flush=True)
            for profile in os.environ.get('TJ_CLOSEOUT_PROFILES','-O0 -O3 -Os').split():
                p=run([cc,'build',path,profile,'-o',binary]); assert p.returncode==0,(cc,path,profile,p.stdout,p.stderr)
                for mode in ('full','generational'):
                    p=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1')); assert p.returncode==0 and p.stdout==want,(cc,path,profile,mode,p.returncode,p.stdout,p.stderr); count+=1
        print(f'{cc}: {len(NEG)} clean rejections, {count} profile/GC runs PASS',flush=True)
