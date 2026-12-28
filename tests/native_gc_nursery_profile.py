#!/usr/bin/env python3
"""Sweep nursery policy on one identical generated churn executable.
Separate uninstrumented timing/RSS trials from allocation and GC telemetry.
No performance threshold or change to runtime defaults is implied.
"""
import argparse
import json
import os
import platform
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from native_compilation_profile import metrics, digest
ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler', type=Path)
    p.add_argument('--trials', type=int, default=5)
    p.add_argument('--count', type=int, default=200000)
    p.add_argument('--workload', choices=['churn','retained'], default='churn')
    p.add_argument('--nursery-mib', type=int, nargs='+', default=[2, 8, 32])
    p.add_argument('--report-json', type=Path, required=True)
    a = p.parse_args()
    minimum = 32768 if a.workload == 'retained' else 256
    if a.trials < 1 or a.count < minimum or any(n < 1 or n > 512 for n in a.nursery_mib):
        p.error(f'positive trials, count >={minimum}, nursery sizes 1..512 MiB required')
    compiler = a.compiler.resolve(strict=True)
    source = ROOT / ('bench/scoreboard/nursery_retained.tj' if a.workload == 'retained' else 'bench/scoreboard/churn.tj')
    expected = str(2*a.count*(a.count-1)+7*a.count)
    report = a.report_json.resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    logs = report.parent / (report.stem+'-logs')
    logs.mkdir(exist_ok=True)
    base = {k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
    base.update(TJ_PATH=str(ROOT), TJ_COMPILER_INTERNALS='1', TJ_COMPILER_BACKEND='strict',
                TJ_COMPILER_WORKERS='1', TJ_GC_WORKERS='1', TJ_REQUIRE_GC='1')
    policies = [('full', 2, 0)] + [('generational', n, adaptive) for n in dict.fromkeys(a.nursery_mib) for adaptive in (0,1)]
    data = dict(schema=1, platform=platform.platform(), compiler_sha256=digest(compiler),
                source_sha256=digest(source), runtime_sha256=digest(ROOT/'runtime/tj_runtime.c'),
                count=a.count, workload=a.workload, live_ring=minimum, checksum=expected, rows=[], passed=False)
    def save():
        report.write_text(json.dumps(data, indent=2)+'\n')
    def run(cmd, env):
        return subprocess.run(list(map(str,cmd)), cwd=ROOT, env=env, capture_output=True,
                              text=True, timeout=300, check=True)
    def checked(cmd, env):
        r = run(cmd,env)
        if r.stdout.strip() != expected:
            raise RuntimeError(f'checksum mismatch: {r.stdout!r}')
        return r
    save()
    with tempfile.TemporaryDirectory(prefix='tj-nursery-') as tmp:
        exe = Path(tmp)/'churn'
        ll = Path(tmp)/'churn.ll'
        run([compiler,'emit-ir',source,'-O2','-o',ll],base)
        data['ir_sha256'] = digest(ll)
        run(['sh',ROOT/'dist/scripts/link-native.sh',ROOT/'runtime/tj_runtime.c',ll,exe,'-O2'],base)
        settings = []
        for gc, mib, adaptive in policies:
            env = dict(base,TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES=str(mib*1048576),TJ_GC_NURSERY_ADAPTIVE=str(adaptive))
            settings.append(env)
            row = dict(collector=gc,nursery_mib=mib,adaptive=bool(adaptive),trials=[],profile=None)
            data['rows'].append(row)
            checked([exe,a.count],env)
        mac = platform.system()=='Darwin'
        for trial in range(a.trials):
            order = list(range(len(policies)))
            order = order[trial%len(order):]+order[:trial%len(order)]
            if trial%2: order.reverse()
            for i in order:
                start = time.monotonic()
                r = checked(['/usr/bin/time','-l' if mac else '-v',exe,a.count],settings[i])
                wall = time.monotonic()-start
                rss = re.search(r'(\d+)\s+maximum resident set size' if mac else r'Maximum resident set size \(kbytes\):\s*(\d+)',r.stderr)
                if not rss: raise RuntimeError('missing RSS telemetry')
                data['rows'][i]['trials'].append(dict(wall_seconds=wall,peak_rss_bytes=int(rss[1])*(1 if mac else 1024)))
            save()
        for i,row in enumerate(data['rows']):
            r = checked([exe,a.count],dict(settings[i],TJ_RUNTIME_PROFILE='1'))
            (logs/f'policy-{i}.log').write_text(r.stderr)
            row['profile'] = metrics(r.stderr)
            policy = re.search(r'TJ GC nursery survival: young_before=(\d+) survived=(\d+) retained_young=(\d+) grows=(\d+) shrinks=(\d+) min=(\d+) max=(\d+)', r.stderr)
            if policy:
                row['nursery_policy'] = dict(zip(('young_before','survived','retained_young','grows','shrinks','min','max'), map(int,policy.groups())))
            budget = re.search(r'TJ GC policy: header_bytes=\d+ nursery=(\d+) promotion_age=(\d+)',r.stderr)
            if budget:
                row['nursery_final_bytes'], row['promotion_age'] = map(int,budget.groups())
            if not row['profile']: raise RuntimeError('missing GC telemetry')
            row['median'] = {key:statistics.median(t[key] for t in row['trials']) for key in ('wall_seconds','peak_rss_bytes')}
            print(policies[i],row['median'],row['profile'],flush=True)
            save()
    data['passed'] = True
    save()
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
