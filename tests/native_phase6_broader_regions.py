#!/usr/bin/env python3
"""Broader allocation regions and array barrier proofs, checked against fallbacks."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base['TJ_PATH']=str(Path.cwd())
def run(args,env=base):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
count=0
with tempfile.TemporaryDirectory() as tmp:
    ll,exe=Path(tmp)/'regions.ll',Path(tmp)/'regions'
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for opt,raw in (('-O0','0'),('-O3','0'),('-O0','1'),('-O3','1')):
            run([c,'emit-ir','examples/native_phase6_broader_regions_test.tj',opt,'-o',ll],dict(base,TJ_COMPILER_RAW_REF_INDEX=raw));ir=ll.read_text()
            setter='@tj_array_set_ref_raw(' if raw=='1' else '@tj_setindex('
            # The retained renderer proves unchanged private edges at every
            # optimization level, independently of allocation-region promotion.
            same=body(ir,'sameArray'); different=body(ir,'differentArray')
            assert same.count('TJ static identical private array edge')==2 and '@tj_setindex(' not in same and '@tj_array_set_ref_raw(' not in same, (c,opt,same)
            assert different.count(setter)==2 and 'identical private array edge' not in different, (c,opt,different)
            if opt=='-O3':
                assert '@tj_array_fixed(' not in body(ir,'branchArray')
                f=body(ir,'continuedEscape');assert f.count('@tj_struct_fixed(')==1 and '@tj_struct_fixed(' not in f.split('sir.b1:')[0],f
                assert '@tj_struct_fixed(' in body(ir,'continuedUse').split('sir.b1:')[0]
            else:
                branch=body(ir,'branchArray')
                assert '@tj_array_fixed(' in branch and setter in branch and 'identical private array edge' not in branch, (c,opt,branch)
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for gc in ('full','generational'):
                for stress in ('1','10'):
                    assert run([exe],dict(base,TJ_REQUIRE_GC='1',TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_GC_PROMOTION_AGE='1',TJ_GC_NURSERY_BYTES='4096'))=='Broader regions: PASS'
                    count+=1
            print(f'{c} {opt} raw={raw}: broader region IR and 4 GC executions PASS',flush=True)
print(f'Broader regions: PASS ({count} executions)')
