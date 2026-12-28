#!/usr/bin/env python3
"""Compiler-only AST/type interning, allocation epochs, candidate scheduling and GC sweep."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}

def run(args, env=base):
    p=subprocess.run([str(x) for x in args],env=env,capture_output=True,text=True,timeout=240)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p

with tempfile.TemporaryDirectory(prefix='tj-compiler-epochs-') as td:
    d=Path(td); unit=d/'epoch'; src=d/'corpus.tj'; ir=d/'corpus.ll'; exe=d/'corpus'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_epoch_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    for gc in ('full','generational'):
        for arena in ('0','1'):
            for sweep in ('0','1'):
                env=dict(base,TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_GC_WORKERS='4',TJ_GC_PARALLEL_MIN_OBJECTS='1',TJ_GC_MODE=gc,TJ_COMPILER_ARENAS=arena,TJ_COMPILER_PARALLEL_SWEEP=sweep,TJ_GC_TRACE='1')
                result=run([unit],env)
                assert 'PASS' in result.stdout
                if sweep=='1':assert 'mark_workers=4 sweep_workers=4' in result.stderr,result.stderr
    print('Compiler allocation epoch and sweep/transition matrix: PASS (8 configurations)',flush=True)
    lines=['struct Item:','    payload: []int','fn lengthOf(items: []int) -> int:','    return len(items)','fn mapLength(items: map[string][]int) -> int:','    return len(items)']
    for i in range(24):
        lines += [f'fn leaf{i}(x: int) -> int:',f'    if x < 5:',f'        return x + {i}',f'    return x * 2 + {i}',f'fn caller{i}() -> int:',f'    return leaf{i}(3)',f'fn managed{i}(items: []int) -> int:',f'    return len(items) + {i}']
    lines += ['fn main():','    let data: []int = [1, 2, 3]','    let table: map[string][]int = {"k": data}','    var total = lengthOf(data) + mapLength(table)',*[f'    total += caller{i}()' for i in range(24)],'    println(total)']
    src.write_text('\n'.join(lines)+'\n');expected=4+sum(3+i for i in range(24))
    for compiler in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        compiler=str(Path(compiler).resolve())
        # Flattened source coordinates must preserve the exact diagnostic location.
        invalid=d/'invalid.tj';invalid.write_text('fn main():\n    let valid: int = 42\n    let invalid: int = "not an integer"\n')
        diagnostics=[]
        for compact in ('0','1'):
            result=subprocess.run([compiler,'check',str(invalid)],env=dict(base,TJ_COMPILER_COMPACT_AST=compact),capture_output=True,text=True,timeout=60)
            assert result.returncode!=0 and not result.stdout and "TJ:3:1: cannot initialize int variable 'invalid' with string" in result.stderr,result
            diagnostics.append(result.stderr)
        assert diagnostics[0]==diagnostics[1],diagnostics
        for profile in ('-O0','-O3','-Os'):
            reference=None
            configs=[('full','1','0','0','0','0'),('full','4','1','0','0','0'),('full','4','0','1','0','0'),('generational','4','0','0','1','0'),('generational','4','0','0','0','1'),('full','4','1','1','1','1'),('generational','4','1','1','1','1'),('generational','1','1','1','1','1')]
            for gc,workers,compact,arena,early,sweep in configs:
                env=dict(base,TJ_GC_MODE=gc,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_GC_NURSERY_BYTES='262144',TJ_COMPILER_COMPACT_AST=compact,TJ_COMPILER_ARENAS=arena,TJ_COMPILER_EARLY_PLAN=early,TJ_COMPILER_PARALLEL_SWEEP=sweep,TJ_COMPILER_WORKER_TRACE='1',TJ_GC_MIN_BYTES='262144',TJ_GC_WORKERS='2',TJ_GC_PARALLEL_MIN_OBJECTS='64')
                result=run([compiler,'emit-ir',src,profile,'-o',ir],env)
                raw=ir.read_bytes();assert reference in (None,raw),(compiler,profile,configs,'IR mismatch');reference=raw
                if profile=='-O3' and early=='1' and workers=='4':
                    assert re.search(r'compiler candidate workers=[2-8]',result.stderr),result.stderr
                    assert re.search(r'compiler managed candidate workers=[2-8]',result.stderr),result.stderr
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ir,exe,profile])
            for gc in ('full','generational'):
                assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1')).stdout.strip()==str(expected)
            print(f'{compiler} {profile}: 8 compiler configurations, deterministic IR and 2 native executions PASS',flush=True)
