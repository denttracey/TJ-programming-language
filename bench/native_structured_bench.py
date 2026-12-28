#!/usr/bin/env python3
"""Isolate structured lowering (not linker optimization level)."""
import hashlib, os, pathlib, re, statistics, subprocess, sys, tempfile, time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base.update(TJ_DISABLE_NATIVE_OPT='0',TJ_DISABLE_NATIVE_TYPES='0',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_SCALAR_REPLACE='1',TJ_INTERPROCEDURAL_ESCAPE='0',TJ_UNIFIED_RUNTIME='0')
expected=str(sum((min(i%251,i%127)*2+max(i%251,i%127))*3-max(i%251,i%127) for i in range(1000000)))
def call(args,env):
    return subprocess.run([str(x) for x in args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,check=True,timeout=180).stdout.strip()
with tempfile.TemporaryDirectory(prefix='tj-structured-bench-') as tmp:
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        timings={m:[] for m in ('0','1')}; builds={m:[] for m in timings}; sizes={}; irsizes={}; instruction_counts={}
        paths={m:pathlib.Path(tmp)/('bench'+m) for m in timings}
        for iteration in range(3):
            for mode in (('0','1') if iteration%2==0 else ('1','0')):
                env=dict(base,TJ_STRUCTURED_IR=mode); ll=paths[mode].with_suffix('.ll')
                start=time.perf_counter(); call([compiler,'emit-ir','bench/native_structured_ir.tj','-o',ll],env); builds[mode].append((time.perf_counter()-start)*1000)
                text=ll.read_text(); body=re.search(r'^define [^\n]*@tj_fn_step\([^\n]*\) \{\n(.*?)^\}',text,re.M|re.S)[1]
                assert ('%sir.v' in body)==(mode=='1'),(compiler,mode)
                instruction_counts[mode]=sum(s.startswith('  ') and not s.strip().startswith(';') for s in body.splitlines())
                irsizes[mode]=ll.stat().st_size
                call(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,paths[mode],'-O3'],base)
                sizes[mode]=paths[mode].stat().st_size
        for mode in timings:
            assert call([paths[mode]],base)==expected
        for iteration in range(7):
            for mode in (('0','1') if iteration%2==0 else ('1','0')):
                start=time.perf_counter(); output=call([paths[mode]],base); timings[mode].append((time.perf_counter()-start)*1000)
                assert output==expected,(compiler,mode,output,expected)
        for mode in timings:
            print(f'{compiler} structured={mode} checksum={expected} iterations=1000000 median_emit_ms={statistics.median(builds[mode]):.3f} median_run_ms={statistics.median(timings[mode]):.3f} step_ir_instructions={instruction_counts[mode]} ir_bytes={irsizes[mode]} executable_bytes={sizes[mode]}',flush=True)
print('Structured IR equivalent-work benchmark: PASS')
