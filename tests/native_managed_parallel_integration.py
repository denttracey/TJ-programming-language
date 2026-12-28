#!/usr/bin/env python3
"""GC barrier, synchronization, concurrent object access and reproducible benchmark."""
import os, pathlib, re, statistics, subprocess, sys, tempfile, platform
ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / 'examples/native_managed_parallel_test.tj'
BENCH = ROOT / 'bench/native_managed_parallel.tj'

def run(args, env=None, timeout=90):
    p = subprocess.run([str(x) for x in args], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    if p.returncode:
        raise AssertionError(f'{args}: exit {p.returncode}\n{p.stdout[-16000:]}')
    return p.stdout

def timed(exe, n, env):
    if platform.system() == 'Darwin':
        out = run(['/usr/bin/time', '-l', exe, n], env)
        rss = re.search(r'(\d+)\s+maximum resident set size', out)
        mib = int(rss[1])/1048576 if rss else None
    else:
        out = run(['/usr/bin/time', '-f', 'TJ_BENCH_RSS_KIB=%M', exe, n], env)
        rss = re.search(r'TJ_BENCH_RSS_KIB=(\d+)', out)
        mib = int(rss[1])/1024 if rss else None
    m = re.search(r'serial_ms=(\d+) task_ms=(\d+) checksum=(\d+)', out)
    assert m, out
    return (*map(int,m.groups()),mib)

def peak(text, label):
    return max([int(x) for x in re.findall(re.escape(label)+r'(\d+)', text)] or [0])

for arg in sys.argv[1:]:
    compiler = pathlib.Path(arg).resolve()
    with tempfile.TemporaryDirectory(prefix='tj-managed-parallel-') as tmp:
        tmp=pathlib.Path(tmp); exe=tmp/'sync'; bench=tmp/'bench'
        run([compiler,'build',TEST,'-o',exe]);run([compiler,'build',BENCH,'-o',bench])
        base=os.environ.copy()
        for key in ('TJ_DISABLE_GC','TJ_GC_STRESS_EVERY','TJ_GC_TRACE','TJ_PARALLEL_TRACE','TJ_GC_MIN_BYTES','TJ_DISABLE_NATIVE_TYPES'):
            base.pop(key,None)
        base['TJ_REQUIRE_GC']='1'
        assert 'Managed parallel allocation, synchronization, channels: PASS' in run([exe],base)
        stress=dict(base,TJ_GC_STRESS_EVERY='1',TJ_GC_TRACE='1',TJ_PARALLEL_TRACE='1')
        collections=[]; alltrace=''
        for _ in range(3):
            out=run([exe],stress)
            assert 'Managed parallel allocation, synchronization, channels: PASS' in out, out[-16000:]
            collections.append(peak(out,'TJ GC: collections='))
            alltrace+=out
        assert min(collections)>0, collections
        assert re.search(r'TJ managed GC barrier participants=[2-9]\d* active_at_collection=1',alltrace), alltrace[-16000:]
        traced=run([bench,5000],dict(base,TJ_PARALLEL_TRACE='1'))
        assert peak(traced,'TJ simultaneous allocations=')>=2,traced
        assert peak(traced,'TJ object regions active=')>=2,traced
        assert re.search(r'TJ managed GC barrier participants=[2-9]\d* active_at_collection=1',traced),traced
        n=int(os.environ.get('TJ_MANAGED_BENCH_N','5000'))
        measurements=[timed(bench,n,base) for _ in range(3)]
        assert len({m[2] for m in measurements})==1, measurements
        print(f'{compiler}: managed mutators={peak(traced,"TJ managed mutators active=")}, overlapping allocations={peak(traced,"TJ simultaneous allocations=")}, object operations={peak(traced,"TJ object regions active=")}, GC barrier PASS, forced collections={collections}: PASS',flush=True)
        print(f'{compiler}: allocation benchmark n={n}, serial_ms={[m[0] for m in measurements]}, parallel_ms={[m[1] for m in measurements]}, checksum={measurements[0][2]}, peak_RSS_MiB={max((m[3] or 0) for m in measurements):.2f}, mean_serial_ms={statistics.mean(m[0] for m in measurements):.2f}, mean_parallel_ms={statistics.mean(m[1] for m in measurements):.2f}',flush=True)
