#!/usr/bin/env python3
"""Warm up, alternate identical work, report RSS/throughput and major/minor latency.
No speedup is asserted. Explicit collector cycles are held constant; actual
native task workloads below use identical allocation work but natural GC triggers.
"""
import os,re,statistics,subprocess,sys,tempfile,time,platform
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
trials=int(os.getenv('TJ_GC_BENCH_TRIALS','5'));assert trials>=1
modes={'full':{'TJ_GC_MODE':'full'},'gen-reference':{'TJ_GC_MODE':'generational','TJ_GC_MAJOR_INDEX_EXACT':'0'},'gen-tuned':{'TJ_GC_MODE':'generational','TJ_GC_MAJOR_INDEX_EXACT':'1'}}
workers=os.getenv('TJ_GC_BENCH_WORKERS','1 4 auto').split()
workloads=os.getenv('TJ_GC_BENCH_WORKLOADS','retained mixed transient').split()
assert all(w in ('1','4','auto') for w in workers) and all(w in ('retained','mixed','transient') for w in workloads)
def run(args,env=base):return subprocess.run([str(a) for a in args],env=env,check=True,capture_output=True,text=True,timeout=180)
def median(rows,key):return statistics.median(row[key] for row in rows)
with tempfile.TemporaryDirectory() as tmp:
    work=Path(tmp);exe=work/'collector'
    run([os.getenv('CC','clang'),'-O2','-pthread','bench/native_gc_tuning.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',exe])
    for workload in workloads:
        expected=sum((0 if workload=='transient' else (r*661)%24000+(r//12*12 if workload=='mixed' else 0))+r for r in range(120))
        for worker in workers:
            samples={m:[] for m in modes}
            def trial(mode):
                env=dict(base,**modes[mode],TJ_GC_WORKERS=worker,TJ_GC_MAJOR_INTERVAL='8',TJ_GC_PROMOTION_AGE='2',TJ_GC_NURSERY_ADAPTIVE='0',TJ_GC_PARALLEL_MIN_OBJECTS='1' if worker!='auto' else '16384')
                mac=platform.system()=='Darwin'
                cmd=['/usr/bin/time','-l',exe,workload] if mac else ['/usr/bin/time','-f','TJ benchmark RSS=%M',exe,workload]
                r=run(cmd,env);d={k:int(v) for k,v in (part.split('=') for part in r.stdout.split())}
                rss=re.search(r'(\d+)\s+maximum resident set size' if mac else r'TJ benchmark RSS=(\d+)',r.stderr);assert rss,r.stderr
                d['rss_kib']=int(rss[1])/(1024 if mac else 1)
                assert d['checksum']==expected and d['collections']==120 and d['minor']+d['major']==120 and d['serial']+d['parallel']==120,d
                assert d['requests']>0 and d['requested_bytes']>0 and d['rss_kib']>0 and d['header_bytes']<=80,d
                return d
            for mode in modes:trial(mode)
            for i in range(trials):
                for mode in (modes if i%2==0 else reversed(modes)):
                    samples[mode].append(trial(mode))
            for key in ('requests','requested_bytes','checksum'):
                assert len({row[key] for rows in samples.values() for row in rows})==1,(key,samples)
            for mode,rows in samples.items():
                metrics=' '.join(f'{key[:-3]}_ms={median(rows,key)/1e6:.3f}' for key in ('elapsed_ns','collect_ns','p50_ns','p95_ns','p99_ns','max_ns','major_p95_ns','major_max_ns','minor_p95_ns'))
                print(f'collector workload={workload} workers={worker} mode={mode} trials={trials} checksum={expected} requests={rows[0]["requests"]} bytes={rows[0]["requested_bytes"]} header={rows[0]["header_bytes"]} rss_kib={median(rows,"rss_kib"):.0f} allocations_per_sec={median([dict(rate=r["requests"]*1e9/r["elapsed_ns"]) for r in rows],"rate"):.0f} minor={median(rows,"minor"):.0f} major={median(rows,"major"):.0f} serial={median(rows,"serial"):.0f} parallel={median(rows,"parallel"):.0f} refresh={median(rows,"refresh"):.0f} {metrics}',flush=True)
    # Application-level comparison includes eight suspended live task graphs.
    # RSS comes from the OS time utility; wait/collection time from runtime counters.
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        exe=work/'tasks';run([compiler,'build','examples/native_gc_parallel_test.tj','-O3','-o',exe])
        app_modes={'full':{'TJ_GC_MODE':'full'},'gen-fixed':{'TJ_GC_MODE':'generational','TJ_GC_NURSERY_ADAPTIVE':'0'},'gen-adaptive':{'TJ_GC_MODE':'generational','TJ_GC_NURSERY_ADAPTIVE':'1'}}
        for mutators in ('1','4'):
            rows={m:[] for m in app_modes}
            def app_trial(mode):
                env=dict(base,**app_modes[mode],TJ_GC_MIN_BYTES='262144',TJ_GC_NURSERY_BYTES='262144',TJ_GC_WORKERS='auto',TJ_GC_MAJOR_INTERVAL='8',TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS=mutators,TJ_RUNTIME_PROFILE='1',TJ_REQUIRE_GC='1')
                mac=platform.system()=='Darwin';cmd=['/usr/bin/time','-l',exe] if mac else ['/usr/bin/time','-f','TJ benchmark RSS=%M',exe]
                start=time.perf_counter_ns();r=run(cmd,env);elapsed=time.perf_counter_ns()-start
                assert r.stdout.strip().endswith('PASS checksum=8386560'),r.stdout+r.stderr
                counts=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',r.stderr);assert counts,r.stderr
                stats={k:(int(c),int(ns)) for k,c,ns in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)',r.stderr)}
                rss=re.search(r'(\d+)\s+maximum resident set size' if mac else r'TJ benchmark RSS=(\d+)',r.stderr);assert rss and stats['gc_collect'][0]>0,r.stderr
                return dict(elapsed_ns=elapsed,requests=int(counts[1]),requested_bytes=int(counts[2]),rss_kib=int(rss[1])/(1024 if mac else 1),collections=stats['gc_collect'][0],collect_ns=stats['gc_collect'][1],wait_ns=stats['gc_barrier_wait'][1])
            for m in app_modes:app_trial(m)
            for i in range(trials):
                for m in app_modes if i%2==0 else reversed(app_modes):rows[m].append(app_trial(m))
            for key in ('requests','requested_bytes'):
                assert len({row[key] for series in rows.values() for row in series})==1,(compiler,mutators,key,rows)
            for m,series in rows.items():
                print(f'app compiler={compiler} tasks=8 mutators={mutators} mode={m} trials={trials} checksum=8386560 requests={series[0]["requests"]} bytes={series[0]["requested_bytes"]} rss_kib={median(series,"rss_kib"):.0f} collections={median(series,"collections"):.0f} elapsed_ms={median(series,"elapsed_ns")/1e6:.3f} gc_ms={median(series,"collect_ns")/1e6:.3f} rendezvous_wait_ms={median(series,"wait_ns")/1e6:.3f} allocations_per_sec={median([dict(rate=r["requests"]*1e9/r["elapsed_ns"]) for r in series],"rate"):.0f}',flush=True)
print('GC throughput/latency/RSS equivalent-work benchmark: PASS')
