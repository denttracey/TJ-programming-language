#!/usr/bin/env python3
"""Packed edge snapshots, IR epochs and deterministic worker rendering."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1'
def run(args,env=base):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=300)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p
with tempfile.TemporaryDirectory(prefix='tj-ir-pipeline-') as td:
    d=Path(td);unit=d/'unit';ll=d/'fixture.ll';exe=d/'fixture';src=d/'test.tj'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_ir_region_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    for gc in ('full','generational'):
        for slab in ('4','8','32'):
            env=dict(base,TJ_COMPILER_IR_ARENAS='1',TJ_COMPILER_ARENA_KIB=slab,TJ_COMPILER_ARENA_LIMIT_MB='1',TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_GC_MODE=gc)
            assert 'PASS' in run([unit],env).stdout
    print('Packed edges and scoped IR arena lifetime: PASS (6 configurations)',flush=True)
    src.write_text('''fn main():
    let a: []int = [1, 4294967295, 3]
    let b = compilerPackedSeal(a)
    a[0] = 9
    println(compilerPackedGet(b, 0), compilerPackedGet(b, 1), compilerPackedLen(b))
''')
    if Path('tjc').exists():
        assert run(['./tjc','run',src]).stdout.strip()=='1 4294967295 3'
        print('Stage 0 VM packed-edge snapshot parity: PASS',flush=True)
    for comp in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        comp=str(Path(comp).resolve());ref=None
        for gc in ('full','generational'):
            for workers,arena,sealed,fibers in [('1','0','1','0'),('4','0','1','1'),('4','1','1','1'),('4','1','0','0')]:
                env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_IR_ARENAS=arena,TJ_COMPILER_SEAL_AST=sealed,TJ_ENABLE_FIBERS=fibers,TJ_COMPILER_ARENA_LIMIT_MB='1',TJ_COMPILER_EARLY_PLAN='1',TJ_COMPILER_PARALLEL_CLONES='1',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_COMPILER_IR_TRACE='1',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='262144')
                res=run([comp,'emit-ir','examples/native_phase6_calls_test.tj','-O3','-o',ll],env);raw=ll.read_bytes()
                assert ref in (None,raw),'IR pipeline changed output';ref=raw
                if re.search(r'IR wave plan ms=\d+ jobs=[2-9]\d* workers=[2-9]',res.stderr): assert 'TJ compiler IR worker ms=' in res.stderr,res.stderr
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()=='10\n11\n22\n99\n98\n97\nPhase 6 call optimization: PASS'
        print(f'{comp}: 8 deterministic IR pipeline emissions and 2 GC stress runs PASS',flush=True)
        run([comp,'emit-ir',src,'-O0','-o',ll]);run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
        assert run([exe],dict(base,TJ_GC_STRESS_EVERY='1')).stdout.strip()=='1 4294967295 3'
        print(f'{comp}: packed snapshot native execution PASS',flush=True)
