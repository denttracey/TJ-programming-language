#!/usr/bin/env python3
"""Compact frontend and line-pipeline ablations, native output and diagnostics."""
import os, pathlib, subprocess, sys, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1')
FIXTURES=['examples/architecture_v_generics_test.tj','examples/architecture_iii_generics_test.tj','examples/af_nested_statement_test.tj','examples/native_escape_summary_test.tj','examples/native_parallel_test.tj']
def run(args,env=BASE,ok=True):
    r=subprocess.run([str(a) for a in args],env=env,capture_output=True,timeout=300)
    if ok and r.returncode: raise RuntimeError((args,r.returncode,r.stdout,r.stderr))
    return r
with tempfile.TemporaryDirectory(prefix='tj-v-') as td:
    d=pathlib.Path(td); ll=d/'program.ll'; exe=d/'program'; bad=d/'bad.tj'
    bad.write_text('fn main():\n    let x:int="bad"\n')
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        c=pathlib.Path(c).resolve()
        for src in FIXTURES:
            for profile in ('-O0','-O3'):
                ref=None
                for packed,line,fast in [('0','0','0'),('0','1','1'),('1','1','1')]:
                    env=dict(BASE,TJ_COMPILER_PACKED_TOKENS=packed,TJ_COMPILER_LINE_PIPELINE=line,TJ_COMPILER_ERROR_FASTPATH=fast)
                    run([c,'emit-ir',src,profile,'-o',ll],env)
                    ir=ll.read_bytes(); assert ref is None or ref==ir,(c,src,profile,packed,line);ref=ir
        run([c,'build',FIXTURES[0],'-O3','-o',exe],dict(BASE,TJ_COMPILER_PACKED_TOKENS='1'))
        for gc in ('full','generational'):
            assert run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()==b'42 9 yes ok'
        for packed in ('0','1'):
            r=run([c,'check',bad],dict(BASE,TJ_COMPILER_PACKED_TOKENS=packed),False)
            assert r.returncode==1 and r.stderr,(c,r)
        print(f'{c}: 20 IR ablation comparisons, 2 GC runs, 2 clean rejections PASS',flush=True)
print('Architecture V qualification: PASS')
