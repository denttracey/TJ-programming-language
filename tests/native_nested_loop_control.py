#!/usr/bin/env python3
"""Regression for stale loop targets in the self-hosted code generator."""
import os
import pathlib
import subprocess
import sys
import tempfile

os.chdir(pathlib.Path(__file__).resolve().parents[1])
base = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
compilers = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
with tempfile.TemporaryDirectory(prefix='tj-nested-loop-') as d:
    ir, exe = pathlib.Path(d) / 'loop.ll', pathlib.Path(d) / 'loop'
    for compiler in compilers:
        for mode in ('0', '1'):
            env = dict(base, TJ_PRECISE_ROOTS=mode, TJ_ROOT_LIVENESS=mode,
                       TJ_STACK_BOXES=mode, TJ_SCALAR_REPLACE=mode,
                       TJ_INTERPROCEDURAL_ESCAPE=mode, TJ_DISABLE_NATIVE_OPT=str(1-int(mode)),
                       TJ_UNIFIED_RUNTIME='1')
            subprocess.run([compiler, 'emit-ir', 'examples/native_nested_loop_control_test.tj', '-o', ir], env=env, check=True, timeout=180, stdout=subprocess.DEVNULL)
            subprocess.run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'], env=base, check=True, timeout=180)
            for stress in ('1', '10'):
                output = subprocess.check_output([exe], env=dict(base, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress), text=True, timeout=30)
                assert output.strip() == 'Nested loop control: PASS', (compiler, mode, stress, output)
            print(f'{compiler} optimized={mode} stress=1,10: PASS', flush=True)
