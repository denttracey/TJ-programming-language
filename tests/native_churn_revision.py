#!/usr/bin/env python3
"""Cross the two compiler revisions with the two C runtimes on the exact
scoreboard churn workload. Separate timing/RSS trials from GC/site profiles.
All four binaries must produce the same checksum. No speed threshold is set.
"""
import argparse, hashlib, itertools, json, os, platform, re, statistics, subprocess, tempfile, time
from pathlib import Path
from native_compilation_profile import metrics
ROOT=Path(__file__).resolve().parents[1]

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('old_compiler',type=Path);p.add_argument('new_compiler',type=Path)
    p.add_argument('--baseline-runtime',required=True,type=Path)
    p.add_argument('--trials',type=int,default=7);p.add_argument('--count',type=int,default=200000)
    p.add_argument('--gc',nargs='+',choices=['full','generational'],default=['full','generational'])
    p.add_argument('--report-json',type=Path,required=True)
    a=p.parse_args()
    if a.trials<1 or a.count<256: p.error('positive trials and count >=256 required')
    cc=[x.resolve(strict=True) for x in (a.old_compiler,a.new_compiler)]
    rt=[a.baseline_runtime.resolve(strict=True),ROOT/'runtime/tj_runtime.c']
    src=ROOT/'bench/scoreboard/churn.tj';expected=str(2*a.count*(a.count-1)+7*a.count)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
    env.update(TJ_PATH=str(ROOT),TJ_COMPILER_BACKEND='strict',TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1')
    report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    logdir=report.parent/(report.stem+'-logs');logdir.mkdir(exist_ok=True)
    results=dict(schema=1,platform=platform.platform(),source_sha256=sha(src),count=a.count,checksum=expected,
                 compilers=[dict(path=str(c),sha256=sha(c)) for c in cc],runtimes=[dict(path=str(r),sha256=sha(r)) for r in rt],rows=[],ir_hashes={},passed=False)
    def save(): report.write_text(json.dumps(results,indent=2)+'\n')
    def run(args,settings=env): return subprocess.run(list(map(str,args)),cwd=ROOT,env=settings,capture_output=True,text=True,check=True,timeout=180)
    with tempfile.TemporaryDirectory(prefix='tj-churn-revision-') as tmp:
        w=Path(tmp);exes={}
        for ci in range(2):
            ll=w/f'c{ci}.ll';run([cc[ci],'emit-ir',src,'-O2','-o',ll]);results['ir_hashes'][str(ci)]=sha(ll)
            for ri in range(2):
                exe=w/f'c{ci}-r{ri}';run(['sh',ROOT/'dist/scripts/link-native.sh',rt[ri],ll,exe,'-O2']);exes[ci,ri]=exe
        for gc in a.gc:
            settings=dict(env,TJ_GC_MODE=gc,TJ_GC_WORKERS='1',TJ_GC_NURSERY_BYTES='33554432')
            cells={key:dict(compiler=key[0],runtime=key[1],collector=gc,trials=[],profile=None) for key in exes}
            results['rows']+=list(cells.values());save()
            for exe in exes.values(): assert run([exe,a.count],settings).stdout.strip()==expected
            keys=list(exes)
            for trial in range(a.trials):
                order=keys[trial%4:]+keys[:trial%4]
                if trial%2: order.reverse()
                for key in order:
                    mac=platform.system()=='Darwin';t=time.monotonic()
                    r=run(['/usr/bin/time','-l' if mac else '-v',exes[key],a.count],settings);wall=time.monotonic()-t
                    assert r.stdout.strip()==expected
                    rss=re.search(r'(\d+)\s+maximum resident set size' if mac else r'Maximum resident set size \(kbytes\):\s*(\d+)',r.stderr)
                    assert rss,r.stderr
                    cells[key]['trials'].append(dict(wall_seconds=wall,peak_rss_bytes=int(rss[1])*(1 if mac else 1024)))
                save()
            for key in keys:
                r=run([exes[key],a.count],dict(settings,TJ_RUNTIME_PROFILE='1',TJ_ALLOC_SITE_PROFILE='1'));assert r.stdout.strip()==expected
                profile=metrics(r.stderr);assert profile,r.stderr[-4000:]
                profile['sites']=[dict(function=f,requests=int(n),bytes=int(b)) for f,n,b in re.findall(r'^TJ alloc site line=\d+ function=(\w+) requests=(\d+) bytes=(\d+)$',r.stderr,re.M)]
                cells[key]['profile']=profile;cells[key]['median']={k:statistics.median(t[k] for t in cells[key]['trials']) for k in ('wall_seconds','peak_rss_bytes')}
                (logdir/f'{gc}-{key[0]}-{key[1]}.log').write_text(r.stderr)
                print(gc,key,cells[key]['median'],{k:v for k,v in profile.items() if k!='sites'},flush=True);save()
    results['passed']=True;save();return 0
if __name__=='__main__':raise SystemExit(main())
