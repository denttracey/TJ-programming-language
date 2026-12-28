#!/usr/bin/env python3
"""Profile the same frozen compiler workload with matched worker admission.
Instrumented counters are not wall-clock speed measurements. Require exact IR.
"""
import argparse, hashlib, json, os, pathlib, platform, re, subprocess, tempfile
P=pathlib.Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('baseline',type=P);p.add_argument('candidate',type=P)
p.add_argument('--source-tree',type=P,required=True);p.add_argument('--report-json',type=P,required=True)
p.add_argument('--workers',nargs='+',choices=['1','2','4'],default=['1','4'])
p.add_argument('--budget-mib',type=int,default=2048);p.add_argument('--ablations',action='store_true');a=p.parse_args()
root=a.source_tree.resolve(strict=True);src=root/'selfhost/compiler_driver.tj';report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
compilers=[a.baseline.resolve(strict=True),a.candidate.resolve(strict=True)]
env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
env.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_FAST_WRITER='0',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_RAW_REF_INDEX='0',TJ_COMPILER_RAW_FORMAT_SPAN='0',TJ_GC_MODE='full',TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mib),TJ_COMPILER_WORKER_TRACE='1',TJ_RUNTIME_PROFILE='1')
d={'platform':platform.platform(),'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'settings':{k:v for k,v in env.items() if k.startswith('TJ_')},'compilers':[str(c) for c in compilers],'runs':[],'pass':False}
def save():report.write_text(json.dumps(d,indent=2)+'\n')
with tempfile.TemporaryDirectory(prefix='tj-r7-lock-profile-') as td:
    out=P(td)/'profile.ll'
    def run(i,w,mode,extra):
        out.unlink(missing_ok=True)
        e=dict(env,TJ_COMPILER_WORKERS=w,**extra)
        r=subprocess.run([str(compilers[i]),'emit-ir',str(src),'-O3','-o',str(out)],cwd=root,env=e,capture_output=True,text=True,timeout=300)
        log=r.stdout+r.stderr
        stats={m[0]:{'calls':int(m[1]),'total_ns':int(m[2]),'contended':int(m[3])} for m in re.findall(r'TJ profile (\w+) calls=(\d+) total_ns=(\d+) contended=(\d+)',log)}
        alloc=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',log)
        local=re.search(r'TJ compiler local cache: int_hits=(\d+) text_hits=(\d+)',log)
        lanes=[int(x) for x in re.findall(r'TJ compiler lowering wave lanes=(\d+)',log)]
        row={'revision':i,'workers_requested':int(w),'mode':mode,'exit':r.returncode,'sha256':hashlib.sha256(out.read_bytes()).hexdigest() if r.returncode==0 and out.is_file() else None,'max_lowering_lanes':max(lanes,default=1),'profile':stats,'requests':int(alloc[1]) if alloc else None,'payload_bytes':int(alloc[2]) if alloc else None,'local_cache_hits':{'integer':int(local[1]),'text':int(local[2])} if local else None,'log':log}
        d['runs'].append(row);save();print(i,w,mode,row['exit'],row['max_lowering_lanes'],row['requests'],flush=True)
    for w in a.workers:
        for i in range(2):run(i,w,'default',{})
    if a.ablations and '4' in a.workers:
        run(1,'4','cache-off',{'TJ_COMPILER_R7_LOCAL_CACHE':'0'})
        run(1,'4','lane-slabs',{'TJ_COMPILER_R7_LANE_SLABS':'1'})
        run(1,'4','persistent-arenas',{'TJ_COMPILER_PERSISTENT_ARENAS':'1'})
    d['pass']=all(r['exit']==0 and r['sha256'] and r['requests'] is not None and 'runtime_reader_wait' in r['profile'] and (r['workers_requested']==1 or r['max_lowering_lanes']>=2) for r in d['runs']) and len({r['sha256'] for r in d['runs']})==1
    save()
raise SystemExit(0 if d['pass'] else 1)
