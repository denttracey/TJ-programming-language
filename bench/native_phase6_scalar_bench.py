#!/usr/bin/env python3
"""Compare safe constant-divisor lowering with an independent checksum.
Both emitted programs link the SAME current C runtime; compiler/runtime
revision differences are deliberately not mixed into the runtime measurement.
"""
import os,pathlib,statistics,subprocess,sys,tempfile,time
from pathlib import Path
compilers=[Path(x).resolve(strict=True) for x in sys.argv[1:]]
assert len(compilers)==2,'usage: python3 bench/native_phase6_scalar_bench.py OLD NEW'
os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
expected=str(sum(i//7+i%13-i//31 for i in range(3000000)))
with tempfile.TemporaryDirectory() as td:
    d=Path(td);exes=[];results=[[],[]]
    for i,c in enumerate(compilers):
        ir=d/f'{i}.ll';exe=d/f'{i}.out'
        subprocess.run([str(c),'emit-ir','bench/native_phase6_scalar.tj','-O3','-o',str(ir)],env=base,check=True,timeout=180,capture_output=True)
        subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(ir),str(exe),'-O3'],env=base,check=True,timeout=180,capture_output=True)
        exes.append(exe)
        for gc in ('full','generational'):
            assert subprocess.check_output([str(exe)],env=dict(base,TJ_GC_MODE=gc),text=True,timeout=120).strip()==expected
    for trial in range(7):
        for i in ((0,1) if trial%2==0 else (1,0)):
            start=time.perf_counter();actual=subprocess.check_output([str(exes[i])],env=dict(base,TJ_GC_MODE='full'),text=True,timeout=120).strip();elapsed=(time.perf_counter()-start)*1000
            assert actual==expected,(i,actual,expected)
            results[i].append(elapsed)
    for i,c in enumerate(compilers):print(f'{c}: checksum={expected} iterations=3000000 median_run_ms={statistics.median(results[i]):.3f}',flush=True)
    print('Native scalar revision equivalent-work benchmark: PASS')
