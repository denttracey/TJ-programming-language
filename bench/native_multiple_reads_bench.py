#!/usr/bin/env python3
"""Isolate multiple-read replacement with root and scalar-box flags held fixed."""
import os
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import time

os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ARGS = sys.argv[1:]
ALIAS = '--aliases' in ARGS
MUTATION = '--mutation' in ARGS
assert not (ALIAS and MUTATION)
COMPILERS = [x for x in ARGS if x not in ('--aliases', '--mutation')] or ['./tjc', './tjc-stage2-rebuilt']
FIXTURE = 'bench/native_array_mutation.tj' if MUTATION else ('bench/native_alias_reads.tj' if ALIAS else 'bench/native_multiple_reads.tj')
TRIALS = int(os.getenv('TJ_ALLOCATION_BENCH_TRIALS', '5'))
assert TRIALS > 0
METRICS = ('elapsed_ms', 'requests', 'requested_payload_bytes', 'collections', 'gc_ms')


def run(args, env=BASE):
    return subprocess.run([str(x) for x in args], env=env, capture_output=True,
                          text=True, check=True, timeout=180)


def profile(exe):
    start = time.perf_counter()
    p = run([exe], dict(BASE, TJ_RUNTIME_PROFILE='1', TJ_GC_MIN_BYTES='1048576',
                       TJ_GC_WORKERS='1', TJ_REQUIRE_GC='1', TJ_GC_ADAPTIVE='0'))
    elapsed = (time.perf_counter() - start) * 1000
    assert p.stdout.strip() == ('5000650000' if MUTATION else '10000100000'), p.stdout
    counts = re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)', p.stderr)
    gc = re.search(r'TJ profile gc_collect calls=(\d+) total_ns=(\d+)', p.stderr)
    assert counts and gc, p.stderr
    return elapsed, int(counts[1]), int(counts[2]), int(gc[1]), int(gc[2])/1e6


with tempfile.TemporaryDirectory(prefix='tj-multiple-reads-bench-') as d:
    for compiler in COMPILERS:
        exes = {}
        for mode in ('0', '1'):
            ir, exe = pathlib.Path(d)/f'{mode}.ll', pathlib.Path(d)/f'{mode}.bin'
            env = dict(BASE, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                       TJ_UNIFIED_RUNTIME='1', TJ_STACK_BOXES='0', TJ_SCALAR_REPLACE=mode)
            run([compiler, 'emit-ir', FIXTURE, '-o', ir], env)
            text = ir.read_text()
            count = len(re.findall(r'(?m)^  %tj\.sroa\.v\d+ = getelementptr', text))
            assert count == ((3 if MUTATION else 2) if mode == '1' else 0), (compiler, mode, count)
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
            exes[mode] = exe
        samples = {mode: [] for mode in exes}
        for exe in exes.values():
            profile(exe)
        for i in range(TRIALS):
            for mode in (('0', '1') if i % 2 == 0 else ('1', '0')):
                row = profile(exes[mode])
                samples[mode].append(row)
                print(f'{compiler} scalar={mode} trial={i+1} ' + ' '.join(f'{k}={v:.3f}' for k,v in zip(METRICS,row)), flush=True)
        median = {m: tuple(statistics.median(c) for c in zip(*rows)) for m, rows in samples.items()}
        for m, row in median.items():
            print(f'MEDIAN {compiler} scalar={m} ' + ' '.join(f'{k}={v:.3f}' for k,v in zip(METRICS,row)), flush=True)
        assert median['1'][1] < median['0'][1]
        assert median['1'][2] < median['0'][2]
print('Multiple-read allocation benchmark: PASS')
