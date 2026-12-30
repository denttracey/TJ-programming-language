#!/usr/bin/env python3
"""Require real structured lowering, compare all profiles under GC and tasks."""
import os, pathlib, re, subprocess, sys, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};ENV['TJ_COMPILER_INTERNALS']='1'
PROFILES=('-O0','-O1','-O2','-O3','-Os')
def run(args,env=ENV):
    p=subprocess.run([str(x) for x in args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):
    m=re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)
    assert m,name
    return m[1]
fixtures={
 'native_structured_object_test':('42 true 10 42 40 42 42',('makePoint','updatePoint','readPoint','points','readCounter','setCounter','makeCounter','invokeCounter','inherited','mapMutation')),
 'native_structured_nested_test':('42 42 42',('makeLeaf','makeBundle','lookup','nested','floatKey','boolKey')),
 'native_structured_map_test':('42 true true',('makeMap','readMap','mapSum','floatMap','boolMap')),
 'native_structured_scalar_types_test':('Structured scalar types: PASS',('multiplyAdd','negate','different','same','invert','selectFloat','guarded','makeNaN','equalFloat')),
 'native_nested_loop_control_test':('Nested loop control: PASS',('nestedWhile','nestedFor')),
 'native_structured_managed_test':('Structured managed IR: PASS',('makeValues','readValues','aliasValues','chooseValues','makeFloats','readFloat','makeBools','readBool','loopManaged')),
}
count=0
with tempfile.TemporaryDirectory(prefix='tj-phase23-') as tmp:
    ll=pathlib.Path(tmp)/'fixture.ll'; exe=pathlib.Path(tmp)/'fixture'
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for profile in PROFILES:
            advanced=profile in ('-O2','-O3','-Os')
            for fixture,(expected,names) in fixtures.items():
                source=f'examples/{fixture}.tj'
                run([compiler,'emit-ir',source,profile,'-o',ll]); ir=ll.read_text()
                for name in names:
                    fn=body(ir,name)
                    assert ('%sir.v' in fn or '%sir.root.' in fn),(compiler,profile,name,'structured path mismatch')
                    if fixture=='native_structured_map_test' and profile=='-O3' and name in ('floatMap','boolMap'):
                        frame=re.search(r'call void @tj_gc_enter\(ptr %(sir|tj)\.gc\.frame, ptr %\1\.gc\.roots, i64 0\)',fn)
                        assert '@tj_map_fixed' not in fn and frame and f'@tj_gc_leave(ptr %{frame[1]}.gc.frame)' in fn and '@tj_gc_poll()' in fn,(compiler,profile,name,'private map was not eliminated to zero-root frame')
                        assert not ('%sir.gc.frame' in fn and '%tj.gc.frame' in fn),(compiler,profile,name,'double GC frame')
                    elif fixture in ('native_structured_managed_test','native_structured_map_test') and advanced:
                        assert '%sir.gc.frame = alloca' in fn and '@tj_gc_leave(ptr %sir.gc.frame)' in fn,(compiler,profile,name,'missing frame')
                        assert '%tj.gc.frame' not in fn,(compiler,profile,name,'double GC frame')
                if advanced and fixture=='native_structured_scalar_types_test':
                    assert 'phi i1' in body(ir,'guarded') and 'fcmp une double' in body(ir,'different')
                if advanced and fixture=='native_nested_loop_control_test':
                    assert '@tj_gc_poll()' in body(ir,'nestedFor') and '@tj_gc_poll()' in body(ir,'nestedWhile')
                if fixture=='native_structured_managed_test':
                    assert '%sir.root.' in body(ir,'mutate'),(compiler,profile,'mutable aggregate path')
                run([compiler,'build',source,profile,'-o',exe])
                for stress in ('1','10'):
                    for fibers,workers,tlab in (('1','1','1'),('1','4','0'),('0','1','1')):
                        env=dict(ENV,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab)
                        assert run([exe],env)==expected,(compiler,profile,fixture,stress,fibers,workers)
                        count+=1
            print(f'{compiler} {profile}: {6*len(fixtures)} scalar/loop/managed GC/task runs PASS',flush=True)
        run([compiler,'build','tests/structured_managed_model_test.tj','-O3','-o',exe])
        assert run([exe],dict(ENV,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'))=='Structured managed roots and CFG verifier: PASS (8 negative cases)'
        print(f'{compiler}: managed and CFG verifier, 8 negative cases PASS',flush=True)
print(f'Phase 2/3 differential matrix: PASS ({count} executions)')
