#!/usr/bin/env python3
"""Same-compiler workload/worker/compact-edge ablation; all IR must match."""
import argparse, json, os, platform, statistics, tempfile
from pathlib import Path
from native_packed_representation_bench import trial


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler', type=Path)
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--memory-budget', type=int, default=2048)
    p.add_argument('--report-json', type=Path, required=True)
    p.add_argument('--sources', nargs='+', default=['examples/phase_i_http_test.tj', 'examples/tj-torrent.tj', 'selfhost/compiler_driver.tj'])
    a = p.parse_args()
    if a.trials < 1 or not 2 <= a.workers <= 8 or a.memory_budget < 128:
        p.error('positive trials, 2–8 workers, and budget >=128 MiB required')
    c = str(a.compiler.resolve(strict=True))
    modes = {
        'serial': {'TJ_COMPILER_WORKERS':'1', 'TJ_COMPILER_EDGE_COMPACT':'0'},
        'compact': {'TJ_COMPILER_WORKERS':'1', 'TJ_COMPILER_EDGE_COMPACT':'1'},
        'parallel_reference': {'TJ_COMPILER_WORKERS':str(a.workers), 'TJ_COMPILER_PARALLEL_LOWER':'0', 'TJ_COMPILER_BALANCED_IR':'0'},
        'parallel_adaptive': {'TJ_COMPILER_WORKERS':str(a.workers), 'TJ_COMPILER_PARALLEL_LOWER':'1', 'TJ_COMPILER_BALANCED_IR':'1'},
    }
    report = {'schema':1, 'compiler':c, 'platform':platform.platform(), 'logical_cpus':os.cpu_count(), 'memory_budget_mib':a.memory_budget, 'trials':a.trials, 'rows':[], 'pass':False}
    def save():
        a.report_json.write_text(json.dumps(report, indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-lowering-bench-') as td:
        for source in a.sources:
            row={'source':source,'runs':[],'trace':[],'pass':False}; report['rows'].append(row)
            def emit(name, trace):
                env=dict(modes[name], TJ_COMPILER_MEMORY_BUDGET_MB=str(a.memory_budget), TJ_COMPILER_DYNAMIC_WORKERS='1')
                if trace:env['TJ_COMPILER_WORKER_TRACE']='1'
                r=trial(c,source,'TJ_COMPILER_NATIVE_COMPACT_TARGET','0',Path(td),300,env)
                r['configuration']=name
                return r
            for t in range(a.trials):
                order=list(modes)
                order=order[t%len(order):]+order[:t%len(order)]
                for name in order:
                    row['runs'].append(emit(name,False));save()
            # Instrumentation is excluded from timing medians.
            for name in ('parallel_reference','parallel_adaptive'):
                row['trace'].append(emit(name,True));save()
            all_runs=row['runs']+row['trace']
            row['pass']=all(r['pass'] for r in all_runs) and len({r['sha256'] for r in all_runs})==1
            row['observed_lowering_lanes']=max((max(r['lowering_lanes'],default=0) for r in row['trace'] if r['configuration']=='parallel_adaptive'),default=0)
            if row['pass']:
                row['median']={name:{key:statistics.median(r[key] for r in row['runs'] if r['configuration']==name) for key in ('wall_seconds','peak_rss_bytes')} for name in modes}
            print(source,'PASS' if row['pass'] else 'FAIL',row.get('median'), 'lowering lanes',row['observed_lowering_lanes'],flush=True);save()
    report['pass']=all(r['pass'] for r in report['rows']) and any(r['observed_lowering_lanes']>=2 for r in report['rows'])
    save();return 0 if report['pass'] else 1

if __name__=='__main__':raise SystemExit(main())
