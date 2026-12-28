#!/usr/bin/env python3
"""Frozen workload worker-policy qualification, including unset default and auto.
Timing trials never enable traces; separate traced runs establish admitted lanes.
No speedup/default recommendation unless all repetitions and equivalence checks pass.
"""
import argparse, hashlib, json, os, pathlib, platform, re, statistics, subprocess, tempfile, time
P=pathlib.Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compiler',type=P);p.add_argument('--source-tree',required=True,type=P)
p.add_argument('--trials',type=int,default=3);p.add_argument('--workers',nargs='+',default=['default','1','2','4','6','auto'])
p.add_argument('--workloads',nargs='+',default=['small','medium','large']);p.add_argument('--report-json',required=True,type=P)
a=p.parse_args();assert a.trials>0 and all(w in ('default','1','2','4','6','auto') for w in a.workers)
assert all(w in ('small','medium','large') for w in a.workloads) and '1' in a.workers
root=a.source_tree.resolve(strict=True);c=a.compiler.resolve(strict=True);report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
base.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_FAST_WRITER='0',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_RAW_REF_INDEX='0',TJ_COMPILER_RAW_FORMAT_SPAN='0',TJ_GC_MODE='full')
d={'platform':platform.platform(),'logical_cpus':os.cpu_count(),'affinity_cpus':len(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else None,'compiler_sha256':hashlib.sha256(c.read_bytes()).hexdigest(),'trials_per_setting':a.trials,'workloads':{},'runs':[],'pass':False,'default_recommendation':'retain serial pending qualification','auto_policy':'R10: 256 function threshold, up to six lanes, 768 MiB default admission budget, 64 MiB initial per-lane estimate'}
def save():report.write_text(json.dumps(d,indent=2)+'\n')
with tempfile.TemporaryDirectory(prefix='tj-r10-workers-') as tmp:
    td=P(tmp);out=td/'out.ll';medium=td/'medium.tj'
    lines=[]
    for i in range(192):
        lines += [f'fn f{i}(x:int)->int:',f'    var y=x+{i}','    var j=0','    while j<12:','        if j%2==0:','            y+=j','        else:','            y-=j','        j+=1','    return y']
    lines+=['fn main():','    var result=0',*[f'    result+=f{i}({i})' for i in range(192)],'    println(result)']
    medium.write_text('\n'.join(lines)+'\n')
    inputs={'small':root/'examples/hello.tj','medium':medium,'large':root/'selfhost/compiler_driver.tj'}
    for name in a.workloads:
        src=inputs[name];d['workloads'][name]={'source':src.name,'sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'bytes':src.stat().st_size}
        def run(w,trial,trace=False,budget=None,gc='full'):
            out.unlink(missing_ok=True);env=dict(base,TJ_GC_MODE=gc)
            if w!='default':env['TJ_COMPILER_WORKERS']=w
            # auto/default use actual default budget; explicit worker counts use a common generous budget.
            if w not in ('auto','default'):env['TJ_COMPILER_MEMORY_BUDGET_MB']='2048'
            if budget is not None:env['TJ_COMPILER_MEMORY_BUDGET_MB']=str(budget)
            if trace:env.update(TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1')
            cmd=(['/usr/bin/time','-l'] if platform.system()=='Darwin' else ['/usr/bin/time','-f','TJ peak RSS KiB: %M'])+[str(c),'emit-ir',str(src),'-O3','-o',str(out)]
            start=time.monotonic();row={'workload':name,'workers':w,'trial':trial,'trace':trace,'budget_mib':env.get('TJ_COMPILER_MEMORY_BUDGET_MB','default'),'gc':gc}
            try:
                r=subprocess.run(cmd,cwd=root,env=env,capture_output=True,text=True,timeout=240);log=r.stdout+r.stderr;row['exit']=r.returncode
            except subprocess.TimeoutExpired as e:
                log=str(e);row['exit']=124
            row['seconds']=time.monotonic()-start;row['sha256']=hashlib.sha256(out.read_bytes()).hexdigest() if row['exit']==0 and out.is_file() else None
            peak=re.search(r'(\d+)\s+maximum resident set size',log) if platform.system()=='Darwin' else re.search(r'TJ peak RSS KiB: (\d+)',log)
            row['peak_rss_bytes']=int(peak[1])*(1 if platform.system()=='Darwin' else 1024) if peak else None
            row['admitted']=[int(x) for x in re.findall(r'TJ compiler [^\n]*?workers=(\d+)',log)];row['pool']=[int(x) for x in re.findall(r'TJ pool workers=(\d+)',log)];row['lanes']=[int(x) for x in re.findall(r'TJ compiler lowering wave lanes=(\d+)',log)]
            if trace or row['exit']:row['log']=log
            d['runs'].append(row);save();print(name,w,trial,gc,'trace' if trace else 'timed',row['exit'],round(row['seconds'],3),flush=True)
        for trial in range(a.trials):
            # Rotate and reverse order to reduce systematic warmup bias.
            settings=a.workers[trial%len(a.workers):]+a.workers[:trial%len(a.workers)]
            if trial%2:settings.reverse()
            for w in settings:run(w,trial+1)
        for w in a.workers:run(w,0,True)
        if 'auto' in a.workers:
            run('auto',0,True,128,'generational')
        rows=[x for x in d['runs'] if x['workload']==name]
        correct=all(x['exit']==0 and x['sha256'] and x['peak_rss_bytes'] is not None for x in rows) and len({x['sha256'] for x in rows})==1
        constrained=[x for x in rows if x['trace'] and x['budget_mib']=='128']
        correct=correct and all(max(x['admitted']+x['pool'],default=1)==1 for x in constrained)
        if name in ('small','medium'):
            correct=correct and all(max(x['pool']+x['lanes'],default=1)==1 for x in rows if x['workers']=='auto' and x['trace'])
        medians={}
        for w in a.workers:
            rs=[x for x in rows if x['workers']==w and not x['trace']]
            medians[w]={'seconds':statistics.median(x['seconds'] for x in rs),'peak_rss_bytes':statistics.median(x['peak_rss_bytes'] for x in rs) if all(x['peak_rss_bytes'] is not None for x in rs) else None,'seconds_each':[x['seconds'] for x in rs]}
        d['workloads'][name].update(pass_ir_and_budget=correct,medians=medians,fastest=min(medians,key=lambda w:medians[w]['seconds']))
        save()
    d['pass']=all(d['workloads'][name]['pass_ir_and_budget'] for name in a.workloads)
    # This is a conservative local evidence gate, never a cross-platform default change.
    if d['pass'] and a.trials>=3 and set(a.workloads)=={'small','medium','large'} and 'auto' in a.workers:
        meds={name:d['workloads'][name]['medians'] for name in a.workloads}
        qualifies=all(m['auto']['seconds']<=m['1']['seconds']*1.05 for m in meds.values()) and meds['large']['auto']['seconds']<=meds['large']['1']['seconds']*.90
        auto_large=next(x for x in d['runs'] if x['workload']=='large' and x['workers']=='auto' and x['trace'] and x['budget_mib']=='default')
        qualifies=qualifies and max(auto_large['pool'],default=0)>=2 and max(auto_large['lanes'],default=0)>=2
        d['local_auto_performance_gate']=qualifies
        if qualifies:d['default_recommendation']='local gate passed; require second platform and broader correctness qualification before changing default'
    save()
raise SystemExit(0 if d['pass'] else 1)
