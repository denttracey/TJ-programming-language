#!/usr/bin/env python3
"""Equivalent work; isolate the new call passes from other compiler flags."""
import os,pathlib,re,statistics,subprocess,sys,tempfile,time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
config=dict(base,TJ_STRUCTURED_IR='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_SCALAR_REPLACE='1',TJ_INTERPROCEDURAL_ESCAPE='1')
expected=str(sum((i%251+1)*11+5+11 for i in range(20000)))
def run(args,env):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name): return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
with tempfile.TemporaryDirectory(prefix='tj-call-bench-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        sample={m:{'emit':[],'run':[]} for m in ('0','1')}
        for trial in range(3):
            for m in ('01' if trial%2==0 else '10'):
                ll,exe=d/('bench'+m+'.ll'),d/('bench'+m)
                env=dict(config,TJ_CALL_CONSTANTS=m,TJ_CALL_SPECIALIZE=m,TJ_CALL_INLINE=m)
                start=time.perf_counter();run([compiler,'emit-ir','bench/native_call_opt.tj','-o',ll],env);sample[m]['emit'].append((time.perf_counter()-start)*1000)
                text=ll.read_text();private=body(text,'privateArray');probe=body(text,'probe')
                assert ('@tj_array_fixed(' in private)==(m=='0'),(compiler,m,'array allocation')
                assert ('@tj_fn_scale(' in probe)==(m=='0'),(compiler,m,'specialization')
                sample[m]['ir_bytes']=ll.stat().st_size
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],base)
                sample[m]['binary_bytes']=exe.stat().st_size
        for trial in range(8):
            for m in ('01' if trial%2==0 else '10'):
                start=time.perf_counter();actual=run([d/('bench'+m)],base);ms=(time.perf_counter()-start)*1000
                assert actual==expected,(compiler,m,actual,expected)
                if trial: sample[m]['run'].append(ms)
        for m,s in sample.items():
            print(f'{compiler} calls={m} checksum={expected} iterations=20000 median_emit_ms={statistics.median(s["emit"]):.3f} median_run_ms={statistics.median(s["run"]):.3f} ir_bytes={s["ir_bytes"]} executable_bytes={s["binary_bytes"]}',flush=True)
print('Scalar call optimization equivalent-work benchmark: PASS')
