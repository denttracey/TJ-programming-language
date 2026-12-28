#!/usr/bin/env python3
"""Controlled scalar regression test: same compiler, runtime and source; three policies."""
import argparse,hashlib,json,os,pathlib,platform,resource,statistics,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[1];os.chdir(ROOT)
P=argparse.ArgumentParser(description=__doc__);P.add_argument('compiler');P.add_argument('--trials',type=int,default=9);P.add_argument('--iterations',type=int,default=3000000);P.add_argument('--report-json',type=pathlib.Path);a=P.parse_args()
assert 3<=a.trials<=20 and 1<=a.iterations<=30000000
cc=pathlib.Path(a.compiler).resolve(strict=True);src=ROOT/'bench/scoreboard/scalar.tj'
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1')
expected=sum(i//7+i%13-i//31 for i in range(a.iterations))
report={'platform':platform.platform(),'compiler_sha256':hashlib.sha256(cc.read_bytes()).hexdigest(),'runtime_sha256':hashlib.sha256((ROOT/'runtime/tj_runtime.c').read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'iterations':a.iterations,'checksum':expected,'variants':[]}
with tempfile.TemporaryDirectory(prefix='tj-scalar-poll-') as td:
    d=pathlib.Path(td);exes=[]
    for name,typed,poll in [('default','0','1'),('expanded_reference','1','0'),('expanded_coalesced','1','1')]:
        ll=d/(name+'.ll');exe=d/name;exes.append(exe)
        subprocess.run([str(cc),'emit-ir',str(src),'-O2','-o',str(ll)],env=dict(base,TJ_COMPILER_EXTENDED_TYPED=typed,TJ_COMPILER_COALESCE_POLLS=poll),check=True,capture_output=True,timeout=180)
        ir=ll.read_bytes()
        subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(ll),str(exe),'-O2'],env=base,check=True,capture_output=True,timeout=180)
        report['variants'].append(dict(name=name,ir_sha256=hashlib.sha256(ir).hexdigest(),poll_calls=ir.count(b'call void @tj_gc_poll()'),trials_ms=[],cpu_ms=[]))
    assert report['variants'][2]['poll_calls']==report['variants'][1]['poll_calls']-1,'expected one proven redundant loop poll'
    def measure(i,record=True):
        t=time.perf_counter();u=resource.getrusage(resource.RUSAGE_CHILDREN)
        p=subprocess.run([str(exes[i]),str(a.iterations)],env=dict(base,TJ_ENABLE_FIBERS='0',TJ_GC_MODE='generational'),check=True,capture_output=True,timeout=180)
        dt=(time.perf_counter()-t)*1000;v=resource.getrusage(resource.RUSAGE_CHILDREN)
        assert p.stdout.strip()==str(expected).encode(),(i,p.stdout)
        if record:
            report['variants'][i]['trials_ms'].append(dt);report['variants'][i]['cpu_ms'].append(1000*(v.ru_utime+v.ru_stime-u.ru_utime-u.ru_stime))
    for i in range(3):measure(i,False)
    for t in range(a.trials):
        for i in ((0,1,2) if t%2==0 else (2,1,0)):measure(i)
for v in report['variants']:
    v['median_ms']=statistics.median(v['trials_ms']);v['median_cpu_ms']=statistics.median(v['cpu_ms'])
    print(f"{v['name']}: {v['median_ms']:.3f} ms wall; {v['median_cpu_ms']:.3f} ms CPU; poll calls={v['poll_calls']}; checksum={expected}")
if a.report_json:a.report_json.write_text(json.dumps(report,indent=2)+'\n')
print('Scalar poll equal-work and structural qualification: PASS (timing thresholds are not assumed)')
