#!/usr/bin/env python3
"""GC-scanned fields containing strings, heap arrays and heap maps."""
import os,pathlib,re,subprocess,sys,tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
def run(args,env=BASE):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode:raise RuntimeError(f'{args}: {p.stdout}\n{p.stderr}')
    return p.stdout.strip()
count=0
with tempfile.TemporaryDirectory(prefix='tj-traced-payload-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for opt in ('-O0','-O3'):
            ll,exe=d/'payload.ll',d/'payload'
            run([compiler,'emit-ir','examples/native_traced_payload_test.tj',opt,'-o',ll]);ir=ll.read_text()
            for name in ('payloadProbe','payloadText'):
                fn=re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
                assert ('@tj_struct_direct(' in fn)==(opt=='-O0') and '@tj_struct_fixed(' not in fn,(compiler,opt,name,fn)
                if opt=='-O3':assert 'load ptr' in fn and '%sir.gc.roots' in fn,(compiler,opt,name,fn)
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for stress in ('1','10'):
                assert run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress))=='Traced payloads: PASS'
                count+=1
            print(f'{compiler} {opt}: mixed string/array/map reference fields PASS',flush=True)
print(f'Traced payload matrix: PASS ({count} executions)')
