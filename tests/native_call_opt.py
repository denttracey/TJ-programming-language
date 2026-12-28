#!/usr/bin/env python3
"""Compiler-level call elimination, specialization, boxing and fallback parity."""
import os, pathlib, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
FEATURES = dict(TJ_STRUCTURED_IR='1', TJ_SCALAR_REPLACE='1', TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1', TJ_STACK_BOXES='1', TJ_INTERPROCEDURAL_ESCAPE='1')
FLAGS = ('TJ_CALL_CONSTANTS', 'TJ_CALL_SPECIALIZE', 'TJ_CALL_INLINE')
SOURCE = 'examples/native_call_opt_test.tj'
MODES = [('off', (), (0,0,0)), ('constants', (), (1,0,0)), ('specialize', (), (0,1,0)), ('inline', (), (0,0,1)), ('combined', (), (1,1,1)), ('-O2', ('-O2',), (1,1,1)), ('-O3', ('-O3',), (0,0,0))]
def run(args, env):
    p=subprocess.run([str(x) for x in args], env=env, text=True, capture_output=True, timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir, name):
    return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
def check(ir, c, s, i):
    const, spec, inline, private = (body(ir,n) for n in ('constantCall','specializedCall','inlineCall','privateBoxCall'))
    assert ('@tj_fn_leaf(' not in const)==bool(c or s or i), 'constant call'
    if c: assert 'ret i64 43' in const, 'whole-call folding'
    assert ('@tj_fn_specializedLeaf(' not in spec)==s, 'specialization'
    if s: assert re.search(r'mul i64 %arg0, 11\b',spec), 'constant-argument partial evaluation'
    assert ('@tj_fn_leaf(' not in inline)==i, 'ordinary inlining'
    assert ('@tj_fn_identity(' not in body(ir,'aliasCall'))==i, 'identity remapping'
    assert ('@tj_fn_identity(' not in body(ir,'branchAlias'))==i, 'branch remapping'
    phi=body(ir,'phiAlias')
    assert ('@tj_fn_identityBool(' not in phi)==i, 'phi remapping'
    if i: assert 'phi i1' in phi, 'phi preserved'
    budget=body(ir,'budgetCall').count('@tj_fn_leaf(')
    assert budget==(3 if i else 15), ('budget not enforced',budget)
    nested=body(ir,'nestedCall')
    if c and i:
        assert '@tj_fn_constantCall(' not in nested and '@tj_fn_leaf(' not in nested
        assert re.search(r'mul i64 %arg0, 43\b',nested), 'transitive constants'
        assert nested.count('@tj_gc_poll(')>=4, 'transitive polls'
    # A zero-argument call is evaluated or inlined (its constant expression
    # folds only when constant propagation is enabled). Specialization alone
    # requires a known argument and cannot rewrite this call.
    assert ('@tj_array_fixed(' not in private)==c, 'cross-call private array replacement'
    if c: assert '@tj_int(' not in private and '@tj_fn_zeroIndex(' not in private, 'scalar box elimination'
    assert '@tj_fn_recursiveCall(' in body(ir,'recursiveCall'), 'recursion guard'
    assert ('@tj_fn_divisionLeaf(' not in body(ir,'divisionCall'))==i, 'division helper inlining'
    if i: assert '@tj_int_div(' in body(ir,'divisionCall') or re.search(r'sdiv i64 [^,\n]+, 2\b',body(ir,'divisionCall')), 'safe constant division or guarded helper retained'
    assert '@tj_fn_sideEffect(' in body(ir,'preserveEffect'), 'effect guard'
    if c or s or i: assert '@tj_gc_poll(' in const, 'safepoint retained'
count=0
with tempfile.TemporaryDirectory(prefix='tj-call-opt-') as tmp:
    d=pathlib.Path(tmp)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for mode, profile, vals in MODES:
            env=dict(BASE,**FEATURES,**{k:str(v) for k,v in zip(FLAGS,vals)})
            ll,exe=d/'call.ll',d/'call'
            run([compiler,'emit-ir',SOURCE,*profile,'-o',ll],env)
            check(ll.read_text(),*( (True,True,True) if mode=='-O3' else (False,False,False) if mode=='-O2' else map(bool,vals)))
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
            for stress in ('1','10'):
                for fibers,workers,tlab in (('1','4','0'),('1','1','1'),('0','1','1')):
                    actual=run([exe],dict(BASE,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers,TJ_DISABLE_TLAB=tlab))
                    assert actual=='5\nScalar call optimization: PASS',(compiler,mode,actual)
                    count+=1
            print(f'{compiler} {mode}: IR and 6 GC/task executions PASS',flush=True)
print(f'Scalar call optimization matrix: PASS ({count} executions)')
