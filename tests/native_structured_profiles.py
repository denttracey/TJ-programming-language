#!/usr/bin/env python3
"""Explicit profile precedence, native semantics, fallback and verifier matrix."""
import os, pathlib, re, subprocess, sys, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};ENV['TJ_COMPILER_INTERNALS']='1'
PROFILES=['-O0','-O1','-O2','-O3','-Os']
def run(args, env=ENV, timeout=120):
    return subprocess.run([str(a) for a in args],env=env,timeout=timeout,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True).stdout.strip()
def body(ir,name):
    m=re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)
    assert m, name
    return m[1]
compilers=[str(pathlib.Path(p).resolve()) for p in (sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt'])]
with tempfile.TemporaryDirectory(prefix='tj-profiles-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in compilers:
        for opt in PROFILES:
            # Deliberately contradictory pass environment: explicit profiles win.
            advanced=opt in ('-O2','-O3','-Os')
            hostile=dict(ENV,TJ_STRUCTURED_IR='0' if advanced else '1',TJ_DISABLE_NATIVE_OPT='1' if advanced else '0',TJ_DISABLE_NATIVE_TYPES='1',TJ_INTERPROCEDURAL_ESCAPE='0' if opt=='-O3' else '1')
            ll=d/'fixture.ll'; other=d/'hostile.ll'; exe=d/'fixture'
            run([compiler,'emit-ir','examples/native_structured_ir_test.tj',opt,'-o',ll])
            run([compiler,'emit-ir','examples/native_structured_ir_test.tj',opt,'-o',other],hostile)
            assert ll.read_bytes()==other.read_bytes(),(compiler,opt,'profile override')
            ir=ll.read_text()
            for name in ('arithmetic','choose','localSlots','forward','recursive','callAllocating','managed','counted','allocating','division'):
                assert ('%sir.v' in body(ir,name))==advanced,(compiler,opt,name)
            for name in ('worker',):
                assert '%sir.v' not in body(ir,name),(compiler,opt,name,'expected fallback')
            if advanced:
                assert "@tj_array_fixed(" not in body(ir,"allocating") and "@tj_int(" not in body(ir,"allocating"),(compiler,opt,"private array fold")
                assert '@tj_gc_poll' in body(ir,'callAllocating'),(compiler,opt,'missing safepoint')
            run([compiler,'build','examples/native_structured_ir_test.tj',opt,'-o',exe],hostile)
            for stress in ('1','10'):
                for fibers,workers in (('1','1'),('1','4'),('0','1')):
                    env=dict(ENV,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers)
                    assert run([exe],env)=='Structured scalar IR: PASS',(compiler,opt,stress,fibers,workers)
            run([compiler,'build','examples/native_compound_aggregate_test.tj',opt,'-o',exe])
            assert run([exe],dict(ENV,TJ_GC_STRESS_EVERY='1'))=='Compound aggregate assignment: PASS'
            print(f'{compiler} {opt}: deterministic override, structured/fallback IR, 6 GC/task executions, compound PASS',flush=True)
        run([compiler,'build','tests/structured_ir_model_test.tj','-O3','-o',exe])
        assert run([exe],dict(ENV,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'))=='Structured IR verifier and index: PASS (15 negative cases)'
        print(f'{compiler}: verifier positive and 15 negative cases PASS',flush=True)
    assert run([compilers[0],'run','examples/native_compound_aggregate_test.tj'])=='Compound aggregate assignment: PASS'
print('Structured IR profile matrix: PASS')
