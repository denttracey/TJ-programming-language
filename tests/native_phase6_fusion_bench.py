#!/usr/bin/env python3
"""Compare private fused and published two-phase lowering on identical inputs.
Every timed run uses a fresh process and matching GC/scheduler settings.
Trace runs are excluded from the timing medians. No performance claim is made
unless measured fused time is below both the unfused and serial medians.
"""
import argparse,json,statistics,tempfile
from pathlib import Path
from native_packed_representation_bench import trial

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler',type=Path)
    p.add_argument('--trials',type=int,default=3)
    p.add_argument('--workers',type=int,default=4)
    p.add_argument('--gc',choices=['full','generational'],default='generational')
    p.add_argument('--memory-budget',type=int,default=2048)
    p.add_argument('--report-json',type=Path,required=True)
    p.add_argument('--sources',nargs='+',default=['selfhost/compiler_driver.tj'])
    a=p.parse_args()
    if a.trials<1 or not 2<=a.workers<=8 or a.memory_budget<128:p.error('invalid trials/worker/budget settings')
    c=str(a.compiler.resolve(strict=True))
    common=dict(TJ_GC_MODE=a.gc,TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS='0',TJ_COMPILER_MEMORY_BUDGET_MB=str(a.memory_budget),TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_EDGE_COMPACT='1',TJ_COMPILER_PARALLEL_LOWER='1',TJ_COMPILER_BALANCED_IR='1')
    if a.gc=='generational':common.update(TJ_COMPILER_PARALLEL_SWEEP='auto',TJ_GC_WORKERS='2',TJ_GC_NURSERY_BYTES='33554432',TJ_GC_NURSERY_ADAPTIVE='1',TJ_GC_ADAPTIVE='1')
    modes={'serial':('1','0'),'unfused':(str(a.workers),'0'),'fused':(str(a.workers),'1')}
    report={'compiler':c,'common':common,'trials':a.trials,'rows':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-fusion-bench-') as td:
        for source in a.sources:
            row={'source':source,'runs':[],'trace':[],'pass':False};report['rows'].append(row)
            def emit(mode,trace=False):
                workers,fused=modes[mode];env=dict(common,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_FUSED_LOWER=fused)
                if trace:env.update(TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1')
                r=trial(c,source,'TJ_COMPILER_NATIVE_COMPACT_TARGET','0',Path(td),300,env)
                r['configuration']=mode;return r
            for n in range(a.trials):
                order=list(modes);order=order[n%3:]+order[:n%3]
                for mode in order:
                    r=emit(mode);row['runs'].append(r);save()
                    print(source,mode,r['pass'],r['wall_seconds'],r['peak_rss_bytes'],flush=True)
            for mode in ('unfused','fused'):row['trace'].append(emit(mode,True));save()
            runs=row['runs']+row['trace'];fused_trace=row['trace'][1]
            row['fused_functions']=sum(fused_trace['fused_functions']);row['actual_pool_workers']=max(fused_trace['pool_workers'],default=0)
            row['pass']=all(r['pass'] for r in runs) and len({r['sha256'] for r in runs})==1 and row['fused_functions']>0 and row['actual_pool_workers']>=2
            if all(r['pass'] for r in row['runs']):
                m={mode:{k:statistics.median(r[k] for r in row['runs'] if r['configuration']==mode) for k in ('wall_seconds','peak_rss_bytes')} for mode in modes}
                row['median']=m;row['faster_than_serial']=m['fused']['wall_seconds']<m['serial']['wall_seconds'];row['faster_than_unfused']=m['fused']['wall_seconds']<m['unfused']['wall_seconds']
                row['lower_memory_than_unfused']=m['fused']['peak_rss_bytes']<m['unfused']['peak_rss_bytes']
            print(source,'determinism',row['pass'],row.get('median'),'fused functions',row['fused_functions'],'actual pool',row['actual_pool_workers'],flush=True);save()
    report['pass']=all(r['pass'] for r in report['rows']);save();return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
