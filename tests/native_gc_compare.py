#!/usr/bin/env python3
"""Alternating fixed-work GC comparison of two already built graph programs."""
import os
import re
import statistics
import subprocess
import sys
import time

if len(sys.argv) != 3:
    raise SystemExit('usage: native_gc_compare.py OLD_GRAPH NEW_GRAPH')
binaries = {'old': sys.argv[1], 'new': sys.argv[2]}
workers = os.getenv('TJ_GC_BENCH_WORKERS', '1 2 4 8 auto').split()
trials = int(os.getenv('TJ_GC_BENCH_TRIALS', '3'))
mutators = int(os.getenv('TJ_GC_BENCH_MUTATORS', '4'))
if trials < 1 or mutators < 1 or not workers or not all(w == 'auto' or (w.isdigit() and 1 <= int(w) <= 16) for w in workers):
    raise SystemExit('invalid benchmark settings')
base = {k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_DISABLE_TLAB','TJ_DISABLE_OWNERSHIP','TJ_PARALLEL_TRACE')}
phases = ('gc_collect','gc_index','gc_roots','gc_mark','gc_sweep')
results = {}
print(f'Fixed graph: 4096 retained entries; 6000 temporary entries; application workers={mutators}; trials={trials}; checksum=8386560',flush=True)
for w in workers:
    for trial in range(1,trials+1):
        # Alternate order to reduce temperature and scheduling bias. The
        # old revisions without auto can opt out of that comparison.
        revisions = ('new',) if w == 'auto' and os.getenv('TJ_GC_COMPARE_OLD_AUTO','1')=='0' else (('old','new') if trial % 2 else ('new','old'))
        for rev in revisions:
            env = dict(base, TJ_ENABLE_FIBERS='1', TJ_POOL_INITIAL_WORKERS=str(mutators),
                       TJ_REQUIRE_GC='1', TJ_GC_WORKERS=w, TJ_GC_PARALLEL_MIN_OBJECTS='4096',
                       TJ_GC_MIN_BYTES='262144', TJ_GC_STRESS_EVERY='1000', TJ_GC_ADAPTIVE='0',
                       TJ_GC_TRACE='1', TJ_RUNTIME_PROFILE='1')
            print(f'[RUN] {rev} gc_workers={w} trial={trial}',flush=True)
            start = time.monotonic()
            p = subprocess.run([binaries[rev]], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, timeout=180)
            elapsed = (time.monotonic()-start)*1000
            if p.returncode or 'PASS checksum=8386560' not in p.stdout:
                raise SystemExit(p.stdout[-12000:])
            stats = {k:(int(n),int(ns)/1e6) for k,n,ns in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)',p.stdout)}
            if not all(k in stats for k in phases) or not stats['gc_collect'][0]:
                raise SystemExit('missing GC phase timings')
            if w == 'auto':
                if 'TJ GC auto: workers=' not in p.stdout:
                    raise SystemExit('new runtime did not report automatic selection')
            elif int(w)>1 and f'TJ parallel GC: mark_workers={w} sweep_workers={w}' not in p.stdout:
                raise SystemExit('requested worker count not observed')
            values = [elapsed]+[stats[k][1] for k in phases]
            results.setdefault((rev,w),[]).append(values)
            print(f'[PASS] collections={stats["gc_collect"][0]} elapsed_ms={elapsed:.2f} '+ ' '.join(f'{k}_ms={stats[k][1]:.2f}' for k in phases),flush=True)
            for line in p.stdout.splitlines():
                if 'TJ GC reuse:' in line or 'TJ GC auto:' in line or 'TJ GC optimization:' in line: print(line,flush=True)
for w in workers:
    for rev in ('old','new'):
        runs=results.get((rev,w))
        if not runs: continue
        medians=[statistics.median(col) for col in zip(*runs)]
        print(f'MEDIAN {rev} gc_workers={w} '+ ' '.join(f'{k}={v:.2f}' for k,v in zip(('elapsed_ms','collect_ms','index_ms','roots_ms','mark_ms','sweep_ms'),medians)),flush=True)
    if ('old',w) in results and ('new',w) in results:
        old=statistics.median(r[0] for r in results['old',w]);new=statistics.median(r[0] for r in results['new',w])
        print(f'COMPARISON gc_workers={w} speedup={old/new:.3f}x',flush=True)
print('TJ fixed-work GC revision comparison: PASS')
