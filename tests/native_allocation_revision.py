#!/usr/bin/env python3
"""Compare bootstrapped native compiler revisions using a frozen source tree.
Untimed allocation profiling is separate from paired emission timings."""
import argparse, hashlib, json, os, pathlib, platform, re, statistics, subprocess, tempfile, time
P=pathlib.Path
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('baseline',type=P);a.add_argument('candidate',type=P);a.add_argument('--source-tree',type=P,required=True);a.add_argument('--source',default='selfhost/compiler_driver.tj');a.add_argument('--trials',type=int,default=3);a.add_argument('--report-json',type=P,required=True);a.add_argument('--raw-ref-index',choices=['0','1','default'],default='default');a.add_argument('--raw-format-span',choices=['0','1','default'],default='default');a.add_argument('--require-equal-ir',action='store_true');a.add_argument('--peak-rss',action='store_true');a=a.parse_args()
    assert a.trials>0
    root=a.source_tree.resolve(strict=True);src=(root/a.source).resolve(strict=True);compilers=[a.baseline.resolve(strict=True),a.candidate.resolve(strict=True)];report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_FAST_WRITER='0',TJ_COMPILER_WORKERS='1',TJ_GC_MODE='full')
    if a.raw_ref_index!='default':env['TJ_COMPILER_RAW_REF_INDEX']=a.raw_ref_index
    if a.raw_format_span!='default':env['TJ_COMPILER_RAW_FORMAT_SPAN']=a.raw_format_span
    d={'platform':platform.platform(),'source':str(src),'source_sha256':sha(src),'compilers':[{'path':str(c),'sha256':sha(c)} for c in compilers],'settings':{k:v for k,v in env.items() if k.startswith('TJ_')},'trials':[],'profiles':[]}
    def save():report.write_text(json.dumps(d,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-revision-alloc-') as temp:
        ll=P(temp)/'program.ll'
        def run(i,profile=False):
            ll.unlink(missing_ok=True);settings=dict(env);settings.update({'TJ_ALLOC_SITE_PROFILE':'1'} if profile else {})
            cmd=[str(compilers[i]),'emit-ir',str(src),'-O3','-o',str(ll)]
            if a.peak_rss:cmd=(['/usr/bin/time','-l'] if platform.system()=='Darwin' else ['/usr/bin/time','-f','TJ peak RSS KiB: %M'])+cmd
            start=time.monotonic();p=subprocess.run(cmd,cwd=root,env=settings,capture_output=True,text=True,timeout=300);wall=time.monotonic()-start
            log=p.stdout+p.stderr;match=re.search(r'TJ (?:GC allocations:|alloc site total)\s+requests=(\d+)\s+(?:requested_payload_bytes|bytes)=(\d+)',log)
            r={'revision':i,'exit':p.returncode,'wall_seconds':wall,'sha256':sha(ll) if p.returncode==0 and ll.exists() else None,'ir_bytes':ll.stat().st_size if ll.exists() else None}
            if a.peak_rss:
                peak=re.search(r'(\d+)\s+maximum resident set size',log) if platform.system()=='Darwin' else re.search(r'TJ peak RSS KiB: (\d+)',log)
                r['peak_rss_bytes']=int(peak[1])*(1 if platform.system()=='Darwin' else 1024) if peak else None
            if profile:r.update(requests=int(match[1]) if match else None,payload_bytes=int(match[2]) if match else None,log=log)
            elif p.returncode:r['log']=log
            return r
        for i in range(2):
            row=run(i,True);d['profiles'].append(row);save();print('profile',i,row['exit'],row['requests'],row['payload_bytes'],flush=True)
        for n in range(a.trials):
            for i in ((0,1) if n%2==0 else (1,0)):
                row=run(i);row['trial']=n+1;d['trials'].append(row);save();print('trial',n+1,i,row['exit'],round(row['wall_seconds'],3),flush=True)
        d['median_seconds']={str(i):statistics.median(r['wall_seconds'] for r in d['trials'] if r['revision']==i) for i in range(2)}
        d['deterministic_each_revision']=all(len({r['sha256'] for r in d['trials']+d['profiles'] if r['revision']==i})==1 for i in range(2));d['cross_revision_ir_equal']=len({r['sha256'] for r in d['trials']+d['profiles']})==1
        if a.peak_rss:
            d['median_peak_rss_bytes']={str(i):statistics.median(r['peak_rss_bytes'] for r in d['trials'] if r['revision']==i and r['peak_rss_bytes'] is not None) if any(r['revision']==i and r['peak_rss_bytes'] is not None for r in d['trials']) else None for i in range(2)}
        d['pass']=(not a.require_equal_ir or d['cross_revision_ir_equal']) and (not a.peak_rss or all(r['peak_rss_bytes'] is not None for r in d['trials'])) and d['deterministic_each_revision'] and all(r['exit']==0 and r['sha256'] for r in d['trials']+d['profiles']) and all(r['requests'] is not None for r in d['profiles']);save()
    return 0 if d['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
