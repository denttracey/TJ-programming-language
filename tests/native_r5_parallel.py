#!/usr/bin/env python3
"""Same frozen input across serial/parallel worker settings; record all results.
No speed claim unless paired repeated trials demonstrate it. Fail closed on IR drift.
"""
import argparse, hashlib, json, os, pathlib, platform, re, statistics, subprocess, tempfile, time
P=pathlib.Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('baseline',type=P);p.add_argument('candidate',type=P);p.add_argument('--source-tree',required=True,type=P);p.add_argument('--source',default='selfhost/compiler_driver.tj');p.add_argument('--trials',type=int,default=2);p.add_argument('--workers',nargs='+',default=['1','2','4']);p.add_argument('--budget-mib',type=int,default=2048);p.add_argument('--timeout',type=int,default=180);p.add_argument('--report-json',required=True,type=P);a=p.parse_args()
assert a.trials>0 and a.workers and all(x in ('1','2','4','6','8','auto') for x in a.workers)
root=a.source_tree.resolve(strict=True);src=(root/a.source).resolve(strict=True);cs=[a.baseline.resolve(strict=True),a.candidate.resolve(strict=True)];report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
base={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};base.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_FAST_WRITER='0',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_RAW_REF_INDEX='0',TJ_COMPILER_RAW_FORMAT_SPAN='0',TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mib),TJ_GC_MODE='full',TJ_COMPILER_DYNAMIC_WORKERS='1')
d={'platform':platform.platform(),'source':str(src),'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'compilers':[str(c) for c in cs],'trials_per_setting':a.trials,'runs':[],'pass':False}
def save():report.write_text(json.dumps(d,indent=2)+'\n')
with tempfile.TemporaryDirectory(prefix='tj-r5-parallel-') as td:
    out=P(td)/'out.ll'
    def run(i,w,n,trace=False,balanced='1',gc='full'):
        out.unlink(missing_ok=True);env=dict(base,TJ_COMPILER_WORKERS=w,TJ_COMPILER_BALANCED_IR=balanced,TJ_GC_MODE=gc)
        if trace:env.update(TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1')
        cmd=(['/usr/bin/time','-l'] if platform.system()=='Darwin' else ['/usr/bin/time','-f','TJ peak RSS KiB: %M'])+[str(cs[i]),'emit-ir',str(src),'-O3','-o',str(out)]
        start=time.monotonic();row={'revision':i,'workers':w,'trial':n,'trace':trace,'balanced':balanced,'gc':gc}
        try:
            r=subprocess.run(cmd,cwd=root,env=env,capture_output=True,text=True,timeout=a.timeout);log=r.stdout+r.stderr;row['exit']=r.returncode
        except subprocess.TimeoutExpired as e:
            row['exit']=124;log=(e.stderr or b'').decode(errors='replace') if isinstance(e.stderr,bytes) else (e.stderr or '')
        row['seconds']=time.monotonic()-start;row['sha256']=hashlib.sha256(out.read_bytes()).hexdigest() if row['exit']==0 and out.is_file() else None
        peak=re.search(r'(\d+)\s+maximum resident set size',log) if platform.system()=='Darwin' else re.search(r'TJ peak RSS KiB: (\d+)',log)
        row['peak_rss_bytes']=int(peak[1])*(1 if platform.system()=='Darwin' else 1024) if peak else None
        row['admitted']=[int(x) for x in re.findall(r'TJ compiler [^\n]*?workers=(\d+)',log)];row['pool']=[int(x) for x in re.findall(r'TJ pool workers=(\d+)',log)];row['lanes']=[int(x) for x in re.findall(r'TJ compiler lowering wave lanes=(\d+)',log)]
        if trace or row['exit']:row['log']=log
        d['runs'].append(row);save();print(i,w,n,gc,balanced,'trace' if trace else 'timed',row['exit'],round(row['seconds'],3),flush=True)
    settings=[(i,w) for w in a.workers for i in range(2)]
    for n in range(a.trials):
        for i,w in settings if n%2==0 else reversed(settings):run(i,w,n+1)
    for w in a.workers:
        if w!='1':run(1,w,0,True);run(1,w,0,True,'0','generational')
    d['medians']={f'{i}/{w}':{'seconds':statistics.median(x['seconds'] for x in d['runs'] if x['revision']==i and x['workers']==w and not x['trace']),'peak_rss_bytes':statistics.median(x['peak_rss_bytes'] for x in d['runs'] if x['revision']==i and x['workers']==w and not x['trace'] and x['peak_rss_bytes'] is not None) if any(x['revision']==i and x['workers']==w and not x['trace'] and x['peak_rss_bytes'] is not None for x in d['runs']) else None} for i,w in settings}
    d['parallel_observed']=any(max(x['pool'],default=0)>=2 and max(x['lanes'],default=0)>=2 for x in d['runs'] if x['trace'])
    d['pass']=all(x['exit']==0 and x['sha256'] and x['peak_rss_bytes'] is not None for x in d['runs']) and len({x['sha256'] for x in d['runs']})==1 and (d['parallel_observed'] or a.workers==['1'])
    save()
raise SystemExit(0 if d['pass'] else 1)
