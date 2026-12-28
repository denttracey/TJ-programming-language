#!/usr/bin/env python3
"""Paired opt-in root compaction benchmark, identical runtime and LLVM flags."""
import os, pathlib, re, statistics, subprocess, sys, tempfile, time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
compilers=sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']
trials=int(os.getenv('TJ_ROOT_BENCH_TRIALS','5'))
assert trials>0
with tempfile.TemporaryDirectory() as tmp:
    for compiler in compilers:
        exes={}
        for mode in ('0','1'):
            ir=pathlib.Path(tmp)/f'graph{mode}.ll'; exe=pathlib.Path(tmp)/f'graph{mode}'
            subprocess.run([compiler,'emit-ir','examples/native_gc_parallel_test.tj','-o',str(ir)],env=dict(base,TJ_PRECISE_ROOTS=mode),check=True,timeout=180)
            slots=list(map(int,re.findall(r'call void @tj_gc_enter\(ptr %tj.gc.frame, ptr %tj.gc.roots, i64 (\d+)\)',ir.read_text())))
            print(f'{compiler} precise_roots={mode} total_static_slots={sum(slots)} frames={len(slots)}',flush=True)
            subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(ir),str(exe),'-O3'],env=base,check=True,timeout=180)
            exes[mode]=exe
        for workers in ('1','4'):
            samples={k:[] for k in exes}
            env=dict(base,TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS='4',TJ_GC_WORKERS=workers,TJ_GC_PARALLEL_MIN_OBJECTS='4096',TJ_GC_MIN_BYTES='262144',TJ_GC_STRESS_EVERY='1000',TJ_GC_ADAPTIVE='0',TJ_REQUIRE_GC='1',TJ_RUNTIME_PROFILE='1')
            for i in range(trials):
                for mode in (('0','1') if i%2==0 else ('1','0')):
                    start=time.monotonic(); p=subprocess.run([str(exes[mode])],env=env,capture_output=True,text=True,timeout=60,check=True); elapsed=(time.monotonic()-start)*1000
                    assert 'PASS checksum=8386560' in p.stdout,p.stdout
                    stats={k:(int(c),int(n)/1e6) for k,c,n in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)',p.stderr)}
                    assert stats['gc_collect'][0]>0,p.stderr
                    row=[elapsed,stats['gc_collect'][1],stats['gc_roots'][1],stats['gc_mark'][1],stats['gc_collect'][0]]
                    samples[mode].append(row)
                    print(f'{compiler} workers={workers} mode={mode} trial={i+1} '+ ' '.join(f'{k}={v:.3f}' for k,v in zip(('elapsed_ms','collect_ms','roots_ms','mark_ms','collections'),row)),flush=True)
            for mode,rows in samples.items():
                print(f'MEDIAN {compiler} workers={workers} mode={mode} '+ ' '.join(f'{k}={statistics.median(v):.3f}' for k,v in zip(('elapsed_ms','collect_ms','roots_ms','mark_ms','collections'),zip(*rows))),flush=True)
print('Root compaction paired graph benchmark: PASS')
