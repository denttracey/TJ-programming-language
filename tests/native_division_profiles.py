#!/usr/bin/env python3
"""Native division semantics across all optimization profiles and GC settings."""
import os, pathlib, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
with tempfile.TemporaryDirectory() as d:
    exe=pathlib.Path(d)/'division'
    for index, compiler in enumerate(sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']):
        for profile in ('-O0','-O1','-O2','-O3','-Os') + (('boxed',) if index == 0 else ()):
            config=dict(env,TJ_COMPILER_BACKEND='reference',TJ_DISABLE_NATIVE_TYPES='1',TJ_DISABLE_NATIVE_OPT='1') if profile=='boxed' else env
            flags=[] if profile=='boxed' else [profile]
            subprocess.run([compiler,'build','examples/native_structured_division_test.tj',*flags,'-o',str(exe)],env=config,check=True,timeout=180)
            for stress in ('1','10'):
                result=subprocess.check_output([str(exe)],env=dict(env,TJ_GC_STRESS_EVERY=stress),text=True,timeout=30).strip()
                assert result=='Native division: PASS',result
            print(compiler,profile,'division PASS',flush=True)
