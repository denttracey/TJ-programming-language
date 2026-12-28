#!/usr/bin/env python3
"""Reusable specializations, executable edges, CFG inlining and allocation parity."""
import os, pathlib, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
FEATURES=dict(TJ_STRUCTURED_IR='1', TJ_SCALAR_REPLACE='1', TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1', TJ_STACK_BOXES='1', TJ_INTERPROCEDURAL_ESCAPE='1')
FLAGS=('TJ_CALL_CONSTANTS','TJ_CALL_SPECIALIZE','TJ_CALL_INLINE')
MODES=[('off',(),(0,0,0)),('constants',(),(1,0,0)),('specialize',(),(0,1,0)),('inline',(),(0,0,1)),('combined',(),(1,1,1)),('-O0',('-O0',),(1,1,1)),('-O1',('-O1',),(1,1,1)),('-O2',('-O2',),(1,1,1)),('-O3',('-O3',),(0,0,0)),('-Os',('-Os',),(1,1,1))]
SOURCE='examples/native_cfg_call_test.tj'
def run(args,env):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
def check(ir,c,s,i):
    dynamic=body(ir,'dynamicChoose');dead=body(ir,'deadScalar');private=body(ir,'privateCFGArray');uses=body(ir,'useChoose')
    assert ('@tj_fn_choose(' not in dynamic)==i, 'dynamic CFG inlining'
    if i: assert 'phi i64' in dynamic and '@tj_gc_poll(' in dynamic
    assert ('br i1' not in dead)==c, 'conditional constant pruning'
    if c:
        assert 'mul i64' not in dead and '@tj_fn_chooseIndex(' not in private and '@tj_array_fixed(' not in private and '@tj_int(' not in private
        assert '@tj_fn_opaque(' not in body(ir,'deadEffect')
    assert ('@tj_fn_liveDivision(' not in body(ir,'preserveDivision'))==i, 'division CFG inlining'
    if i: assert '@tj_int_div(' in body(ir,'preserveDivision') or re.search(r'sdiv i64 [^,\n]+, 2\b',body(ir,'preserveDivision')), 'safe constant division or guarded helper retained'
    if s:
        names=re.findall(r'call i64 @tj_fn_(__tj_spec_\d+)\(',uses)
        assert len(names)==3 and names[0]==names[1] and names[2]!=names[0], ('specialization reuse',names)
        assert '__tj_spec_0' not in names, 'name collision'
        for name in set(names):
            assert 'br i1' not in body(ir,name), 'specialized branch'
            assert re.search(r'^define internal i64 @tj_fn_'+name+r'\(i64 %arg0\)',ir,re.M), 'reduced internal ABI'
        budget=body(ir,'cloneBudget')
        assert len(set(re.findall(r'call i64 @tj_fn_(__tj_spec_\d+)\(',budget)))==4, 'clone budget'
        if not i: assert budget.count('@tj_fn_variant(')==2
    else: assert '@tj_fn___tj_spec_' not in uses
    assert len(re.findall(r'^define .*@tj_fn___tj_spec_0\(',ir,re.M))==1, 'duplicate user symbol'
count=0
with tempfile.TemporaryDirectory(prefix='tj-cfg-call-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for mode,profile,vals in MODES:
            env=dict(BASE,**FEATURES,**{k:str(v) for k,v in zip(FLAGS,vals)})
            ll,exe=d/'cfg.ll',d/'cfg'
            run([compiler,'emit-ir',SOURCE,*profile,'-o',ll],env)
            check(ll.read_text(),*((True,True,True) if mode=='-O3' else (False,False,False) if profile else map(bool,vals)))
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
            for stress in ('1','10'):
                for fibers,workers,tlab in (('1','4','0'),('1','1','1'),('0','1','1')):
                    actual=run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab))
                    assert actual=='CFG call optimization: PASS',(compiler,mode,actual)
                    count+=1
            print(f'{compiler} {mode}: CFG, clones and 6 GC/task executions PASS',flush=True)
print(f'Extended CFG call optimization matrix: PASS ({count} executions)')
