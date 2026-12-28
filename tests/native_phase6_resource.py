#!/usr/bin/env python3
"""Balanced cross-block root reuse and compiler-only resource policy qualification."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
def run(args,env=base):
    r=subprocess.run([str(x) for x in args],env=env,capture_output=True,text=True,timeout=180)
    if r.returncode: raise RuntimeError(f'{args}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r
with tempfile.TemporaryDirectory(prefix='tj-phase6-resource-') as td:
    d=Path(td);unit=d/'resource';out=d/'roots.ll';exe=d/'roots'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_resource_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    for n in ('1','2','4'):
        r=run([unit],dict(base,TJ_COMPILER_ADAPTIVE_GC='1',TJ_GC_WORKERS=n,TJ_GC_PARALLEL_MIN_OBJECTS='1',TJ_GC_PAUSE_TRACE='1'))
        assert 'PASS' in r.stdout and f'workers={n}' in r.stdout,r.stdout
        assert re.search(r'TJ GC pause: kind=major ns=\d+ objects=\d+ workers='+n,r.stderr),r.stderr
        print(r.stdout.strip(),flush=True)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        ref=None
        for workers,policy in [('1','0'),('4','0'),('4','1')]:
            env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_ADAPTIVE_GC=policy,TJ_COMPILER_MEMORY_BUDGET_MB='768',TJ_GC_NURSERY_BYTES='1048576')
            run([compiler,'emit-ir','examples/native_phase6_cross_block_roots_test.tj','-O3','-o',out],env)
            raw=out.read_bytes();assert ref in (None,raw),(compiler,workers,policy,'IR mismatch');ref=raw
        text=ref.decode()
        def body(name):return re.search(r'define i64 @tj_fn_'+name+r'\([^\n]*\n(.*?)\n}',text,re.S)[1]
        assert '%sir.gc.roots = alloca [1 x ptr]' in body('branch'),body('branch')
        assert '%sir.gc.roots = alloca [2 x ptr]' in body('retained'),body('retained')
        assert body('branch').count('store ptr null, ptr %sir.root.')==2
        run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',out,exe,'-O3'])
        for gc in ('full','generational'):
            for stress in ('1','10'):
                assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1')).stdout.strip()=='32'
        print(f'{compiler}: cross-block root layout, retained roots, 3 deterministic emissions and 4 GC stress runs PASS',flush=True)
