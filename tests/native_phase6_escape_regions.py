#!/usr/bin/env python3
"""Traced array promotion and cross-CFG identical edge proofs."""
import os, pathlib, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
fixture='examples/native_phase6_escape_regions_test.tj'
def run(args,env=base):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
count=0
with tempfile.TemporaryDirectory() as tmp:
    ll,exe=pathlib.Path(tmp)/'region.ll',pathlib.Path(tmp)/'region'
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for profile in ('-O0','-O3','proof'):
            flags=[] if profile=='proof' else [profile]
            env=dict(base,TJ_STRUCTURED_IR='1',TJ_PRECISE_ROOTS='1',TJ_SCALAR_REPLACE='1',TJ_PRIVATE_OBJECTS='0') if profile=='proof' else base
            run([c,'emit-ir',fixture,*flags,'-o',ll],env); ir=ll.read_text()
            if profile=='-O3':
                assert '@tj_array_fixed(' not in body(ir,'traced') and 'load ptr' in body(ir,'traced')
                assert '@tj_array_fixed(' in body(ir,'dynamicIndex')
            elif profile=='proof':
                assert body(ir,'identicalCFG').count('TJ static identical private edge')==2
                assert 'TJ static identical private edge' not in body(ir,'changedCFG')
                assert '@tj_setfield(' in body(ir,'changedCFG')
            else:
                assert '@tj_array_fixed(' in body(ir,'traced')
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for gc in ('full','generational'):
                for stress in ('1','10'):
                    assert run([exe],dict(base,TJ_REQUIRE_GC='1',TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_GC_NURSERY_BYTES='4096',TJ_GC_PROMOTION_AGE='1'))=='Escape regions: PASS'
                    count+=1
            print(f'{c} {profile}: IR and 4 GC executions PASS',flush=True)
print(f'Escape regions matrix: PASS ({count} executions)')
