#!/usr/bin/env python3
"""Worker-order determinism, bounded admission, root reuse and native runtime checks."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
from compiler_test_role import is_selfhost
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
def run(args,env=base,timeout=180):
    r=subprocess.run([str(x) for x in args],env=env,capture_output=True,text=True,timeout=timeout)
    if r.returncode: raise RuntimeError(f'{args}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r
with tempfile.TemporaryDirectory(prefix='tj-parallel-') as td:
    d=Path(td);unit=d/'unit';src=d/'workers.tj';out=d/'workers.ll';exe=d/'workers'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_gc_parallel_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    count=0
    for gc in ('full','generational'):
        for readers in ('0','1'):
            for batch in ('0','1'):
                assert 'PASS (64 bytes)' in run([unit],dict(base,TJ_GC_MODE=gc,TJ_OBJECT_SHARED_READS=readers,TJ_GC_BATCH_ROOTS=batch)).stdout
                count+=1
    print(f'Compact header, root scan, and reader lock matrix: PASS ({count} configurations)',flush=True)
    for gc in ('full','generational'):
        for budget in ('128','768'):
            env=dict(base,TJ_GC_MODE=gc,TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB=budget)
            assert 'PASS (64 bytes)' in run([unit,'transition'],env).stdout
    print('Serial-to-parallel compiler heap transition/fallback: PASS (4 configurations)',flush=True)
    lines=['fn consume(s: string) -> int:', '    return len(s)', 'fn reuse() -> int:', '    let a = "first"', '    let x = consume(a)', '    let b = "second"', '    return x + consume(b)', 'fn retain() -> int:', '    let a = "first"', '    let b = "second"', '    return consume(a) + consume(b)']
    for i in range(20):
        lines += [f'fn f{i}(n: int) -> int:', f'    var answer = n + {i}', '    var j = 0', '    while j < 3:', '        answer += j', '        j += 1', '    return answer', f'fn text{i}() -> int:', '    let s = "shared text"', '    return consume(s)']
    lines += ['fn main():','    var result = reuse() + retain()',*[f'    result += f{i}({i}) + text{i}()' for i in range(20)],'    println(result)']
    expected=22+sum(2*i+3+11 for i in range(20));src.write_text('\n'.join(lines)+'\n')
    runs=0
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        selfhost = is_selfhost(compiler, base)
        for profile in ('-O0','-O3','-Os'):
            ref=None
            for gc,workers,budget in [('full','1','512'),('full','2','768'),('full','4','768'),('generational','4','768'),('generational','auto','512'),('full','8','128')]:
                env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_MEMORY_BUDGET_MB=budget,TJ_COMPILER_WORKER_TRACE='1',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='1048576')
                result=run([compiler,'emit-ir',src,profile,'-o',out],env)
                raw=out.read_bytes();assert ref in (None,raw),(compiler,profile,workers,gc,'nondeterministic IR');ref=raw
                if selfhost and budget=='128':assert re.search(r'(?:render|root) workers=1\b',result.stderr),result.stderr
                runs+=1
            if profile=='-O3':
                text=ref.decode();body=re.search(r'define i64 @tj_fn_reuse\([^\n]*\n(.*?)\n}',text,re.S)[1]
                assert '%sir.gc.roots = alloca [1 x ptr]' in body and 'store ptr null, ptr %sir.root.' in body,body
                body=re.search(r'define i64 @tj_fn_retain\([^\n]*\n(.*?)\n}',text,re.S)[1]
                assert '%sir.gc.roots = alloca [2 x ptr]' in body,body
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',out,exe,profile])
            for gc in ('full','generational'):
                assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1')).stdout.strip()==str(expected)
            print(f'{compiler} {profile}: 6 worker/collector settings, equivalent IR and 2 native executions PASS',flush=True)
    print(f'Deterministic compiler worker matrix: PASS ({runs} emissions)',flush=True)
