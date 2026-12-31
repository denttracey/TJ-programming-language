#!/usr/bin/env python3
"""Differential reference/full versus generational GC, including old mutation."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
base = {k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_DISABLE_TLAB','TJ_DISABLE_OWNERSHIP','TJ_ENABLE_FIBERS','TJ_POOL_INITIAL_WORKERS','TJ_RUNTIME_PROFILE')}
base.update(TJ_REQUIRE_GC='1', TJ_RUNTIME_PROFILE='1', TJ_GC_PARALLEL_MIN_OBJECTS='1', TJ_GC_NURSERY_BYTES='4096', TJ_GC_MAJOR_INTERVAL='4')
compilers = sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']
with tempfile.TemporaryDirectory() as work:
    unit = str(Path(work)/'unit')
    subprocess.run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_gc_generational_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit],check=True,timeout=180)
    for mode in ('legacy','parallel'):
        for age in ('1','2','4'):
            for elide in ('0','1'):
                for tlab in ('0','1'):
                    for compact in ('0','1'):
                        env=dict(base,TJ_GC_MODE='generational',TJ_GC_PROMOTION_AGE=age,TJ_GC_BARRIER_ELIDE=elide,TJ_GC_WORKERS='4',TJ_GC_MAJOR_INTERVAL='64',TJ_DISABLE_TLAB=tlab,TJ_COMPACT_VALUES=compact)
                        r=subprocess.run([unit,mode],env=env,text=True,capture_output=True,timeout=60)
                        assert r.returncode==0 and 'Generational graph invariants: PASS' in r.stdout,(mode,age,elide,tlab,compact,r.stdout,r.stderr)
    print('Generational graph oracle: PASS (48 configurations)',flush=True)
    runs=0
    for compiler in compilers:
        binary=str(Path(work)/'fixture')
        subprocess.run([compiler,'build','examples/native_generational_gc_test.tj','-O3','-o',binary],check=True,timeout=180)
        for fibers,workers,gc,tlab,stress in [('1','4','4','0','5'),('1','1','1','1','5'),('0','4','4','1','5'),('1','4','4','0','0')]:
            for mode,elide in [('full','0'),('generational','0'),('generational','1')]:
                env=dict(base,TJ_GC_MODE=mode,TJ_GC_BARRIER_ELIDE=elide,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_GC_WORKERS=gc,TJ_DISABLE_TLAB=tlab,TJ_GC_STRESS_EVERY=stress,TJ_GC_MIN_BYTES='4096')
                r=subprocess.run([binary],env=env,text=True,capture_output=True,timeout=120)
                assert r.returncode==0 and r.stdout.strip()=='Generational GC tasks: PASS checksum=172840',r.stdout+r.stderr
                if mode=='generational':
                    m=re.search(r'TJ GC generations: minor=(\d+) major=(\d+) promoted=(\d+) remembered_scans=(\d+) cleaned=(\d+) barrier_writes=(\d+) barrier_skips=(\d+)',r.stderr)
                    assert m,r.stderr
                    counts=list(map(int,m.groups()));assert all(x>0 for x in counts[:6]),counts
                    assert (counts[6]>0)==(elide=='1'),counts
                print(f'{compiler} mode={mode} elide={elide} fiber={fibers}/{workers} gc={gc} tlab_disabled={tlab} stress={stress}: PASS',flush=True)
                runs+=1
    print(f'Generational GC differential: PASS ({runs} executions)',flush=True)
