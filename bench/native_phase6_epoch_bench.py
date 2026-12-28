#!/usr/bin/env python3
"""Ablate compiler-only storage/planning/sweep options on identical work."""
import argparse, hashlib, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('compiler',type=Path);p.add_argument('--trials',type=int,default=5);p.add_argument('--groups',type=int,default=40);p.add_argument('--workers',default='4');p.add_argument('--gc-workers',default='4');p.add_argument('--stable',type=int,default=96000);p.add_argument('--budget-mb',type=int,default=1024);a=p.parse_args();assert a.trials>0 and a.groups>=8 and a.stable>0
compiler=a.compiler.resolve(strict=True);os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
flags=('TJ_COMPILER_COMPACT_AST','TJ_COMPILER_ARENAS','TJ_COMPILER_EARLY_PLAN','TJ_COMPILER_PARALLEL_SWEEP')
configs={'reference':(0,0,0,0),'compact':(1,0,0,0),'arena':(0,1,0,0),'planning':(0,0,1,0),'sweep':(0,0,0,1),'combined':(1,1,1,1)}
configs.update({'arena32':(0,1,0,0),'phase-retire':(0,1,0,0),'clone-workers':(0,0,0,0),'sweep-auto':(0,0,0,'auto'),'indexed-combined':(1,1,1,'auto')})
extras={'arena32':{'TJ_COMPILER_ARENA_KIB':'32'},'phase-retire':{'TJ_COMPILER_EPOCH_COLLECT':'1'},'clone-workers':{'TJ_COMPILER_PARALLEL_CLONES':'1'},'indexed-combined':{'TJ_COMPILER_EPOCH_COLLECT':'1','TJ_COMPILER_PARALLEL_CLONES':'1'}}
def run(args,env=base):return subprocess.run([str(x) for x in args],env=env,check=True,text=True,capture_output=True,timeout=900)
def med(rows,key):return statistics.median(r[key] for r in rows)
def rotated(keys,i):return keys[i%len(keys):]+keys[:i%len(keys)]
with tempfile.TemporaryDirectory(prefix='tj-epoch-bench-') as td:
    d=Path(td);src=d/'corpus.tj';ll=d/'corpus.ll';exe=d/'corpus';gc_exe=d/'gc'
    lines=[]
    for i in range(a.groups):
        lines += [f'fn leaf{i}(x: int) -> int:','    if x < 5:',f'        return x + {i}',f'    return x * 2 + {i}',f'fn caller{i}() -> int:',f'    return leaf{i}(3)',f'fn managed{i}(values: []int) -> int:',f'    return len(values) + {i}']
    lines+=['fn main():','    let values: []int = [1, 2, 3]','    var total = 0',*[f'    total += caller{i}() + managed{i}(values)' for i in range(a.groups)],'    println(total)'];src.write_text('\n'.join(lines)+'\n');expected=sum(6+2*i for i in range(a.groups));digest=None
    def emit(name):
        global digest
        env=dict(base,TJ_COMPILER_WORKERS=a.workers,TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mb),TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_GC_WORKERS=a.gc_workers,TJ_COMPILER_WORKER_TRACE='1',**dict(zip(flags,map(str,configs[name]))))
        env.update(extras.get(name,{}))
        wrapper=['/usr/bin/time','-v' if sys.platform.startswith('linux') else '-l'];start=time.perf_counter_ns();r=run([*wrapper,compiler,'emit-ir',src,'-O3','-o',ll],env);ms=(time.perf_counter_ns()-start)/1e6
        h=hashlib.sha256(ll.read_bytes()).hexdigest();assert digest in (None,h),(name,'IR mismatch');digest=h
        rss=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)' if sys.platform.startswith('linux') else r'(\d+)\s+maximum resident set size',r.stderr)
        return {'ms':ms,'rss':int(rss[1])/(1024 if sys.platform=='darwin' else 1),'workers':re.findall(r'render workers=(\d+)',r.stderr)[-1]}
    keys=list(configs);rows={k:[] for k in keys}
    for k in keys:emit(k)
    for i in range(a.trials):
        for k in rotated(keys,i):rows[k].append(emit(k))
    for k in keys:print(f'compiler mode={k} ms={med(rows[k],"ms"):.3f} rss_kib={med(rows[k],"rss"):.0f} workers={rows[k][-1]["workers"]}',flush=True)
    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3']);assert run([exe],dict(base,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1')).stdout.strip()==str(expected)
    print(f'Compiler equivalent work: PASS checksum={expected} hash={digest}',flush=True)
    run([os.getenv('CC','clang'),'-O2','-pthread',f'-DSTABLE={a.stable}','bench/native_gc_tuning.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',gc_exe])
    for workload in ('retained','mixed','transient'):
        keys=['reference','sweep','arena','combined','arena32','sweep-auto'];rows={k:[] for k in keys}
        def trial(k):
            env=dict(base,TJ_BENCH_COMPILER_FRONTEND='1',TJ_COMPILER_ADAPTIVE_GC='1',TJ_GC_MODE='generational',TJ_GC_NURSERY_ADAPTIVE='0',TJ_GC_WORKERS=a.gc_workers,TJ_GC_PARALLEL_MIN_OBJECTS='1',TJ_COMPILER_ARENAS=str(configs[k][1]),TJ_COMPILER_PARALLEL_SWEEP=str(configs[k][3]))
            env.update(extras.get(k,{}))
            return {k:int(v) for k,v in (part.split('=') for part in run([gc_exe,workload],env).stdout.split())}
        for k in keys:trial(k)
        for i in range(a.trials):
            for k in rotated(keys,i):rows[k].append(trial(k))
        for metric in ('checksum','requests','requested_bytes','collections','major','minor'):assert len({r[metric] for vals in rows.values() for r in vals})==1,(workload,metric)
        for k in keys:print(f'GC workload={workload} mode={k} major_p95_ms={med(rows[k],"major_p95_ns")/1e6:.3f} collect_ms={med(rows[k],"collect_ns")/1e6:.3f} rss_kib={med(rows[k],"rss_kib"):.0f}',flush=True)
    print('Compiler epoch benchmark: PASS',flush=True)
