#!/usr/bin/env python3
"""Dependent declaration ASTs, checked symbol lowering, lifetime/pass ablations."""
import os,pathlib,re,subprocess,sys,tempfile,json
ROOT=pathlib.Path(__file__).resolve().parents[1];os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1')
def run(args,env=BASE):
    p=subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=300)
    assert p.returncode==0,(args,p.returncode,p.stdout[-1000:],p.stderr[-4000:]);return p
fixture=ROOT/'examples/architecture_v_structural_test.tj'
expected=b'42 ok 7 yes 9\n12 fallback\n5\n42 -1 0\n'
with tempfile.TemporaryDirectory(prefix='tj-v-structural-') as td:
    d=pathlib.Path(td);ll=d/'test.ll';exe=d/'test';mod=d/'cells.tj';src=d/'main.tj'
    mod.write_text('namespace cells\nstruct Cell[T]:\n    value:T\nfn identity[T](v:T)->T:\n    return v\n')
    src.write_text('import "cells"\nfn wrap[T](T:T)->cells::Cell[T]:\n    return cells::Cell[T]{value:cells::identity[T](T)}\nfn main():\n    let b=wrap[int](42)\n    println(b.value)\n')
    bad=d/'bad.tj';bad.write_text('struct Cell[T]:\n    value:T\nfn wrap[T](v:T)->Cell[T]:\n    return Cell[T]{value:"wrong"}\nfn main():\n    let b=wrap[int](42)\n')
    # Inspect declaration ASTs directly, rather than inferring migration from execution.
    run(['sh','selfhost/build.sh'])
    model=d/'model.tj';model.write_text((ROOT/'selfhost/checker_smoke.tj').read_text().split('\nfn main():',1)[0]+'\nfn main():\n    let ast=astNew()\n    let ctx=newTemplateContext()\n    let result=expandParseTokens(ast,lex('+json.dumps('struct Box[T]:\n    value:T\nfn identity[T](v:T)->T:\n    return v\nfn wrap[T](T:T)->Box[T]:\n    return Box[T]{value:identity[T](T)}\nfn main():\n    println(wrap[int](42).value)\n')+'),ctx)\n    if result.error!="" || len(ctx.defs["wrap"].dependencies)!=3 || len(result.astPending)!=3:\n        throw Error("Failure", "dependent AST path missing")\n    for n in result.astPending:\n        var i=0\n        while i+1<len(result.tokens):\n            if result.tokens[i].kind=="fn" && result.tokens[i+1].text==ast.texts[n]:\n                throw Error("Failure", "specialization rendered as tokens")\n            i+=1\n    println("Dependent AST model: PASS")\n')
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        c=pathlib.Path(c).resolve()
        for profile in ('-O0','-O2','-O3','-Os'):
            run([c,'build',fixture,profile,'-o',exe])
            for gc in ('full','generational'):
                assert run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==expected,(c,profile,gc)
        run([c,'build',src,'-O3','-o',exe]);assert run([exe],dict(BASE,TJ_GC_STRESS_EVERY='1')).stdout==b'42\n'
        run([c,'emit-ir',fixture,'-O3','-o',ll]);ref=ll.read_bytes()
        text=ref.decode()
        def body(name):return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',text,re.M|re.S)[1]
        assert '%sir.' in body('shadow'),(c,'shadow lowering')
        assert '%sir.' in body('empty') and '@tj_array_int_fixed(i32 0, ptr null)' in body('empty'),(c,'default unboxed empty lowering')
        run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,TJ_COMPILER_UNBOXED_ARRAYS='0'))
        boxed=re.search(r'^define [^\n]*@tj_fn_empty\([^\n]*\) \{\n(.*?)^\}',ll.read_text(),re.M|re.S)[1]
        assert '%sir.' in boxed and '@tj_array_fixed(i32 0, ptr null)' in boxed,(c,'boxed empty lowering opt-out')
        for mode in [dict(TJ_COMPILER_TYPE_DECODE='1'),dict(TJ_COMPILER_CHUNK_LINES='1'),dict(TJ_COMPILER_LINE_PIPELINE='0'),dict(TJ_COMPILER_EDGE_COMPACT='1'),dict(TJ_COMPILER_AST_PRUNE='0'),dict(TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_ARENAS='1',TJ_COMPILER_ARENA_SPLIT='1'),dict(TJ_COMPILER_WORKERS='2',TJ_COMPILER_CHUNK_LINES='1',TJ_COMPILER_EDGE_COMPACT='1')]:
            run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,**mode));assert ref==ll.read_bytes(),(c,mode)
        p=subprocess.run([str(c),'check',str(bad)],env=BASE,capture_output=True,timeout=30);assert p.returncode==1 and p.stderr and b'panic:' not in p.stderr,(c,p.returncode,p.stderr)
        run([c,'build',model,'-O0','-o',exe]);assert run([exe]).stdout==b'Dependent AST model: PASS\n'
        print(f'{c}: 8 GC/profile executions, cross-module AST, 7 byte-identical ablations, direct typed lowering, negative and AST-model checks PASS',flush=True)
print('Architecture V structural qualification: PASS')
