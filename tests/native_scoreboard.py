#!/usr/bin/env python3
"""Three reproducible TJ -O2 / clang -O2 reference workloads; not a general language ranking."""
import argparse,hashlib,json,os,platform,statistics,subprocess,tempfile,time
from pathlib import Path
from native_web import ROOT,ENV,run,build
from native_web_load import benchmark

def main():
    ap=argparse.ArgumentParser();ap.add_argument('compiler',nargs='?',default='./tjc-stage2-rebuilt');ap.add_argument('--trials',type=int,default=3);ap.add_argument('--scalar',type=int,default=3000000);ap.add_argument('--churn',type=int,default=200000);ap.add_argument('--clients',type=int,default=16);ap.add_argument('--requests',type=int,default=25);ap.add_argument('--waves',type=int,default=8);ap.add_argument('--report-json',type=Path);a=ap.parse_args()
    if not(1<=a.trials<=10 and 256<=a.churn<=10000000 and 1<=a.scalar<=30000000 and 1<=a.clients<=128 and 1<=a.requests<=100 and 1<=a.waves<=100):ap.error('invalid benchmark dimensions')
    compiler=str(Path(a.compiler).resolve());clang=os.environ.get('CC','clang');src=ROOT/'bench/scoreboard'
    env=dict(ENV,TJ_ENABLE_FIBERS='0',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_POOL_INITIAL_WORKERS='4')
    result={'platform':platform.platform(),'clang':subprocess.check_output([clang,'--version'],text=True).splitlines()[0],'compiler_sha256':hashlib.sha256(Path(compiler).read_bytes()).hexdigest(),'profile':'-O2','parameters':{k:v for k,v in vars(a).items() if k not in ('report_json','compiler')},'sources':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in src.iterdir() if p.suffix in ('.c','.tj')},'workloads':{}}
    with tempfile.TemporaryDirectory(prefix='tj-scoreboard-') as t:
        for workload,n in [('scalar',a.scalar),('churn',a.churn),('http',None)]:
            c=Path(t)/'c';tj=Path(t)/'tj'
            run([clang,'-O2','-pthread',src/(workload+'.c'),'-o',c]);build(compiler,src/(workload+'.tj'),tj,'-O2')
            trials={'clang':[],'tj':[]}
            if n is not None:
                checksum=sum(i//7+i%13-i//31 for i in range(n)) if workload=='scalar' else 2*n*(n-1)+7*n
                def measure(exe):
                    start=time.perf_counter();p=run([exe,str(n)],env=env,timeout=180);seconds=time.perf_counter()-start
                    assert p.stdout.strip()==str(checksum).encode(),(exe,p.stdout,p.stderr,checksum)
                    return seconds*1000
            else:
                checksum=a.clients*a.requests*a.waves
                def measure(exe):
                    r=benchmark(exe,a.clients,a.requests,a.clients,'0',a.waves);assert r[0]==checksum;return r[2]
            for exe in (c,tj):measure(exe)
            for i in range(a.trials):
                pairs=[('clang',c),('tj',tj)];pairs=pairs if i%2==0 else pairs[::-1]
                for label,exe in pairs:trials[label].append(measure(exe))
            med={k:statistics.median(v) for k,v in trials.items()};units='req/s' if n is None else 'ms';ratio=(med['clang']/med['tj'] if n is None else med['tj']/med['clang'])
            result['workloads'][workload]={'verified_checksum_or_requests':checksum,'units':units,'trials':trials,'median':med,'clang_to_tj_performance_ratio':ratio}
            print(f'{workload}: clang={med["clang"]:.3f} {units}; TJ={med["tj"]:.3f} {units}; clang/TJ performance={ratio:.3f}x; verified={checksum}',flush=True)
    if a.report_json:a.report_json.write_text(json.dumps(result,indent=2)+'\n')
    print('Scoreboard: PASS (same checksums and HTTP response bodies; C uses manual free and a fixed-request parser)',flush=True)
if __name__=='__main__':main()
