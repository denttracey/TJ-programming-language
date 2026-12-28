#!/usr/bin/env python3
"""Fail if either compiler silently ignores the lifetime optimization flags."""
import os, pathlib, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
compilers = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
with tempfile.TemporaryDirectory() as work:
    for compiler in compilers:
        for mode in ('0','1'):
            ir = pathlib.Path(work)/'fixture.ll'
            exe = pathlib.Path(work)/'fixture'
            env = dict(base, TJ_PRECISE_ROOTS=mode, TJ_ROOT_LIVENESS=mode)
            subprocess.run([compiler,'emit-ir','examples/native_local_roots_test.tj','-o',str(ir)],env=env,check=True,timeout=180)
            count = ir.read_text().count(' = getelementptr ptr, ptr %tj.gc.roots')
            dead = sum(' = getelementptr' in line and '%tj.gc.dead.' in line for line in ir.read_text().splitlines())
            if (mode == '1') != (dead > 0):
                raise SystemExit(f'{compiler}: unexpected dead-root count {dead} for mode {mode}')
            subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(ir),str(exe),'-O3'],env=base,check=True,timeout=180)
            for stress in ('1','10'):
                p=subprocess.run([str(exe)],env=dict(base,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'),capture_output=True,text=True,check=True,timeout=60)
                if p.stdout.strip() != '35 10 66 20':
                    raise SystemExit(f'{compiler}: unexpected output {p.stdout!r}')
            print(f'{compiler} mode={mode} root_geps={count} dead_root_clears={dead}: PASS',flush=True)
print('Root liveness differential: PASS')
