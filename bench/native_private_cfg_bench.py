#!/usr/bin/env python3
"""Equivalent-work CFG allocation ablation, with dynamic allocation counters."""
import os,pathlib,re,statistics,subprocess,sys,tempfile,time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
config=dict(base,TJ_STRUCTURED_IR='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_SCALAR_REPLACE='1',TJ_INTERPROCEDURAL_ESCAPE='1')
N=100000
# fields sum n+7, array sum 3n+3 plus delta 7-index
expected=str(sum(4*(i%251)+17-i%3 for i in range(N)))
def run(args,env):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.stdout}\n{p.stderr}')
    return p.stdout.strip(),p.stderr
def body(ir,name): return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
with tempfile.TemporaryDirectory(prefix='tj-cfg-bench-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        samples={m:{'emit':[],'run':[]} for m in ('0','1')}
        for trial in range(5):
            for m in ('01' if trial%2==0 else '10'):
                ll,exe=d/('bench'+m+'.ll'),d/('bench'+m)
                env=dict(config,TJ_PRIVATE_OBJECTS=m)
                start=time.perf_counter();run([compiler,'emit-ir','bench/native_private_cfg.tj','-o',ll],env);samples[m]['emit'].append((time.perf_counter()-start)*1000)
                probe=body(ll.read_text(),'cfgProbe')
                assert ('@tj_array_int_fixed(' in probe)==(m=='0'),(compiler,m,probe)
                assert probe.count('@tj_struct_direct(')==1 and '@tj_struct_fixed(' not in probe and '@tj_array_fixed(' not in probe,(compiler,m,probe)
                assert ('@tj_struct_direct(' in probe.split('sir.b1:')[0])==(m=='0'),(compiler,m,probe)
                samples[m]['allocation_sites']=sum(probe.count(t) for t in ('@tj_struct_direct(','@tj_array_int_fixed(','@tj_int('))
                samples[m]['ir_bytes']=ll.stat().st_size
                if trial==4:
                    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],base)
                    samples[m]['binary_bytes']=exe.stat().st_size
        for trial in range(8):
            for m in ('01' if trial%2==0 else '10'):
                start=time.perf_counter();actual,_=run([d/('bench'+m)],base);ms=(time.perf_counter()-start)*1000
                assert actual==expected,(compiler,m,actual,expected)
                if trial:samples[m]['run'].append(ms)
        for m,s in samples.items():
            actual,err=run([d/('bench'+m)],dict(base,TJ_RUNTIME_PROFILE='1'))
            assert actual==expected,(compiler,m,actual,expected)
            match=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',err)
            # Old nonparallel runtime configurations do not enable profiling.
            requests,bytes_=map(int,match.groups()) if match else (-1,-1)
            print(f'{compiler} cfg_private={m} checksum={expected} iterations={N} median_emit_ms={statistics.median(s["emit"]):.3f} median_run_ms={statistics.median(s["run"]):.3f} allocation_sites={s["allocation_sites"]} requests={requests} requested_payload_bytes={bytes_} ir_bytes={s["ir_bytes"]} executable_bytes={s["binary_bytes"]}',flush=True)
            s['requests']=requests
        if all(s['requests']>=0 for s in samples.values()):
            assert samples['1']['requests']<samples['0']['requests'],samples
print('Private CFG equivalent-work benchmark: PASS')
