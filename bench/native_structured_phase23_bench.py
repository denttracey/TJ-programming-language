#!/usr/bin/env python3
"""Same program, linker settings and workload; toggle structured lowering only."""
import os, pathlib, re, statistics, subprocess, sys, tempfile, time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base.update(TJ_DISABLE_NATIVE_OPT='0',TJ_DISABLE_NATIVE_TYPES='0',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_SCALAR_REPLACE='1',TJ_INTERPROCEDURAL_ESCAPE='0',TJ_UNIFIED_RUNTIME='0')
source='bench/native_structured_phase23.tj'
expected=str(sum(4*i+2 for i in range(20000)))
def run(args, env):
    p=subprocess.run([str(x) for x in args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,check=True,timeout=180)
    return p.stdout.strip()
with tempfile.TemporaryDirectory(prefix='tj-phase23-bench-') as tmp:
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        data={m:{'emit':[],'run':[]} for m in ('0','1')}
        paths={m:pathlib.Path(tmp)/('app'+m) for m in data}
        for iteration in range(5):
            for mode in (('0','1') if iteration%2==0 else ('1','0')):
                env=dict(base,TJ_STRUCTURED_IR=mode); ll=paths[mode].with_suffix('.ll')
                start=time.perf_counter(); run([compiler,'emit-ir',source,'-o',ll],env); data[mode]['emit'].append((time.perf_counter()-start)*1000)
                ir=ll.read_text(); assert ('; TJ structured body' in ir)==(mode=='1'),(compiler,mode)
                data[mode]['ir_bytes']=ll.stat().st_size
                data[mode]['roots']=len(re.findall(r'getelementptr ptr, ptr %sir.gc.roots, i64 ',ir))
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,paths[mode],'-O3'],base)
                data[mode]['executable_bytes']=paths[mode].stat().st_size
        for mode in data:
            assert run([paths[mode]],base)==expected
        for iteration in range(7):
            for mode in (('0','1') if iteration%2==0 else ('1','0')):
                start=time.perf_counter(); result=run([paths[mode]],base); data[mode]['run'].append((time.perf_counter()-start)*1000)
                assert result==expected,(compiler,mode,result,expected)
        for mode,d in data.items():
            print(f'{compiler} structured={mode} checksum={expected} iterations=20000 median_emit_ms={statistics.median(d["emit"]):.3f} median_run_ms={statistics.median(d["run"]):.3f} ir_bytes={d["ir_bytes"]} executable_bytes={d["executable_bytes"]} explicit_managed_root_sites={d["roots"]}',flush=True)
print('Managed structured IR equivalent-work benchmark: PASS')
