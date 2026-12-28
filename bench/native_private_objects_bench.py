#!/usr/bin/env python3
"""Ablation: change only TJ_PRIVATE_OBJECTS. Verify checksum, IR and timing."""
import os,pathlib,re,statistics,subprocess,sys,tempfile,time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
config=dict(base,TJ_STRUCTURED_IR='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_SCALAR_REPLACE='1',TJ_INTERPROCEDURAL_ESCAPE='1')
N=100000
# p.x=n+4, replaced a element=n+7, other=n+1 or n+2, c.n=m[2]=n+2
expected=str(sum(5*(i%251)+ (17 if i%2==0 else 16) for i in range(N)))
def run(args,env):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name): return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
with tempfile.TemporaryDirectory(prefix='tj-private-bench-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        samples={m:{'emit':[],'run':[]} for m in ('0','1')}
        for trial in range(5):
            for m in ('01' if trial%2==0 else '10'):
                ll,exe=d/('bench'+m+'.ll'),d/('bench'+m)
                env=dict(config,TJ_PRIVATE_OBJECTS=m)
                start=time.perf_counter();run([compiler,'emit-ir','bench/native_private_objects.tj','-o',ll],env);samples[m]['emit'].append((time.perf_counter()-start)*1000)
                probe=body(ll.read_text(),'privateProbe')
                for token in ('@tj_struct_fixed(','@tj_array_fixed(','@tj_map_fixed'):
                    assert (token in probe)==(m=='0'),(compiler,m,token,probe)
                assert ('icmp ult i64' in probe)==(m=='1')
                samples[m]['allocation_sites']=sum(probe.count(t) for t in ('@tj_struct_fixed(','@tj_array_fixed(','@tj_map_fixed','@tj_int('))
                samples[m]['root_stores']=probe.count('store ptr')
                samples[m]['ir_bytes']=ll.stat().st_size
                if trial==4:
                    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],base)
                    samples[m]['binary_bytes']=exe.stat().st_size
        for trial in range(10):
            for m in ('01' if trial%2==0 else '10'):
                start=time.perf_counter();actual=run([d/('bench'+m)],base);ms=(time.perf_counter()-start)*1000
                assert actual==expected,(compiler,m,actual,expected)
                if trial:samples[m]['run'].append(ms)
        for m,s in samples.items():
            print(f'{compiler} private={m} checksum={expected} iterations={N} median_emit_ms={statistics.median(s["emit"]):.3f} median_run_ms={statistics.median(s["run"]):.3f} allocation_sites={s["allocation_sites"]} root_stores={s["root_stores"]} ir_bytes={s["ir_bytes"]} executable_bytes={s["binary_bytes"]}',flush=True)
print('Private object equivalent-work benchmark: PASS')
