#!/usr/bin/env python3
"""Private allocation placement, interprocedural effects and stack safety."""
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
def check(ir,enabled):
    if enabled:
        for name in ('localPair','localNested','localCalls','localArray','localClass','localMap','dynamicArray','dynamicMutation','dynamicBool','dynamicFloat','privateArrayCall'):
            fn=body(ir,name)
            for token in ('@tj_struct_fixed(','@tj_array_fixed(','@tj_map_fixed','@tj_int(','@tj_bool(','@tj_float(','@tj_setindex(','@tj_setfield(','store ptr ','%sir.root.'):
                assert token not in fn,(name,token,fn)
            assert '@tj_gc_poll()' in fn,(name,'lost polls')
        assert '@tj_fn_privateRead(' not in body(ir,'localCalls') and '@tj_fn_privateWrite(' not in body(ir,'localCalls')
        assert '@tj_method_PrivateCounter_' not in body(ir,'localClass')
        assert '@tj_fn_readPrivateMap(' not in body(ir,'localMap')
        assert '@tj_fn_readPrivateArray(' not in body(ir,'privateArrayCall')
        for name,typ in [('dynamicArray','i64'),('dynamicMutation','i64'),('dynamicBool','i1'),('dynamicFloat','double'),('privateArrayCall','i64')]:
            fn=body(ir,name)
            assert f'alloca [3 x {typ}]' in fn and 'icmp ult i64' in fn,(name,'missing stack placement')
    else:
        # Some older scalar replacement paths may remove constant-only arrays.
        for name,token in [('localPair','@tj_struct_fixed('),('localClass','@tj_struct_fixed('),('dynamicArray','@tj_array_fixed('),('dynamicMutation','@tj_array_fixed('),('localMap','@tj_map_fixed')]:
            assert token in body(ir,name),(name,'expected heap fallback')
    for name,token in [('escapedPair','@tj_struct_fixed('),('retainedPair','@tj_struct_fixed('),('escapeThroughCall','@tj_struct_fixed('),('opaqueClass','@tj_struct_fixed('),('dynamicMap','@tj_map_fixed')]:
        assert token in body(ir,name),(name,'unsafe heap removal')
count=0
with tempfile.TemporaryDirectory(prefix='tj-private-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for mode,profile,on in MODES:
            # Explicit profiles must ignore the contrary environment flag.
            env=dict(BASE,**FLAGS,TJ_PRIVATE_OBJECTS=str(int(not on if profile else on)))
            ll,exe=d/'private.ll',d/'private'
            run([compiler,'emit-ir','examples/native_private_objects_test.tj',*profile,'-o',ll],env)
            check(ll.read_text(),on)
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for stress in ('1','10'):
                for fibers,workers,tlab in (('1','4','0'),('1','1','1'),('0','1','1')):
                    actual=run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab))
                    assert actual=='10\n5\nPrivate objects: PASS',(compiler,mode,actual)
                    count+=1
            print(f'{compiler} {mode}: private allocation IR and 6 GC/task runs PASS',flush=True)
        run([compiler,'build','tests/structured_private_model_test.tj','-O3','-o',exe])
        assert run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'))=='Private stack verifier: PASS (10 negative cases)'
        print(f'{compiler}: private stack verifier 10 negative cases PASS',flush=True)
print(f'Private object differential matrix: PASS ({count} executions)')
