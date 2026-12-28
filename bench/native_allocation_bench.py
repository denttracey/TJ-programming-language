#!/usr/bin/env python3
"""Paired four-way allocation benchmark with per-process peak RSS and GC counts."""
import os
import pathlib
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time

os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
TRIALS = int(os.getenv('TJ_ALLOCATION_BENCH_TRIALS', '5'))
MODES = {'baseline': ('0', '0'), 'stack': ('1', '0'), 'scalar': ('0', '1'), 'both': ('1', '1')}
METRICS = ('elapsed_ms', 'requests', 'requested_payload_bytes', 'peak_rss_kib', 'gc_ms', 'mark_ms', 'collections')
assert TRIALS > 0


def run(args, env=BASE):
    p = subprocess.run([str(a) for a in args], env=env, capture_output=True,
                       text=True, check=True, timeout=180)
    return p


def profile(exe):
    env = dict(BASE, TJ_RUNTIME_PROFILE='1', TJ_GC_MIN_BYTES='1048576',
               TJ_GC_WORKERS='1', TJ_REQUIRE_GC='1', TJ_GC_ADAPTIVE='0')
    mac = platform.system() == 'Darwin'
    cmd = ['/usr/bin/time', '-l', exe] if mac else ['/usr/bin/time', '-f', 'TJ bench maxrss_kib=%M', exe]
    start = time.perf_counter()
    p = run(cmd, env)
    elapsed = (time.perf_counter() - start) * 1000
    assert p.stdout.strip() == '5001650000', p.stdout
    counts = re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)', p.stderr)
    assert counts, p.stderr
    stats = {k: (int(c), int(ns)/1e6) for k, c, ns in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)', p.stderr)}
    rss = re.search(r'(\d+)\s+maximum resident set size', p.stderr) if mac else re.search(r'TJ bench maxrss_kib=(\d+)', p.stderr)
    assert rss and stats['gc_collect'][0] > 0, p.stderr
    return (elapsed, int(counts[1]), int(counts[2]), int(rss[1])/(1024 if mac else 1), stats['gc_collect'][1], stats['gc_mark'][1], stats['gc_collect'][0])


with tempfile.TemporaryDirectory(prefix='tj-allocation-bench-') as d:
    for compiler in COMPILERS:
        exes = {}
        for mode, (stack, scalar) in MODES.items():
            ir = pathlib.Path(d) / f'{mode}.ll'
            exe = pathlib.Path(d) / mode
            env = dict(BASE, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                       TJ_UNIFIED_RUNTIME='1', TJ_STACK_BOXES=stack, TJ_SCALAR_REPLACE=scalar)
            run([compiler, 'emit-ir', 'bench/native_allocation_escape.tj', '-o', ir], env)
            text = ir.read_text()
            assert bool(text.count('call void @tj_scalar_stack_')) == (stack == '1')
            assert ('%tj.sroa.' in text) == (scalar == '1')
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
            exes[mode] = exe
        samples = {m: [] for m in MODES}
        # Warm up every executable, including platform code-signature checks.
        for exe in exes.values():
            profile(exe)
        for i in range(TRIALS):
            for mode in (MODES if i % 2 == 0 else reversed(MODES)):
                row = profile(exes[mode])
                samples[mode].append(row)
                print(f'{compiler} {mode} trial={i+1} ' + ' '.join(f'{k}={v:.3f}' for k, v in zip(METRICS, row)), flush=True)
        medians = {}
        for mode, rows in samples.items():
            medians[mode] = tuple(statistics.median(col) for col in zip(*rows))
            print(f'MEDIAN {compiler} {mode} ' + ' '.join(f'{k}={v:.3f}' for k, v in zip(METRICS, medians[mode])), flush=True)
        # Count reductions are deterministic. Performance is measured, not asserted.
        assert medians['both'][1] < medians['baseline'][1]
        assert medians['both'][2] < medians['baseline'][2]
print('Allocation benchmark: PASS')
