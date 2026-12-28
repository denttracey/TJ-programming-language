#!/usr/bin/env python3
"""Private ABI, bounded effectful/recursive inlining, signed path facts."""
import hashlib, os, pathlib, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
FEATURES=dict(TJ_STRUCTURED_IR='1',TJ_SCALAR_REPLACE='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_STACK_BOXES='1',TJ_INTERPROCEDURAL_ESCAPE='1')
FLAGS=('TJ_CALL_CONSTANTS','TJ_CALL_SPECIALIZE','TJ_CALL_INLINE')
MODES=[('off',(),(0,0,0)),('facts',(),(1,0,0)),('specialize',(),(0,1,0)),('inline',(),(0,0,1)),('combined',(),(1,1,1)),('-O0',('-O0',),(0,0,0)),('-O1',('-O1',),(0,0,0)),('-O2',('-O2',),(0,0,0)),('-O3',('-O3',),(1,1,1)),('-Os',('-Os',),(0,0,0))]
SOURCE='examples/native_phase6_calls_test.tj'
EXPECTED='10\n11\n22\n99\n98\n97\nPhase 6 call optimization: PASS'
def run(args,env):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
def check(ir,c,s,i):
    abi=body(ir,'abiCaller'); zero=body(ir,'zeroABI'); eff=body(ir,'effectCaller'); rec=body(ir,'recursiveCaller'); div=body(ir,'divisionCaller')
    assert re.search(r'^define i64 @tj_fn_chooseABI\(i64 %arg0, i64 %arg1, i1 %arg2\)',ir,re.M),'public signature'
    if s:
        names=re.findall(r'call i64 @tj_fn_(__tj_spec_\d+)\(i64 [^,)]+\)',abi)
        assert len(names)==2 and len(set(names))==2, 'reduced calls'
        for name in names: assert re.search(r'^define internal i64 @tj_fn_'+name+r'\(i64 %arg0\)',ir,re.M),'reduced clone'
        z=re.search(r'call i64 @tj_fn_(__tj_spec_\d+)\(\)',zero)
        assert z and re.search(r'^define internal i64 @tj_fn_'+z[1]+r'\(\)',ir,re.M),'zero-parameter clone'
    else:
        assert '@tj_fn___tj_spec_' not in abi+zero
    assert abi.count('@tj_fn_side(')==2 and zero.count('@tj_fn_side(')==1, 'discarded argument side effects'
    if i:
        assert '@tj_fn_branchEffect(' not in eff and eff.count('@tj_fn_side(')==3
        assert '@tj_fn_recurse(' in rec and 'phi i64' in rec and '@tj_gc_poll(' in rec
        assert body(ir,'recurse').count('@tj_fn_recurse(')==1, 'bounded recursion'
        assert '@tj_fn_divrem(' not in div and '@tj_int_div(' in div and '@tj_int_rem(' in div
    else:
        assert '@tj_fn_branchEffect(' in eff and '@tj_fn_recurse(' in rec and '@tj_fn_divrem(' in div
    if c:
        known=body(ir,'knownInt'); assert 'ret i64 56' in known and 'ret i64 0' in known and 'mul i64' not in known
        for name in ('knownBool','knownBounds','reversedBounds'): assert '@tj_fn_side(' not in body(ir,name),name
        assert 'mul i64 %arg0, 3' in body(ir,'joinFacts'), 'join must not leak a fact'
        assert 'fcmp oeq' in body(ir,'floatSelf'), 'NaN-sensitive comparison must remain'
    else:
        for name in ('knownBool','knownBounds','reversedBounds'): assert '@tj_fn_side(' in body(ir,name),name
count=0
with tempfile.TemporaryDirectory(prefix='tj-phase6-call-') as td:
    p=pathlib.Path(td); ll=p/'fixture.ll'; exe=p/'fixture'
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for name,profile,flags in MODES:
            env=dict(BASE,**FEATURES,**{k:str(v) for k,v in zip(FLAGS,flags)})
            if profile: env.update({k:str(1-v) for k,v in zip(FLAGS,flags)})
            run([compiler,'emit-ir',SOURCE,*profile,'-o',ll],env)
            data=ll.read_bytes();check(data.decode(),*map(bool,flags))
            run([compiler,'emit-ir',SOURCE,*profile,'-o',ll],env)
            assert ll.read_bytes()==data,'nondeterministic emission'
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
            for gc in ('full','generational'):
                for fibers,workers,tlab in (('1','4','0'),('1','1','1'),('0','1','1')):
                    actual=run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='5',TJ_GC_NURSERY_BYTES='16384',TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab))
                    assert actual==EXPECTED,(compiler,name,gc,actual)
                    count+=1
            print(f'{compiler} {name}: ABI, CFG, path facts and 6 GC/task executions PASS',flush=True)
print(f'Phase 6 call optimization differential: PASS ({count} executions)')
