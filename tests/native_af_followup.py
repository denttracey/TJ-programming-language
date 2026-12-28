#!/usr/bin/env python3
"""A-F focused regressions: exact stdout, clean negatives, profiles and GC."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH'] = str(ROOT)
CASES = {
 'examples/af_language_followup_test.tj': b'42 42 2.5\n42 42\ncleanup\n42\ncleanup\nbad\n42\nnone\n4 a\n2 b\n9 c\n4\n',
 'examples/af_protocol_validation_test.tj': b'typed discovery validation: PASS\n',
}
NEG = [
 ('fn get() -> Result[int,string]:\n    return Result[int,string].Ok(1)\nfn bad() -> Result[string,int]:\n    let n = get()?\n    return Result[string,int].Ok(toString(n))\n', 'matching error types'),
 ('fn get() -> Option[int]:\n    return Option[int].Some(1)\nfn bad() -> Result[int,string]:\n    let n = get()?\n    return Result[int,string].Ok(n)\n', 'matching Result or Option kinds'),
 ('fn main():\n    let f = lambda[int,int](x: x+1)\n    println(f("x"))\n',''),
 ('fn main():\n    let f = lambda[int,int](x: x+1)\n    println(f())\n',''),
 ('fn main():\n    for k in 42:\n        println(k)\n','iteration requires'),
 ('fn main():\n    for k in {"a":1}:\n        k = "b"\n',''),
]
def run(args,env=ENV): return subprocess.run([str(a) for a in args],env=env,capture_output=True,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-af-') as tmp:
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
                    p=run([binary],dict(ENV,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'));assert p.returncode==0 and p.stdout==want,(cc,path,profile,mode,p.returncode,p.stdout,p.stderr);count+=1
        print(f'{cc}: {len(NEG)} clean rejections, {count} profile/GC executions PASS',flush=True)
