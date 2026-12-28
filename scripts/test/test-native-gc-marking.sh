#!/bin/sh
# New collector metadata, per-worker queues, adaptive index and feedback tests.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-gc-marking.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
if [ "$#" -eq 0 ]; then set -- ./tjc ./tjc-stage2-rebuilt; fi
case "$(uname -s)" in Linux) extra="-ldl -lm";; *) extra=;; esac
python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "${CC:-clang}" -O2 -pthread tests/native_gc_marking_unit.c $extra -o "$work/unit"
export TJ_REQUIRE_GC=1 TJ_DISABLE_GC=0 TJ_GC_STRESS_EVERY=1 TJ_GC_PARALLEL_MIN_OBJECTS=1 TJ_RUNTIME_PROFILE=1
for workers in 1 2 4 8 auto; do
  for tlab in 0 1; do
    echo "[RUN] marking unit workers=$workers no_tlab=$tlab"
    TJ_GC_WORKERS=$workers TJ_DISABLE_TLAB=$tlab python3 tests/run_bounded.py --timeout 30 -- "$work/unit" parallel
  done
done
TJ_GC_WORKERS=1 python3 tests/run_bounded.py --timeout 30 -- "$work/unit" legacy
TJ_GC_WORKERS=4 TJ_GC_LOCAL_MARK=0 TJ_GC_BATCH_REFS=0 TJ_GC_PRECISE=0 TJ_GC_ADAPTIVE_INDEX=0 python3 tests/run_bounded.py --timeout 30 -- "$work/unit" parallel
for compiler in "$@"; do
  python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-180}" -- "$compiler" build examples/native_gc_parallel_test.tj -o "$work/graph"
  python3 - "$work/graph" "$compiler" <<'PY'
import os,re,subprocess,sys
binary,compiler=sys.argv[1:]
base={k:v for k,v in os.environ.items() if not k.startswith('TJ_GC_')}
base.update(TJ_ENABLE_FIBERS='1',TJ_POOL_INITIAL_WORKERS='4',TJ_REQUIRE_GC='1',TJ_RUNTIME_PROFILE='1',TJ_GC_MIN_BYTES='262144',TJ_GC_STRESS_EVERY='1000',TJ_GC_PARALLEL_MIN_OBJECTS='4096')
for label,flags in [('optimized',{}),('shared',{'TJ_GC_LOCAL_MARK':'0'}),('unbatched',{'TJ_GC_BATCH_REFS':'0'}),('conservative',{'TJ_GC_PRECISE':'0'}),('auto',{'TJ_GC_WORKERS':'auto'})]:
    env=dict(base,TJ_GC_WORKERS='4');env.update(flags)
    print(f'[RUN] {compiler} {label}',flush=True)
    p=subprocess.run([binary],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=180)
    assert p.returncode==0 and 'PASS checksum=8386560' in p.stdout,p.stdout[-12000:]
    m=re.search(r'TJ GC optimization: index_rebuilds=(\d+) local_scans=(\d+) shared_batches=(\d+) precise_scans=(\d+) ref_batches=(\d+) tune_samples=(\d+)',p.stdout)
    assert m,p.stdout[-2000:]
    rebuild,local,shared,precise,batches,tune=map(int,m.groups())
    if label!='auto': assert (local>0)==(label!='shared'),m.group(0)
    assert (precise>0)==(label!='conservative'),m.group(0)
    assert (batches>0)==(label!='unbatched'),m.group(0)
    assert (tune>0)==(label=='auto'),m.group(0)
    print(m.group(0));print(f'[PASS] {compiler} {label} checksum=8386560')
PY
done
echo 'TJ optimized GC marking matrix: PASS'
