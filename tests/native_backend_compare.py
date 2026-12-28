#!/usr/bin/env python3
"""Alternating native revision benchmark with matched source/runtime and checksums."""
import argparse,hashlib,json,os,pathlib,platform,statistics,tempfile,time
from native_web import ROOT,ENV,run,build
from native_web_load import benchmark
P=argparse.ArgumentParser(description=__doc__)
P.add_argument('old');P.add_argument('new');P.add_argument('--trials',type=int,default=5)
P.add_argument('--scalar',type=int,default=3000000);P.add_argument('--churn',type=int,default=200000)
P.add_argument('--clients',type=int,default=16);P.add_argument('--requests',type=int,default=25);P.add_argument('--waves',type=int,default=8)
P.add_argument('--extended-typed',action='store_true',help='Enable expanded typed compilation on both revisions')
P.add_argument('--ablate-extended-typed',action='store_true',help='Compile old with default and new with expanded typed lowering')
P.add_argument('--report-json',type=pathlib.Path);a=P.parse_args()
assert 3<=a.trials<=10 and 1<=a.scalar<=30000000 and 256<=a.churn<=10000000 and 1<=a.clients<=128 and 1<=a.requests<=100 and 1<=a.waves<=100
compilers=[pathlib.Path(c).resolve(strict=True) for c in (a.old,a.new)];src=ROOT/'bench/scoreboard'
env=dict(ENV,TJ_ENABLE_FIBERS='0',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_POOL_INITIAL_WORKERS='4')
result={'platform':platform.platform(),'compiler_sha256':[hashlib.sha256(c.read_bytes()).hexdigest() for c in compilers],'compilers':[str(c) for c in compilers],'profile':'-O2','runtime_sha256':hashlib.sha256((ROOT/'runtime/tj_runtime.c').read_bytes()).hexdigest(),'sources':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in src.glob('*.tj')},'parameters':{k:v for k,v in vars(a).items() if k not in ('old','new','report_json')},'workloads':{}}
with tempfile.TemporaryDirectory(prefix='tj-native-revision-') as td:
    for workload,n in [('scalar',a.scalar),('churn',a.churn),('http',None)]:
        exes=[pathlib.Path(td)/f'{workload}-{i}' for i in range(2)]
        for i,(cc,exe) in enumerate(zip(compilers,exes)):
            expanded=a.extended_typed or (a.ablate_extended_typed and i==1)
            run([cc,'build',src/(workload+'.tj'),'-O2','-o',exe],env=dict(ENV,TJ_COMPILER_EXTENDED_TYPED='1' if expanded else '0'))
        if n is not None:
            expected=sum(i//7+i%13-i//31 for i in range(n)) if workload=='scalar' else 2*n*(n-1)+7*n
            def measure(exe):
                t=time.perf_counter();p=run([exe,str(n)],env=env,timeout=180);elapsed=(time.perf_counter()-t)*1000
                assert p.stdout.strip()==str(expected).encode(),(exe,p.stdout,expected);return elapsed
        else:
            expected=a.clients*a.requests*a.waves
            def measure(exe):
                r=benchmark(exe,a.clients,a.requests,a.clients,'0',a.waves);assert r[0]==expected;return r[2]
        for exe in exes:measure(exe)
        trials=[[],[]]
        for t in range(a.trials):
            for i in ((0,1) if t%2==0 else (1,0)):
                trials[i].append(measure(exes[i]))
        med=[statistics.median(x) for x in trials];units='req/s' if n is None else 'ms'
        result['workloads'][workload]={'trials':trials,'median':med,'units':units,'verified_checksum_or_requests':expected,'native_binary_sha256':[hashlib.sha256(x.read_bytes()).hexdigest() for x in exes]}
        print(f'{workload}: previous={med[0]:.3f} {units}; new={med[1]:.3f} {units}; verified={expected}',flush=True)
if a.report_json:a.report_json.write_text(json.dumps(result,indent=2)+'\n')
print('Native revision equal-work benchmark: PASS')
