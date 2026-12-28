#!/usr/bin/env python3
"""Equivalent-work benchmark: only interprocedural escape flag varies."""
import os
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import time

os.chdir(pathlib.Path(__file__).resolve().parents[1])
base = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
compilers = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
with tempfile.TemporaryDirectory(prefix='tj-escape-bench-') as d:
    for compiler in compilers:
        results = {}
        for mode in ('0', '1'):
            ir = pathlib.Path(d) / ('fixture-' + mode + '.ll')
            exe = pathlib.Path(d) / ('fixture-' + mode)
            env = dict(base, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                       TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE='1',
                       TJ_INTERPROCEDURAL_ESCAPE=mode)
            start = time.perf_counter()
            subprocess.run([compiler, 'emit-ir', 'bench/native_interprocedural_escape.tj', '-o', ir], env=env, check=True, stdout=subprocess.DEVNULL, timeout=180)
            elapsed = time.perf_counter() - start
            subprocess.run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'], env=base, check=True, timeout=180)
            results[mode] = (exe, elapsed, [])
            text = ir.read_text()
            arg = re.search(r'call i1 @tj_fn_forwardScalar\(ptr (%v\d+)\)', text).group(1)
            assert ('call void @tj_scalar_stack_int(ptr ' + arg + ',') in text if mode == '1' else (arg + ' = call ptr @tj_int(') in text
        for i in range(8):
            for mode in (('0', '1') if i % 2 == 0 else ('1', '0')):
                exe, _, times = results[mode]
                start = time.perf_counter()
                output = subprocess.check_output([exe], env=base, text=True, timeout=180)
                elapsed = time.perf_counter() - start
                assert output.strip() == '12500', (compiler, mode, output)
                if i:
                    times.append(elapsed)
        for mode, (_, emit, times) in results.items():
            print(f'{compiler} escape={mode} emit_seconds={emit:.4f} median_runtime_seconds={statistics.median(times):.6f} checksum=12500', flush=True)
