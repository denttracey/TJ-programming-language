#!/usr/bin/env python3
"""Check emitted proof sites, counterexamples, and collector/ownership parity."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base['TJ_PATH']=str(Path.cwd())
fixture='examples/native_gc_static_barriers_test.tj'
def run(args,env=base):
    return subprocess.run([str(x) for x in args],env=env,check=True,capture_output=True,text=True,timeout=180)
def body(ir,name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
with tempfile.TemporaryDirectory() as tmp:
    runs=0
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for opt in ('-O0','-O3'):
            ll,exe=Path(tmp)/'program.ll',Path(tmp)/'program'
            run([compiler,'emit-ir',fixture,opt,'-o',ll]);ir=ll.read_text()
            # Retained target rendering applies these local proofs at all optimization levels.
            f=body(ir,'identical');assert 'TJ static identical private edge' in f and 'setfield(' not in f and '@tj_gc_poll()' in f,f
            for name in ('afterEscape','afterWrite'):
                f=body(ir,name);assert 'setfield(' in f and 'static identical private edge' not in f,f
            assert 'call ptr @tj_map_fixed_fresh(' in body(ir,'newMap')
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,opt])
            for mode,elide in [('full','0'),('generational','0'),('generational','1')]:
                for ownership,tlab in [('0','0'),('1','1')]:
                    env=dict(base,TJ_GC_MODE=mode,TJ_GC_BARRIER_ELIDE=elide,TJ_GC_PROMOTION_AGE='1',TJ_GC_NURSERY_ADAPTIVE='1',TJ_GC_STRESS_EVERY='1',TJ_GC_MAJOR_INTERVAL='4',TJ_GC_NURSERY_BYTES='4096',TJ_DISABLE_OWNERSHIP=ownership,TJ_DISABLE_TLAB=tlab,TJ_RUNTIME_PROFILE='1')
                    r=run([exe],env);assert r.stdout.strip()=='Static barrier proofs: PASS',(compiler,opt,r.stdout,r.stderr)
                    if mode=='generational':
                        count=int(re.search(r'static_barrier_skips=(\d+)',r.stderr)[1]);assert (count>0)==(elide=='1'),r.stderr
                    runs+=1
            print(f'{compiler} {opt}: static barrier IR and 6 executions PASS',flush=True)
    print(f'Static barrier differential: PASS ({runs} executions)')
