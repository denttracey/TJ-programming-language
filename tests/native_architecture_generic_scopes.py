#!/usr/bin/env python3
"""Architecture II differential tests, including isolated module graphs."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1')
MODULE='''namespace {ns}
struct Box[T]:
    value: T
fn make[T](value: T) -> {ns}::Box[T]:
    return {ns}::Box[T]{{value:value}}
fn recurse[T](value:T, n:int) -> T:
    if n==0:
        return value
    return {ns}::recurse[T](value,n-1)
'''
MAIN='''import "alpha"
import "beta"
fn main():
    let a: alpha::Box[int64] = alpha::make(42)
    let b: beta::Box[string] = beta::make("ok")
    println(alpha::recurse[int](a.value,4), beta::recurse[string](b.value,5))
'''
NEG={
'namespace_identity': '''import "alpha"
import "beta"
fn main():
    let a: alpha::Box[int] = beta::make(42)
''',
'conflicting_evidence': '''fn same[T](a:T,b:T) -> T:
    return a
fn main():
    println(same(1,"x"))
''',
'wrong_literal_field': '''struct R:
    value:int
fn make[T](v:T) -> R:
    return R{T:42}
fn main():
    println(make[int](1))
''',
'escaped_shadow': '''fn fail[T](v:T) -> T:
    if true:
        let T=v
    return T
fn main():
    println(fail[int](1))
''',
'wrong_index_type': '''fn identity[T](v:T) -> T:
    return v
fn main():
    let m: map[string][]int={"a":[]int{1}}
    println(identity(m[1][0]))
''',
'wrong_receiver_parameter': '''class Box[T]:
    value:T
    fn init(self,v:T):
        self.value=v
    fn get(self,other:T) -> T:
        return other
fn main():
    let b=Box[int](1)
    println(b.get("bad"))
''',
'nonterminating_specialization': '''struct Grow[T]:
    field: Grow[[]T]
fn main():
    let x: Grow[int] = 0
''',
}
MODEL='''fn main():
    let ast=astNew()
    let owner="__tj_local_ns_5_alpha_Box"
    let base="__tj_local_template_"+toString(len(owner))+"_"+owner+"_"+"[]map[string]int".encode().hex()
    let id=astInstanceTypeID(ast,base,4,owner,[astTypeID(ast,"[]map[string]int")])
    let args=compilerPackedGet(ast.typeArguments,id-1)
    if astTypeKind(ast,id)!=4 || astEdgeLen(ast,args)!=1:
        throw Error("Failure", "generic instance shape")
    let arr=astEdgeGet(ast,args,0)
    if astTypeKind(ast,arr)!=1 || astTypeKind(ast,astTypeElement(ast,arr))!=2 || astTypeID(ast,base)!=id:
        throw Error("Failure", "nested type identity")
    let tuple=astInstanceTypeID(ast,"opaque_tuple",6,"Tuple",[astTypeID(ast,"int"),id])
    let call=astInstanceTypeID(ast,"opaque_callable",5,"Callable",[id,astTypeID(ast,"string")])
    let sum=astInstanceTypeID(ast,"opaque_sum",7,"Result",[id,astTypeID(ast,"string")])
    if astTypeKind(ast,tuple)!=6 || astTypeKind(ast,call)!=5 || astTypeKind(ast,sum)!=7:
        throw Error("Failure", "type kind")
    if astEdgeGet(ast,compilerPackedGet(ast.typeArguments,tuple-1),1)!=id || astEdgeGet(ast,compilerPackedGet(ast.typeArguments,call-1),0)!=id || astEdgeGet(ast,compilerPackedGet(ast.typeArguments,sum-1),0)!=id:
        throw Error("Failure", "shared child ID")
    let voidOwner="__tj_local_callable_type_0_void"
    let voidCall=astInstanceTypeID(ast,"opaque_void",5,voidOwner,[11])
    if astEdgeGet(ast,compilerPackedGet(ast.typeArguments,voidCall-1),0)!=11 || astTypeKind(ast,astTypeID(ast,base+"_arguments"))!=3:
        throw Error("Failure", "ABI spelling classification")
    let alias=astInstanceTypeID(ast,"opaque_alias",4,owner,[arr])
    if alias!=id || astTypeID(ast,"opaque_alias")!=id:
        throw Error("Failure", "structural alias identity")
    # Owner identity lives in the instance interning key, not a duplicate column.
    let otherOwner="__tj_local_ns_4_beta_Box"
    let distinct=astInstanceTypeID(ast,"opaque_beta",4,otherOwner,[arr])
    if distinct==id || astTypeID(ast,"opaque_beta")!=distinct:
        throw Error("Failure", "distinct owner identity")
    let otherAlias=astInstanceTypeID(ast,"opaque_beta_alias",4,otherOwner,[arr])
    if otherAlias!=distinct || astTypeID(ast,"opaque_beta_alias")!=distinct:
        throw Error("Failure", "distinct owner alias identity")
    let reversed=astInstanceTypeID(ast,"opaque_tuple_reversed",6,"Tuple",[id,astTypeID(ast,"int")])
    if reversed==tuple || astEdgeGet(ast,compilerPackedGet(ast.typeArguments,reversed-1),0)!=id:
        throw Error("Failure", "ordered argument identity")
    let encoded="__tj_local_template_5_Tuple_696e74_696e74"
    let decoded=astTypeID(ast,encoded)
    if getEnv("TJ_COMPILER_TYPE_DECODE")=="1":
        if astTypeKind(ast,decoded)!=6:
            throw Error("Failure", "legacy explicit decoding")
    elif astTypeKind(ast,decoded)!=3:
        throw Error("Failure", "implicit ABI decoding")
    println("Structural generic type model: PASS")
'''
def run(args,env=BASE):
    return subprocess.run([str(a) for a in args],env=env,capture_output=True,text=True,timeout=300)
def require(args,env=BASE):
    r=run(args,env)
    if r.returncode: raise RuntimeError(f'{args}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r

def main():
    compilers=[Path(c).resolve(strict=True) for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']]
    require(['sh','selfhost/build.sh'])
    with tempfile.TemporaryDirectory(prefix='tj-architecture-ii-') as tmp:
        d=Path(tmp); source=d/'main.tj'; exe=d/'program'
        for name in ('alpha','beta'): (d/f'{name}.tj').write_text(MODULE.format(ns=name))
        model=d/'model.tj'
        model.write_text((ROOT/'selfhost/checker_smoke.tj').read_text().split('\nfn main():',1)[0]+'\n'+MODEL)
        for c in compilers:
            executions=0
            for profile in ('-O0','-O3','-Os'):
                source.write_text(MAIN)
                for src,expected in ((ROOT/'examples/architecture_generic_scope_test.tj','Architecture II generic scopes: PASS\n'),(source,'42 ok\n')):
                    require([c,'build',src,profile,'-o',exe])
                    for mode in ('full','generational'):
                        result=require([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'))
                        assert result.stdout==expected,(c,src,profile,mode,result.stdout);executions+=1
            for name,case in NEG.items():
                source.write_text(case);r=run([c,'check',source]);diagnostic=r.stdout+r.stderr
                assert r.returncode==1 and diagnostic.strip() and not any(x in diagnostic.lower() for x in ('panic:','segmentation fault','addresssanitizer')),(c,name,r.returncode,diagnostic)
                if name=='nonterminating_specialization': assert 'specialization limit (256)' in diagnostic,(c,diagnostic)
            require([c,'build',model,'-O0','-o',exe],dict(BASE,TJ_COMPILER_INTERNALS='1'))
            for mode in ('full','generational'):
                assert require([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1')).stdout=='Structural generic type model: PASS\n'
            assert require([exe],dict(BASE,TJ_COMPILER_TYPE_DECODE='1')).stdout=='Structural generic type model: PASS\n'
            print(f'{c}: {executions} program executions, {len(NEG)} clean rejections, 2 structural type-model runs PASS',flush=True)
    print('Architecture II generic qualification: PASS',flush=True)
if __name__=='__main__': main()
