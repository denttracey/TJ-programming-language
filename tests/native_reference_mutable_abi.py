#!/usr/bin/env python3
"""Independently qualify rooted reference inputs and private scalar copy-back."""
import argparse,itertools,json,os,pathlib,re,tempfile
from native_direct_fields import run,profile,ROOT
from native_scalar_constructors import body
FIXTURE='''struct Packet:
    count:int
    name:string
    data:[]int
fn inspect(p:Packet)->int:
    return p.count+len(p.name)+len(p.data)+p.data[0]
fn usePacket(s:string,a:[]int,n:int)->int:
    let p=Packet{count:n,name:s,data:a}
    return inspect(p)
struct Point:
    x:int
    y:float
    b:bool
fn mutatePoint(p:Point,n:int)->int:
    p.x=p.x+n
    p.y=p.y+1.5
    p.b=!p.b
    return p.x
fn usePoint(n:int)->int:
    let p=Point{x:n,y:2.0,b:false}
    let alias=p
    let r=mutatePoint(p,3)
    let s=mutatePoint(alias,4)
    return r+s+p.x+alias.x
fn mutateAndReturn(p:Point,n:int)->Point:
    p.x=p.x+n
    return Point{x:p.x+10,y:p.y,b:p.b}
fn useMutationResult(n:int)->int:
    let p=Point{x:2,y:3.0,b:true}
    let alias=p
    let result=mutateAndReturn(p,n)
    return alias.x+result.x
fn renameAndSnapshot(p:Packet,label:string)->Packet:
    p.name=label
    p.count=p.count+2
    return Packet{count:p.count+10,name:p.name,data:p.data}
fn useSnapshot(data:[]int)->int:
    let p=Packet{count:1,name:"old",data:data}
    let alias=p
    let snapshot=renameAndSnapshot(p,"newer")
    return snapshot.count+len(snapshot.name)+alias.count+len(alias.name)+snapshot.data[0]
fn useFloat(n:int)->float:
    let p=Point{x:n,y:2.0,b:false}
    let alias=p
    let r=mutatePoint(p,3)
    return alias.y
fn useBool(n:int)->bool:
    let p=Point{x:n,y:2.0,b:false}
    let alias=p
    let r=mutatePoint(alias,3)
    return p.b
struct Holder:
    child:Point
    label:string
fn nested(h:Holder)->int:
    return h.child.x+len(h.label)
fn useNested(p:Point,s:string)->int:
    let h=Holder{child:p,label:s}
    return nested(h)
fn mutateBoth(a:Point,b:Point)->int:
    a.x=a.x+2
    b.x=b.x+3
    return a.x+b.x
fn aliasFallback(n:int)->int:
    let p=Point{x:n,y:2.0,b:false}
    let r=mutateBoth(p,p)
    return r+p.x
fn escapePoint(n:int)->Point:
    let p=Point{x:n,y:2.0,b:false}
    let r=mutatePoint(p,3)
    return p
fn main():
    let a=[8,9]
    if usePacket("abc",a,4)!=17 || usePoint(2)!=32 || useFloat(4)!=3.5 || !useBool(4) || aliasFallback(2)!=21 || escapePoint(2).x!=5 || useNested(escapePoint(2),"ok")!=7:
        throw Error("Failure", "native reference/mutation mismatch")
    if useMutationResult(4)!=22 || useSnapshot(a)!=34:
        throw Error("Failure", "native copy-back and aggregate return mismatch")
    try:
        usePacket("abc",[]int{},4)
        throw Error("Failure", "missing bounds error")
    catch err:
        if toString(err)!="array index out of range":
            throw err
    println("Native references and mutation: PASS")
'''
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[];prefix='__tj_native_aggregate_'
    with tempfile.TemporaryDirectory(prefix='tj-reference-abi-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();rows={}
            for refs,mut in itertools.product(('0','1'),repeat=2):
                mode=f'refs={refs},mutation={mut}';ll=work/f'{ci}-{refs}-{mut}.ll';exe=ll.with_suffix('')
                settings=dict(env,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR='1',TJ_COMPILER_SCALAR_FIELD_IR='1',TJ_COMPILER_PRIVATE_AGGREGATE_CALLS='0',TJ_COMPILER_NATIVE_AGGREGATE_ABI='1',TJ_COMPILER_NATIVE_AGGREGATE_REFS=refs,TJ_COMPILER_NATIVE_AGGREGATE_MUTATION=mut)
                run([c,'emit-ir',src,'-O3','-o',ll],settings);ir=ll.read_text()
                for caller,callee,flag in [('usePacket','inspect',refs),('useNested','nested',refs),('usePoint','mutatePoint',mut),('useFloat','mutatePoint',mut),('useBool','mutatePoint',mut),('useMutationResult','mutateAndReturn',mut),('useSnapshot','renameAndSnapshot',str(int(refs)*int(mut)))]:
                    f=body(ir,caller)
                    assert bool(re.search(r'call (?:i1|i64|double) @tj_fn_'+prefix+callee+r'\(',f))==(flag=='1'),(c,mode,caller,f)
                    if flag=='1':assert not re.search(r'call ptr @tj_struct_(?:direct|fixed)\(',f),(c,mode,caller,f)
                if refs=='1' and mut=='1':
                    f=body(ir,prefix+'renameAndSnapshot')
                    assert f.count('store ptr ') >= 4 and '@tj_gc_enter' in f,(c,mode,f)
                if refs=='1':
                    for fn in ('inspect','nested'):
                        f=body(ir,prefix+fn);assert f.startswith('define internal i64 ') and 'store ptr %arg' in f and '@tj_gc_enter' in f,(c,fn,f)
                if mut=='1':
                    f=body(ir,prefix+'mutatePoint');assert 'store i1 ' in f and 'store i64 ' in f and 'store double ' in f,(c,f)
                    assert body(ir,'usePoint').count('@tj_fn_'+prefix+'mutatePoint(')==2
                # A multi-argument clone may exist; aliasing must block its use.
                alias_body=body(ir,'aliasFallback')
                assert '@tj_fn_'+prefix+'mutateBoth(' not in alias_body
                assert not re.search(r'call ptr @tj_struct_(?:direct|fixed)\(',alias_body), (c,mode,alias_body)
                assert '@tj_fn_mutatePoint(' in body(ir,'escapePoint')
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,stress in itertools.product(('full','generational'),('1','5')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress),'Native references and mutation: PASS')
                prof=profile(run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Native references and mutation: PASS').stderr)
                rows[mode]={'profile':prof,'executions':4};print(f'{c}: {mode}: 4/4 PASS; managed requests={prof["requests"]}',flush=True)
            reports.append({'compiler':str(c),'modes':rows})
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Reference and mutable native ABI qualification: PASS',flush=True)
if __name__=='__main__':main()
