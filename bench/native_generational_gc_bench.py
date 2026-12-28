#!/usr/bin/env python3
"""Alternating collector comparisons; checksum, allocation and collection counts must match."""
import os, statistics, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_RUNTIME_PROFILE','TJ_DISABLE_TLAB')}
base.update(TJ_REQUIRE_GC='1',TJ_GC_PROMOTION_AGE='2',TJ_GC_MAJOR_INTERVAL='8',TJ_GC_PARALLEL_MIN_OBJECTS='1')
expected=sum((r*661)%24000+r for r in range(36))
with tempfile.TemporaryDirectory() as work:
    binary=str(Path(work)/'bench')
    subprocess.run([os.getenv('CC','clang'),'-O2','-pthread','bench/native_generational_gc.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',binary],check=True,timeout=180)
    for workers in ('1','4'):
        results={mode:[] for mode in ('full','generational')}
        for trial in range(5):
            for mode in ('full','generational') if trial%2==0 else ('generational','full'):
                r=subprocess.run([binary],env=dict(base,TJ_GC_MODE=mode,TJ_GC_WORKERS=workers),check=True,text=True,capture_output=True,timeout=120)
                data={k:int(v) for k,v in (p.split('=') for p in r.stdout.strip().split())}
                assert data['checksum']==expected and data['collections']==36,data
                assert data['minor']+data['major']==36,data
                if mode=='generational':assert data['minor']>0 and data['major']>0 and data['minor_swept']>0 and data['major_swept']>0,data
                results[mode].append(data)
        allocations={v['allocations'] for series in results.values() for v in series};assert len(allocations)==1,allocations
        for mode,series in results.items():
            print(f'workers={workers} mode={mode} checksum={expected} allocations={next(iter(allocations))} collections=36 minor={series[0]["minor"]} major={series[0]["major"]} minor_swept={series[0]["minor_swept"]} major_swept={series[0]["major_swept"]} '+' '.join(f'{key}={statistics.median(row[key] for row in series)/1e6:.3f}ms' for key in ('elapsed_ns','collect_ns','p50_ns','p95_ns','max_ns')),flush=True)
    print('Generational GC equivalent-work benchmark: PASS')
