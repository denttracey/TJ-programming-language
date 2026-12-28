#!/usr/bin/env python3
"""Verify indexed compiler AST, phase retirement, and parallel clone construction."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
def run(args, env=base):
    p=subprocess.run([str(x) for x in args],env=env,capture_output=True,text=True,timeout=240)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p
with tempfile.TemporaryDirectory(prefix='tj-indexed-epochs-') as td:
    d=Path(td); unit=d/'unit'; ll=d/'test.ll'; exe=d/'test'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_indexed_epoch_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    for gc in ('full','generational'):
        for kib in ('4','8','32'):
            env=dict(base,TJ_COMPILER_ARENAS='1',TJ_COMPILER_ARENA_KIB=kib,TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_PARALLEL_SWEEP='auto',TJ_GC_WORKERS='4',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='33554432')
            assert 'PASS' in run([unit],env).stdout
    print('Phase retirement and adaptive sweep: PASS (6 configurations)',flush=True)
    expected='10\n11\n22\n99\n98\n97\nPhase 6 call optimization: PASS'
    for compiler in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        compiler=str(Path(compiler).resolve()); reference=None
        for gc in ('full','generational'):
            for workers,clones,arenas,kib in [('1','0','0','8'),('4','1','0','8'),('4','1','1','4'),('4','1','1','32')]:
                env=dict(base,TJ_STRUCTURED_IR='1',TJ_CALL_SPECIALIZE='1',TJ_SCALAR_REPLACE='1',TJ_COMPILER_WORKERS=workers,TJ_COMPILER_PARALLEL_CLONES=clones,TJ_COMPILER_ARENAS=arenas,TJ_COMPILER_ARENA_KIB=kib,TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_EPOCH_TRACE='1',TJ_COMPILER_PARALLEL_SWEEP='auto',TJ_COMPILER_COMPACT_AST='1',TJ_COMPILER_WORKER_TRACE='1',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='262144')
                result=run([compiler,'emit-ir','examples/native_phase6_calls_test.tj','-o',ll],env)
                raw=ll.read_bytes();assert reference in (None,raw),'parallel clone IR mismatch';reference=raw
                if clones=='1': assert re.search(r'parallel clone proposals=[1-9]\d* workers=[2-9]\d*',result.stderr),result.stderr
                if arenas=='1': assert 'TJ compiler epoch:' in result.stderr,result.stderr
        run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
        for gc in ('full','generational'):
            assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1')).stdout.strip()==expected
        print(f'{compiler}: 8 deterministic clone emissions and 2 GC stress executions PASS',flush=True)
