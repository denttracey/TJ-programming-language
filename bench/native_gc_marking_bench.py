#!/usr/bin/env python3
"""Alternating feature-ablation graph and transient-index benchmarks."""
import os,re,statistics,subprocess,sys,time
if len(sys.argv) not in (3,4):raise SystemExit('usage: native_gc_marking_bench.py GRAPH TRANSIENT [OLD_TRANSIENT]')
graph,transient=sys.argv[1:3]
old=sys.argv[3] if len(sys.argv)==4 else None
trials=int(os.getenv('TJ_GC_BENCH_TRIALS','3'))
if trials<1:raise SystemExit('invalid trial count')
base={k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_DISABLE_TLAB','TJ_DISABLE_OWNERSHIP','TJ_PARALLEL_TRACE')}
base.update(TJ_REQUIRE_GC='1',TJ_RUNTIME_PROFILE='1',TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS='4',TJ_GC_MIN_BYTES='262144',TJ_GC_STRESS_EVERY='1000',TJ_GC_WORKERS='4',TJ_GC_PARALLEL_MIN_OBJECTS='4096')
phases=('gc_collect','gc_index','gc_mark','gc_sweep')

def bench(title,modes,checksum):
    results={name:[] for name,_,_ in modes}
    print(title,flush=True)
    for i in range(trials):
        for name,binary,flags in (modes if i%2==0 else modes[::-1]):
            env=dict(base);env.update(flags)
            start=time.monotonic();p=subprocess.run([binary],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=180)
            elapsed=(time.monotonic()-start)*1000
            assert p.returncode==0 and f'PASS checksum={checksum}' in p.stdout,p.stdout[-12000:]
            stats={k:(int(n),int(ns)/1e6) for k,n,ns in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)',p.stdout)}
            assert all(k in stats for k in phases) and stats['gc_collect'][0]>0,p.stdout[-2000:]
            if title.startswith('Transient'):
                assert stats['gc_collect'][0]==96,p.stdout[-2000:]
                elapsed=float(re.search(r'elapsed_ms=(\d+\.\d+)',p.stdout)[1])
            results[name].append([elapsed]+[stats[k][1] for k in phases]);print(f'[PASS] {name} trial={i+1} collections={stats["gc_collect"][0]} elapsed_ms={elapsed:.2f} '+' '.join(f'{k}_ms={stats[k][1]:.2f}' for k in phases),flush=True)
            for line in p.stdout.splitlines():
                if 'TJ GC optimization:' in line:print(line,flush=True)
    for name,rows in results.items():
        m=[statistics.median(col) for col in zip(*rows)];print('MEDIAN '+name+' '+' '.join(f'{k}={v:.3f}' for k,v in zip(('elapsed_ms',)+phases,m)),flush=True)

bench('Graph: fixed live/temporary graph, four application and four collector workers',[
    ('optimized',graph,{}),('shared_queue',graph,{'TJ_GC_LOCAL_MARK':'0'}),
    ('conservative',graph,{'TJ_GC_PRECISE':'0'}),('unbatched',graph,{'TJ_GC_BATCH_REFS':'0'}),
    ('all_marker_features_off',graph,{'TJ_GC_LOCAL_MARK':'0','TJ_GC_PRECISE':'0','TJ_GC_BATCH_REFS':'0'})],8386560)
bench('Graph: timing-guided versus heuristic automatic GC selection',[
    ('timing_auto',graph,{'TJ_GC_WORKERS':'auto'}),('heuristic_auto',graph,{'TJ_GC_WORKERS':'auto','TJ_GC_TUNE':'0'})],8386560)
flags={'TJ_GC_WORKERS':'1','TJ_GC_STRESS_EVERY':'1'}
modes=[('adaptive_index',transient,flags),('merge_only',transient,dict(flags,TJ_GC_ADAPTIVE_INDEX='0'))]
if old:modes.insert(0,('previous_runtime',old,flags))
bench('Transient: 96 rounds of 16,384 short-lived objects, one retained anchor',modes,1236949794816)
print('TJ GC marking and transient benchmark: PASS')
