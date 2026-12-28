#!/usr/bin/env python3
"""Equal recursive workloads; vary only interprocedural scalar-box promotion."""
import os, pathlib, re, statistics, subprocess, sys, tempfile, time
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
config = dict(base, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1', TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE='1', TJ_UNIFIED_RUNTIME='1', TJ_STRUCTURED_IR='0')
source = 'bench/native_recursive_escape.tj'
def run(args, env):
    return subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, check=True, timeout=180).stdout.strip()
with tempfile.TemporaryDirectory(prefix='tj-recursive-escape-bench-') as d:
    for compiler in sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']:
        samples={m:{'emit':[],'runtime':[]} for m in ('0','1')}
        paths={m:pathlib.Path(d)/('probe'+m) for m in samples}
        for i in range(5):
            for mode in ('01' if i%2==0 else '10'):
                exe=paths[mode]; ir=exe.with_suffix('.ll')
                start=time.perf_counter()
                run([compiler,'emit-ir',source,'-o',ir],dict(config,TJ_INTERPROCEDURAL_ESCAPE=mode))
                samples[mode]['emit'].append((time.perf_counter()-start)*1000)
                body=re.search(r'define i1 @tj_fn_probe\([^\n]*\) \{\n(.*?)\n\}',ir.read_text(),re.S).group(1)
                assert body.count('call void @tj_scalar_stack_int(')==int(mode=='1'), (compiler, mode, body)
                assert body.count('call ptr @tj_int(')==int(mode=='0'), (compiler, mode, body)
                samples[mode]['ir_bytes']=ir.stat().st_size
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ir,exe,'-O3'],base)
        for i in range(8):
            for mode in ('01' if i%2==0 else '10'):
                start=time.perf_counter(); result=run([paths[mode]],base); elapsed=(time.perf_counter()-start)*1000
                assert result=='2500', (compiler,mode,result)
                if i: samples[mode]['runtime'].append(elapsed)
        for mode,s in samples.items():
            print(f'{compiler} escape={mode} checksum=2500 iterations=20000 median_emit_ms={statistics.median(s["emit"]):.3f} median_run_ms={statistics.median(s["runtime"]):.3f} ir_bytes={s["ir_bytes"]}',flush=True)
print('Recursive escape equivalent-work benchmark: PASS')
