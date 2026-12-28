#!/usr/bin/env python3
"""Differential compiler test; hold LLVM optimization and runtime constant."""
import os, pathlib, subprocess, tempfile, time, statistics, re, resource, sys
root=pathlib.Path(__file__).resolve().parents[1]
os.chdir(root)
compilers=sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']
base=os.environ.copy()
for k in list(base):
    if k.startswith('TJ_GC_') or k in ('TJ_DISABLE_NATIVE_OPT','TJ_RUNTIME_PROFILE','TJ_REQUIRE_GC','TJ_UNIFIED_RUNTIME'): base.pop(k)
def run(args,env=base):
    return subprocess.run([str(x) for x in args],env=env,check=True,text=True,capture_output=True,timeout=180)
with tempfile.TemporaryDirectory() as d:
    for compiler in compilers:
        for fixture,expected in [('examples/native_scalar_roundtrip_test.tj','499500 41 41'),('bench/native_scalar_roundtrip.tj','499999500000')]:
            builds={}; boxes={}
            for mode in ('disabled','optimized'):
                env=dict(base,TJ_DISABLE_NATIVE_OPT='1' if mode=='disabled' else '0')
                ir=pathlib.Path(d)/f'{mode}.ll'; exe=pathlib.Path(d)/mode
                run([compiler,'emit-ir',fixture,'-o',ir],env)
                s=ir.read_text(); boxes[mode]=len(re.findall(r'call ptr @tj_(?:int|float|bool)\(',s))
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ir,exe,'-O3'])
                builds[mode]=exe
            assert boxes['optimized'] < boxes['disabled'], boxes
            print(f'{compiler} {fixture}: scalar box sites {boxes["disabled"]} -> {boxes["optimized"]}',flush=True)
            if fixture.startswith('examples'):
                for mode,exe in builds.items():
                    for stress in ('1','10'):
                        got=run([exe],dict(base,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1')).stdout.strip()
                        assert got==expected,(mode,got,expected)
                print('forced GC differential: PASS',flush=True)
            else:
                samples={k:[] for k in builds}; marks={k:[] for k in builds}; collects={k:[] for k in builds}
                for trial in range(5):
                    for mode in (list(builds) if trial%2==0 else list(reversed(builds))):
                        start=time.perf_counter(); r=run([builds[mode]],dict(base,TJ_RUNTIME_PROFILE='1',TJ_GC_MIN_BYTES='1048576')); elapsed=(time.perf_counter()-start)*1000
                        assert r.stdout.strip()==expected,(mode,r.stdout)
                        m=re.search(r'gc_mark calls=(\d+) total_ns=(\d+)',r.stderr); c=re.search(r'gc_collect calls=(\d+) total_ns=(\d+)',r.stderr)
                        samples[mode].append(elapsed); marks[mode].append(int(m[2])/1e6 if m else 0); collects[mode].append(int(c[1]) if c else 0)
                        print(f'{mode} trial={trial+1} elapsed_ms={elapsed:.3f} mark_ms={marks[mode][-1]:.3f} collections={collects[mode][-1]} checksum={expected}',flush=True)
                for mode in builds: print(f'MEDIAN {compiler} {mode} elapsed_ms={statistics.median(samples[mode]):.3f} mark_ms={statistics.median(marks[mode]):.3f} collections={statistics.median(collects[mode])}',flush=True)
print('Restricted scalar differential and benchmark: PASS')
