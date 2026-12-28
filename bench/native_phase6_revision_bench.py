#!/usr/bin/env python3
"""Compare old and new native compilers plus runtime on fixed work, alternating order.
Requires two source trees with bootstrapped compiler paths. No timing assertion.
"""
import argparse, hashlib, os, platform, re, statistics, subprocess, tempfile, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('old_compiler',type=Path);p.add_argument('new_compiler',type=Path)
p.add_argument('--old-source',type=Path,required=True);p.add_argument('--trials',type=int,default=3)
p.add_argument('--groups',type=int,default=40);p.add_argument('--workers',nargs='+',default=['1','4']);p.add_argument('--gc-workers',nargs='+',default=['1','4']);p.add_argument('--budget-mb',type=int,default=768)
p.add_argument("--new-major-index",choices=["0","1","auto"],default="1")
a=p.parse_args();assert a.trials>0 and a.groups>=2
new=Path(__file__).resolve().parents[1];old=a.old_source.resolve(strict=True)
compilers={'old':a.old_compiler.resolve(strict=True),'new':a.new_compiler.resolve(strict=True)}
roots={'old':old,'new':new};base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
cc=os.getenv('CC','clang')
def run(args,env=base,cwd=new):return subprocess.run([str(x) for x in args],cwd=cwd,env=env,check=True,capture_output=True,text=True,timeout=900)
def median(xs):return statistics.median(xs)
def orders(i):return ('old','new') if i%2==0 else ('new','old')
with tempfile.TemporaryDirectory(prefix='tj-revision-') as td:
    d=Path(td);src=d/'corpus.tj';lines=[]
    for i in range(a.groups):
        lines += [f'fn leaf{i}(x: int) -> int:',f'    return x * 3 + {i}',f'fn branch{i}(x: int) -> int:',f'    if x < 5:',f'        return leaf{i}(x)',f'    return leaf{i}(x + 1)',f'fn text{i}() -> int:',f'    let s = "literal {i}"','    return len(s)',f'fn loop{i}(x: int) -> int:','    var n = x','    var j = 0','    while j < 8:',f'        n += leaf{i}(j)','        j += 1','    return n']
    lines += ['fn main():','    var sum = 0',*[f'    sum += branch{i}({i%9}) + text{i}() + loop{i}({i})' for i in range(a.groups)],'    println(sum)'];src.write_text('\n'.join(lines)+'\n')
    expected=sum(3*(i%9+(i%9>=5))+i+len(f'literal {i}')+i+84+8*i for i in range(a.groups))
    hashes={}
    def emit(rev,workers):
        ll=d/(rev+'.ll');env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mb),TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_COMPILER_WORKER_TRACE='1')
        system=platform.system();wrapper=['/usr/bin/time','-v' if system=='Linux' else '-l'] if system in ('Linux','Darwin') else []
        start=time.perf_counter_ns();r=run([*wrapper,compilers[rev],'emit-ir',src,'-O3','-o',ll],env,roots[rev]);elapsed=time.perf_counter_ns()-start
        h=hashlib.sha256(ll.read_bytes()).hexdigest();assert hashes.get(rev,h)==h,(rev,workers,'worker-dependent IR');hashes[rev]=h
        effective=re.findall(r'(?:render|root) workers=(\d+)',r.stderr);waves=re.findall(r'wave workers=(\d+)',r.stderr)
        rss=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)' if system=='Linux' else r'(\d+)\s+maximum resident set size',r.stderr)
        return (elapsed/1e6,int(rss[1])/(1024 if system=='Darwin' else 1) if rss else None,effective[-1] if effective else 'unknown',waves[-1] if waves else effective[-1] if effective else 'unknown')
    for workers in a.workers:
        rows={k:[] for k in compilers}
        for rev in compilers:emit(rev,workers)
        for i in range(a.trials):
            for rev in orders(i):rows[rev].append(emit(rev,workers))
        print(f'compiler requested_workers={workers} trials={a.trials} '+' '.join(f'{rev}_ms={median([r[0] for r in rows[rev]]):.3f} {rev}_rss_kib={median([r[1] for r in rows[rev] if r[1] is not None]) if any(r[1] is not None for r in rows[rev]) else "unavailable"} {rev}_effective={rows[rev][-1][2]} {rev}_final={rows[rev][-1][3]}' for rev in compilers),flush=True)
    for rev in compilers:
        ll=d/(rev+'.ll');exe=d/(rev+'-app');run(['sh',roots[rev]/'dist/scripts/link-native.sh',roots[rev]/'runtime/tj_runtime.c',ll,exe,'-O3'],cwd=roots[rev]);assert run([exe],dict(base,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='5')).stdout.strip()==str(expected)
    print(f'Compiler equivalent work: PASS checksum={expected} hashes={hashes}',flush=True)
    gc={}
    for rev in roots:
        exe=d/(rev+'-gc');gc[rev]=exe
        run([cc,'-O2','-pthread',roots[rev]/'bench/native_gc_tuning.c',*(['-ldl','-lm'] if os.uname().sysname=='Linux' else []),'-o',exe])
    for workload in ('retained','mixed','transient'):
        for workers in a.gc_workers:
            rows={k:[] for k in gc};env=dict(base,TJ_GC_MODE='generational',TJ_GC_MAJOR_INDEX_EXACT='1',TJ_GC_WORKERS=workers,TJ_GC_PARALLEL_MIN_OBJECTS='1',TJ_GC_NURSERY_ADAPTIVE='0',TJ_GC_MAJOR_INTERVAL='8')
            def trial(rev):return {k:int(v) for k,v in (part.split('=') for part in run([gc[rev],workload],dict(env,TJ_GC_MAJOR_INDEX_EXACT=a.new_major_index if rev=="new" else "1")).stdout.split())}
            for rev in gc:trial(rev)
            for i in range(a.trials):
                for rev in orders(i):rows[rev].append(trial(rev))
            for k in ('checksum','requests','requested_bytes','collections','major','minor'):
                assert len({r[k] for xs in rows.values() for r in xs})==1,(workload,k,rows)
            print(f'GC workload={workload} workers={workers} '+ ' '.join(f'{rev}_{k[:-3]}_ms={median([r[k] for r in rows[rev]])/1e6:.3f}' for k in ('major_p95_ns','major_max_ns','collect_ns') for rev in gc),flush=True)
    print('Revision equivalent-work benchmark: PASS',flush=True)
