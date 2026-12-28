#!/usr/bin/env python3
"""Typed numeric keys must be widened at their static use site, not in the map runtime."""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
os.chdir(root)
env = dict(os.environ, TJ_PATH=str(root))
for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
    compiler = str(Path(compiler).resolve())
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d)/'numeric'
        for profile in ('-O0','-O3','-Os'):
            subprocess.run([compiler,'build','examples/af_numeric_map_key_test.tj',profile,'-o',str(exe)],env=env,check=True,timeout=180)
            for stress in ('0','1'):
                runenv = dict(env,TJ_GC_STRESS_EVERY=stress,TJ_GC_MODE='generational')
                out = subprocess.check_output([str(exe)],env=runenv,text=True,timeout=30)
                assert 'PASS' in out, out
        print(f'{compiler}: numeric keys 6/6 PASS')
