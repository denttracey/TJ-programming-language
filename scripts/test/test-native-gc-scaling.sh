#!/bin/sh
# Fixed application workload and worker count; vary only collector workers.
# Usage: sh scripts/test/test-native-gc-scaling.sh [compiler ...]
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-gc-scaling.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc-stage2-rebuilt; fi
for compiler in "$@"; do
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$compiler" build examples/native_gc_parallel_test.tj -o "$work/graph"
    python3 - "$work/graph" "$compiler" <<'PY'
import os, re, statistics, subprocess, sys, time
binary, compiler = sys.argv[1:]
workers = os.getenv('TJ_GC_BENCH_WORKERS','1 2 4 8 auto').split()
trials = int(os.getenv('TJ_GC_BENCH_TRIALS','3'))
app_workers = int(os.getenv('TJ_GC_BENCH_MUTATORS','4'))
if not workers or not all(n=='auto' or (n.isdigit() and 1 <= int(n) <= 16) for n in workers) or trials < 1 or app_workers < 1:
    raise SystemExit('invalid benchmark configuration')
base = {k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_DISABLE_TLAB','TJ_DISABLE_OWNERSHIP','TJ_PARALLEL_TRACE')}
print(f'Fixed graph: 4096 retained entries; 6000 temporary entries; application workers={app_workers}; trials={trials}; checksum=8386560',flush=True)
for n in workers:
    runs=[]
    for trial in range(1,trials+1):
        env=dict(base,TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS=str(app_workers),TJ_REQUIRE_GC='1',
                 TJ_GC_WORKERS=str(n),TJ_GC_PARALLEL_MIN_OBJECTS='4096',TJ_GC_MIN_BYTES='262144',
                 TJ_GC_STRESS_EVERY='1000',TJ_GC_ADAPTIVE='0',TJ_GC_TRACE='1',TJ_RUNTIME_PROFILE='1')
        start=time.monotonic()
        print(f'[RUN] {compiler} gc_workers={n} trial={trial}',flush=True)
        p=subprocess.run([binary],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=180)
        elapsed=(time.monotonic()-start)*1000
        assert p.returncode == 0 and 'PASS checksum=8386560' in p.stdout,p.stdout[-12000:]
        if n=='auto':
            assert re.search(r'TJ GC auto: workers=\d+',p.stdout),'automatic selection not verified'
        elif int(n)>1:
            assert f'TJ parallel GC: mark_workers={n} sweep_workers={n}' in p.stdout,'requested collector workers not verified'
        stats={key:(int(calls),int(ns)/1e6) for key,calls,ns in re.findall(r'TJ profile (gc_\w+) calls=(\d+) total_ns=(\d+)',p.stdout)}
        keys=('gc_collect','gc_index','gc_roots','gc_mark','gc_sweep')
        assert all(k in stats for k in keys) and stats['gc_collect'][0]>0,'missing collection profiling'
        values=[elapsed]+[stats[k][1] for k in keys]
        runs.append(values)
        for line in p.stdout.splitlines():
            if 'TJ GC reuse:' in line or 'TJ GC auto:' in line or 'TJ GC optimization:' in line: print(line,flush=True)
        print(f'[PASS] collections={stats["gc_collect"][0]} elapsed_ms={elapsed:.2f} '+ ' '.join(f'{k}_ms={stats[k][1]:.2f}' for k in keys),flush=True)
    medians=[statistics.median(col) for col in zip(*runs)]
    print(f'MEDIAN gc_workers={n} '+ ' '.join(f'{k}={v:.2f}' for k,v in zip(('elapsed_ms','collect_ms','index_ms','roots_ms','mark_ms','sweep_ms'),medians)),flush=True)
PY
done
echo 'TJ fixed-work GC scaling benchmark: PASS'
