#!/usr/bin/env python3
"""Cross-compiler positive and negative tests for A–F follow-up 2."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH']=str(ROOT)
CASES={
 'examples/af_structural_inference_test.tj':b'42 ok\n',
 'examples/af_scoped_callables_test.tj':b'42\n42\n42\n42\n42\n',
 'examples/af_generic_constraints_test.tj':b'TJ native TJ\n',
 'examples/namespaces/aliases.tj':b'42 43\n',
 'examples/af_network_policy_test.tj':b'network policy: PASS\n',
}
NAMED='interface Named:\n    fn label(self) -> string\n'
FIRST='examples/namespaces/first'
SECOND='examples/namespaces/second'
FLAT='examples/modules/lib/math'
NEG=[
 (NAMED+'fn identity[T: Named](x: T) -> T:\n    return x\nfn main():\n    println(identity[int](42))\n','does not satisfy interface constraint'),
 ('fn identity[T: int](x: T) -> T:\n    return x\nfn main():\n    println(42)\n','constraint must name an interface'),
 ('fn identity[T: Missing](x: T) -> T:\n    return x\nfn main():\n    println(42)\n','constraint must name an interface'),
 ('struct A:\n    x: int\nfn main():\n    let a = A{x:1,x:2}\n','duplicate struct literal field'),
 ('fn first[K,V](m: map[K]V,k: K) -> V:\n    return m[k]\nfn main():\n    let m: map[string]int = {"a":1}\n    println(first(m,1))\n','conflicting generic inference'),
 (f'import "{FIRST}" as same\nimport "{SECOND}" as same\nfn main():\n    println(1)\n','duplicate import alias'),
 (f'import "{FLAT}" as flat\nfn main():\n    println(1)\n','import alias requires a named namespace module'),
 (f'import "{FIRST}" as\nfn main():\n    println(1)\n','import alias requires a single identifier'),
 ('fn main():\n    let f = lambda[int,int](x: x+1)\n    if true:\n        let f = 42\n        println(f(1))\n',''),
 ('fn main():\n    let f = lambda[int,int](x: x+1)\n    for f in []int{1}:\n        println(f(1))\n',''),
]
def run(args,env=ENV):return subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-af-completion-') as tmp:
    src=Path(tmp)/'negative.tj'; binary=Path(tmp)/'program'
    for cc in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for source,expect in NEG:
            src.write_text(source); p=run([cc,'check',src]); diagnostic=(p.stdout+p.stderr).lower()
            assert p.returncode==1 and diagnostic and not any(x in diagnostic for x in (b'panic:',b'fatal error:',b'segmentation fault',b'addresssanitizer',b'traceback')),(cc,source,p.returncode,diagnostic)
            if expect: assert expect.lower().encode() in diagnostic,(cc,source,diagnostic)
        count=0
        for path,want in CASES.items():
            for profile in ('-O0','-O3','-Os'):
                p=run([cc,'build',path,profile,'-o',binary]); assert p.returncode==0,(cc,path,profile,p.stdout,p.stderr)
                for mode in ('full','generational'):
                    p=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1')); assert p.returncode==0 and p.stdout==want,(cc,path,profile,mode,p.returncode,p.stdout,p.stderr);count+=1
        print(f'{cc}: {len(NEG)} clean rejections, {count} profile/GC executions PASS',flush=True)
