#!/bin/sh
# Verify serial and parallel GC with identical graph content and fixed checksums.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-parallel-gc.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
# White-box tests cover cycles, interior roots, atomic objects and exact sweep accounting.
case "$(uname -s)" in Linux) extra="-ldl -lm";; *) extra=;; esac
python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "${CC:-clang}" -O2 -pthread tests/native_gc_graph_unit.c $extra -o "$work/graph-unit"
TJ_GC_MODE=full TJ_REQUIRE_GC=1 TJ_DISABLE_GC=0 TJ_GC_STRESS_EVERY=1 TJ_GC_WORKERS=1 "$work/graph-unit" legacy
for workers in 1 2 4 8 auto; do
    for disabled in 0 1; do
        TJ_GC_MODE=full TJ_REQUIRE_GC=1 TJ_DISABLE_GC=0 TJ_GC_STRESS_EVERY=1 TJ_GC_WORKERS=$workers TJ_GC_PARALLEL_MIN_OBJECTS=1 TJ_DISABLE_TLAB=$disabled "$work/graph-unit" parallel
    done
done
for compiler in "$@"; do
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build examples/native_gc_parallel_test.tj -o "$work/graph"
    python3 - "$work/graph" "$compiler" <<'PY'
import os, subprocess, sys, time, re
binary, compiler = sys.argv[1:]
base = {k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_') and k not in ('TJ_DISABLE_GC','TJ_DISABLE_TLAB','TJ_DISABLE_OWNERSHIP','TJ_PARALLEL_TRACE')}
for fibers, mutators, gc_workers, adaptive, tlab in [(1,1,1,0,1),(1,4,1,0,1),(1,1,2,0,1),(1,4,4,0,1),(1,4,4,1,0),(0,4,4,1,1),(1,4,"auto",0,1),(1,4,"auto",1,0)]:
    env = dict(base, TJ_ENABLE_FIBERS=str(fibers), TJ_POOL_INITIAL_WORKERS=str(mutators),
        TJ_GC_WORKERS=str(gc_workers), TJ_GC_ADAPTIVE=str(adaptive), TJ_DISABLE_TLAB=str(1-tlab),
        TJ_GC_PARALLEL_MIN_OBJECTS='4096', TJ_GC_MIN_BYTES='262144', TJ_GC_STRESS_EVERY='1000',
        TJ_REQUIRE_GC='1', TJ_GC_TRACE='1', TJ_RUNTIME_PROFILE='1')
    label = f'{compiler} fibers={fibers} mutators={mutators} gc_workers={gc_workers} adaptive={adaptive} tlab={tlab}'
    print('[RUN]', label, flush=True)
    start = time.monotonic()
    result = subprocess.run([binary], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
    assert result.returncode == 0, result.stdout[-12000:]
    assert 'PASS checksum=8386560' in result.stdout, result.stdout[-2000:]
    assert re.search(r'TJ GC: collections=\d+',result.stdout), 'no collection'
    if gc_workers == 'auto':
        assert re.search(r'TJ GC auto: workers=\d+',result.stdout), 'automatic selection not verified'
    elif gc_workers > 1:
        assert f'TJ parallel GC: mark_workers={gc_workers} sweep_workers={gc_workers}' in result.stdout, 'parallel path not verified'
    if adaptive:
        samples = [(int(l),int(t)) for l,t in re.findall(r'TJ GC adaptive: before=\d+ live=(\d+) threshold=(\d+)',result.stdout)]
        assert samples and all(t>=max(l,262144) for l,t in samples), 'adaptive threshold invariant'
    for line in result.stdout.splitlines():
        if 'TJ profile gc_' in line or 'TJ parallel GC:' in line or 'TJ GC auto:' in line or 'TJ GC reuse:' in line: print(line)
    print(f'[PASS] {label} checksum=8386560 elapsed={time.monotonic()-start:.3f}s',flush=True)
PY
done
echo 'TJ parallel GC matrix: PASS'
