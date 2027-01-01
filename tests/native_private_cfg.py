#!/usr/bin/env python3
"""Traced frame fields, CFG scalar storage, conditional materialization and dead roots."""
import os,pathlib,re,subprocess,sys,tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};BASE['TJ_COMPILER_INTERNALS']='1'
FLAGS=dict(TJ_STRUCTURED_IR='1',TJ_SCALAR_REPLACE='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_INTERPROCEDURAL_ESCAPE='1')
MODES=[('off',(),False),('on',(),True),('-O0',('-O0',),False),('-O1',('-O1',),False),('-O2',('-O2',),False),('-O3',('-O3',),True),('-Os',('-Os',),False)]
def run(args,env=BASE):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
def check(ir,on):
    for name in ('cfgPair','cfgLoop'):
        fn=body(ir,name)
        assert '@tj_struct_fixed(' not in fn,(name,fn)
        assert ('@tj_struct_direct(' in fn)==(not on),(name,fn)
        if on:
            assert 'alloca i64' in fn and 'store i64' in fn and 'load i64' in fn,(name,fn)
            assert '@tj_scalar_enter()' in fn and '@tj_scalar_leave()' in fn and '@tj_gc_poll()' not in fn and '@tj_gc_enter(' not in fn,(name,fn)
    # Raw private entry arrays now promote across branches and loop reads.
    a=body(ir,'cfgArray')
    assert '@tj_array_fixed(' not in a,a
    if on:
        assert 'alloca [4 x i64]' in a and '@tj_array_int_fixed(' not in a,a
        assert '@tj_array_set_int_raw(' not in a and '@tj_array_index_int_raw(' not in a,a
        # The constant else-branch index 1 is proven; three dynamic accesses remain.
        assert a.count('call void @tj_check_array_bounds(')==3 and a.count('call i1 @tj_has_error(')>=3,a
        assert '@tj_gc_poll()' in a and '%sir.root.' not in a,a
        for name in ('cfgChild','escapedChild'):
            fn=body(ir,name)
            assert '@tj_struct_fixed(' not in fn,(name,fn)
            assert fn.count('@tj_struct_direct(')==1,(name,fn)
            assert 'load ptr' in fn and 'store ptr null, ptr %sir.root.' in fn and 'getelementptr ptr, ptr %sir.gc.roots' in fn,(name,fn)
        for name in ('conditionalEscape','cfgEscape'):
            fn=body(ir,name)
            assert '@tj_struct_fixed(' not in fn,(name,fn)
            assert fn.count('@tj_struct_direct(')==1 and '@tj_struct_direct(' not in fn.split('sir.b1:')[0],(name,fn)
        fn=body(ir,'conditionalHolder')
        assert 'load ptr' in fn and fn.count('@tj_struct_direct(')==3 and '@tj_struct_fixed(' not in fn,fn
        fn=body(ir,'rootAfterCall')
        # Managed result must be rooted before the original input root is cleared.
        call=fn.index('@tj_fn_passRef('); clear=fn.index('store ptr null, ptr %sir.root.',call)
        assert 'store ptr %sir.v' in fn[call:clear] and 'call void @tj_gc_poll()' in fn[call:clear],fn
    else:
        assert '@tj_array_int_fixed(' in a and '@tj_array_set_int_raw(' in a and '@tj_array_index_int_raw(' in a,a
        for name in ('cfgChild','escapedChild'):
            assert body(ir,name).count('@tj_struct_direct(')>=2,(name,body(ir,name))
    # Separate terminal escape blocks materialize independently.
    fn=body(ir,'twoEscapes')
    assert fn.count('@tj_struct_direct(')==(2 if on else 1) and '@tj_struct_fixed(' not in fn,fn
    if on: assert '@tj_struct_direct(' not in fn.split('sir.b1:')[0],fn
count=0
with tempfile.TemporaryDirectory(prefix='tj-private-cfg-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for mode,profile,on in MODES:
            env=dict(BASE,**FLAGS,TJ_PRIVATE_OBJECTS=str(int(not on if profile else on)))
            ll,exe=d/'cfg.ll',d/'cfg'
            run([compiler,'emit-ir','examples/native_private_cfg_test.tj',*profile,'-o',ll],env)
            check(ll.read_text(),on)
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for stress in ('1','10'):
                for fibers,workers,tlab in (('1','4','0'),('1','1','1'),('0','1','1')):
                    actual=run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab))
                    assert actual=='Private CFG: PASS',(compiler,mode,actual)
                    count+=1
            print(f'{compiler} {mode}: traced fields, CFG, materialization, 6 GC/task runs PASS',flush=True)
        run([compiler,'build','tests/structured_traced_model_test.tj','-O3','-o',exe])
        assert run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'))=='Traced slot verifier: PASS (11 negative cases)'
        print(f'{compiler}: traced slot verifier 11 negative cases PASS',flush=True)
print(f'Private CFG differential matrix: PASS ({count} executions)')
