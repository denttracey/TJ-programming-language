#!/usr/bin/env python3
"""Cross-compiler positive and negative tests for A–F follow-up 2."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH']=str(ROOT)
CASES={
 'examples/af_compound_constraints_test.tj':b'TJ 42\n',
 'examples/af_nested_lambda_test.tj':b'42 52\n42\n',
 'examples/af_statement_lambda_test.tj':b'41 41 42 42\n42 36\nvoid block\n',
 'examples/af_unicode_iteration_test.tj':'4 148823\n2048\né\n'.encode(),
 'examples/namespaces/visibility.tj':b'42\n',
 'examples/af_exception_effect_test.tj':b'true true 21\ncaught\ncleanup\n',
 'examples/af_retry_policy_test.tj':b'retry policy: PASS\n',
}
NAMED='interface Named:\n    fn name(self) -> string\ninterface Scored:\n    fn score(self) -> int\n'
VIS='examples/namespaces/visibility_lib'
NEG=[
 (NAMED+'class Person implements Named:\n    fn name(self) -> string:\n        return "TJ"\nfn f[T: Named & Scored](x: T) -> T:\n    return x\nfn main():\n    let p=f[Person](Person())\n','does not satisfy interface constraint'),
 (NAMED+'fn f[T: Named & Named](x: T) -> T:\n    return x\nfn main():\n    println(1)\n',''),
 (NAMED+'fn f[T: Named & Missing](x: T) -> T:\n    return x\nfn main():\n    println(1)\n','constraint must name an interface'),
 (f'import "{VIS}" as v\nfn main():\n    println(v::secret())\n','private module symbol'),
 (f'import "{VIS}"\nfn main():\n    let x=visibility::Hidden{{value:1}}\n','private module symbol'),
 (f'import "{VIS}" as v\nfn main():\n    println(v::extract[int](1))\n','private module symbol'),
 ('fn main():\n    var count = 1\n    let f = lambda[int]():\n        count = 2\n        return count\n','cannot rebind a snapshot capture'),
 ('fn main():\n    let count = 1\n    let f = lambda[int]():\n        let count = 2\n        return count\n','shadows captured binding'),
 ('fn main():\n    let f = lambda[int,int]():\n        return 1\n',''),
]
def run(args,env=ENV):return subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-af-remaining-') as tmp:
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
