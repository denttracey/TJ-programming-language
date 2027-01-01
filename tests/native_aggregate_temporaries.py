#!/usr/bin/env python3
"""Default scalar fields and checked read-only private struct-array projection."""
import argparse
import itertools
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, direct, require, run
from native_temporary_allocations import body

PAIR = '''struct Pair:
    a:int
    b:int
    f:float
    yes:bool
'''
ALLOC = PAIR + '''fn readPair(i:int,n:int)->int:
    let ring=[]Pair{Pair{a:n,b:n+1,f:1.5,yes:true},Pair{a:n+2,b:n+3,f:3.5,yes:false}}
    let alias=ring
    let item=alias[i]
    let other=item
    return item.a+other.b
fn localWork(n:int,data:bytes)->int:
    var s=0
    for i in 0..n:
        let p=Pair{a:i,b:i+1,f:1.5,yes:true}
        let alias=p
        alias.b+=len(data)
        s+=p.a+alias.b
    return s
fn main():
    let n=parseInt(arg(0))
    var sum=0
    for i in 0..n:
        sum+=readPair(i%2,i)
    println(sum,localWork(n,bytes.fromhex("01")))
'''
SEMANTICS = PAIR + '''import "native/concurrency"
fn makePair(n:int)->Pair:
    return Pair{a:n,b:n+1,f:1.5,yes:true}
fn mutate(p:Pair,n:int):
    p.a=n
    p.b=n+1
    p.f=0.25
    p.yes=false
fn projected(i:int,n:int,events:[]int)->int:
    let ring=[]Pair{Pair{a:n,b:n+1,f:1.5,yes:true},Pair{a:n+2,b:n+3,f:3.5,yes:false}}
    let alias=ring
    let item=alias[i]
    events[0]+=1
    let other=item
    if other.yes && item.f==1.5:
        return other.a+item.b
    if !item.yes && other.f==3.5:
        return item.a+other.b
    return -1
fn loopRead(n:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    var total=0
    for i in 0..n:
        if i==6:
            break
        let item=ring[i%2]
        if i%3==0:
            continue
        total+=item.a+item.b
    return total
fn reassigned(flag:bool,i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    var item:Pair=ring[i]
    if flag:
        item=ring[1-i]
    item.a=10
    return ring[0].a+ring[1].a
fn retainInto(sink:[]Pair,p:Pair):
    push(sink,p)
fn retainedCall(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let sink=[]Pair{}
    retainInto(sink,ring[i])
    return sink[0].a+ring[i].b
fn replaced(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let old=ring[i]
    ring[i]=Pair{a:10,b:20,f:0.25,yes:false}
    return old.a+ring[i].a
fn changed(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let old=ring[i]
    old.a=10
    return ring[i].a
fn returned(i:int)->Pair:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    return ring[i]
fn opaque(p:Pair)->int:
    p.a=40
    return p.a
fn callEscape(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let item=ring[i]
    let value=opaque(item)
    return value+ring[i].a
fn worker(ring:[]Pair)->int:
    return ring[0].a+ring[1].b
fn shared(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let job=spawn(worker,ring)
    return join(job)+i
fn must(ok:bool):
    if !ok:
        throw "aggregate semantics mismatch"
fn main():
    let p=makePair(7)
    let alias=p
    mutate(p,11)
    must(alias.a==11 && alias.b==12 && alias.f==0.25 && !alias.yes)
    let events=[]int{0}
    must(projected(0,3,events)==7 && projected(1,3,events)==11)
    must(events[0]==2)
    for invalid in []int{-1,2,9223372036854775807,(-9223372036854775807-1)}:
        try:
            projected(invalid,3,events)
            throw "missing array bounds error"
        catch err:string:
            must(err=="array index out of range")
        finally:
            events[0]+=10
    must(events[0]==42)
    must(replaced(0)==11 && replaced(1)==13 && changed(1)==10)
    let old=returned(1)
    must(old.a==3 && old.b==4)
    must(callEscape(0)==80 && shared(0)==5 && shared(1)==6)
    must(loopRead(10)==20 && reassigned(false,0)==13 && reassigned(true,0)==11)
    must(retainedCall(0)==3 && retainedCall(1)==7)
    println("aggregate semantics PASS")
'''
ESCAPES = PAIR + '''var published:Pair = Pair{a:0,b:0,f:0.0,yes:false}
fn globalEscape(i:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    published=ring[i]
    return published.a
fn closureEscape(i:int)->Callable[int]:
    let ring=[]Pair{Pair{a:1,b:2,f:1.5,yes:true},Pair{a:3,b:4,f:3.5,yes:false}}
    let item:Pair=ring[i]
    let read:Callable[int]=lambda[int](: item.a+item.b)
    return read
fn main():
    if globalEscape(1)!=3 || published.b!=4:
        throw "global alias"
    let f=closureEscape(0)
    if f()!=3:
        throw "closure alias"
    println("aggregate escapes PASS")
'''

def managed(fn):
    return re.search(r'call ptr @tj_(struct_(?:fixed|direct)|array_fixed)\(',fn)

def profile(stderr):
    m=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',stderr)
    assert m,stderr
    return tuple(map(int,m.groups()))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs='+',type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-aggregate-temporaries-') as td:
        d=Path(td)
        alloc,sem,esc=(d/n for n in ('alloc.tj','semantics.tj','escapes.tj'))
        alloc.write_text(ALLOC);sem.write_text(SEMANTICS);esc.write_text(ESCAPES)
        ll=d/'probe.ll';exe=d/'program'
        for ci,c in enumerate(a.compilers):
            c=c.resolve();stage='Stage 0' if ci==0 else 'Stage 2'
            for mode,flags in ({'Go':{}} if ci==0 else MODES).items():
                env=dict(BASE,**flags,TJ_REQUIRE_GC='1')
                r=require(run([c,'emit-ir',alloc,'-O3','-o',ll],env))
                direct(r,alloc,mode)
                ir=ll.read_text();read=body(ir,'readPair');local=body(ir,'localWork')
                assert not managed(read) and not managed(local),(read,local)
                assert '@tj_array_index_ref_raw(' not in read and '@tj_field_int(' not in read,read
                assert 'alloca [3 x i64]' in read and read.count('call void @tj_check_array_bounds(')==2,read
                assert '@tj_field_set_int_raw(' not in local and '@tj_field_int(' not in local,local
                assert 'call ptr @tj_int(' not in local,local
                require(run([c,'build',alloc,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    counts=[]
                    for n in (100,10100):
                        r=require(run([exe,str(n)],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE='1')))
                        assert r.stdout==f'{n*n+2*n} {n*n+n}\n',r.stdout
                        counts.append(profile(r.stderr))
                    assert counts[0]==counts[1],(stage,mode,gc,counts)
                    print(f'{stage} {mode} {gc}: constant aggregate allocations {counts[0]} over 100 -> 10100 iterations',flush=True)
                require(run([c,'emit-ir',sem,'-O3','-o',ll],env))
                ir=ll.read_text()
                ctor=body(ir,'makePair');mutate=body(ir,'mutate');projected=body(ir,'projected')
                assert 'call ptr @tj_struct_direct(' in ctor and not re.search(r'call ptr @tj_(int|float|bool)\(',ctor),ctor
                assert all('@tj_field_set_'+t+'_raw(' in mutate for t in ('int','float','bool')),mutate
                assert not re.search(r'call ptr @tj_(int|float|bool)\(',mutate),mutate
                assert not managed(projected) and '@tj_array_index_ref_raw(' not in projected,projected
                assert 'alloca [3 x double]' in projected and 'alloca [3 x i1]' in projected and '@tj_check_array_bounds(' in projected,projected
                loop=body(ir,'loopRead')
                assert not managed(loop) and '@tj_check_array_bounds(' in loop,loop
                assert not managed(body(ir,'replaced')) and '@tj_array_set_ref_raw(' not in body(ir,'replaced')
                for name in ('changed','returned','callEscape','shared','reassigned','retainedCall'):
                    fn=body(ir,name)
                    assert '@tj_struct_direct(' in fn and '@tj_array_fixed(' in fn,(name,fn)
                for opt in ('-O0','-O1','-O2','-O3','-Os'):
                    require(run([c,'build',sem,opt,'-o',exe],env))
                    cfg=list(itertools.product(('full','generational'),('0','1'),('0','1'))) if opt in ('-O0','-O3') else [('full','0','1'),('generational','1','0')]
                    for gc,fibers,raw in cfg:
                        r=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers,TJ_UNBOXED_FIELDS=raw,TJ_GC_STRESS_EVERY='1')))
                        assert r.stdout=='aggregate semantics PASS\n',r.stdout
                # Independent disabled-mode IR and runtime fallback.
                boxed=dict(env,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR='0',TJ_COMPILER_SCALAR_FIELD_IR='0',TJ_COMPILER_DIRECT_FIELDS='0')
                require(run([c,'emit-ir',sem,'-O3','-o',ll],boxed))
                ir=ll.read_text()
                assert '@tj_struct_fixed(' in body(ir,'makePair') and '@tj_struct_direct(' not in body(ir,'makePair')
                assert re.search(r'call ptr @tj_(?:parallel_)?setfield\(',body(ir,'mutate')) and '@tj_array_fixed(' in body(ir,'projected')
                require(run([c,'build',sem,'-O3','-o',exe],boxed))
                for gc in ('full','generational'):
                    assert require(run([exe],dict(boxed,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))).stdout=='aggregate semantics PASS\n'
                require(run([c,'emit-ir',esc,'-O3','-o',ll],env))
                ir=ll.read_text()
                for name in ('globalEscape','closureEscape'):
                    assert managed(body(ir,name)),(name,body(ir,name))
                require(run([c,'build',esc,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    assert require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))).stdout=='aggregate escapes PASS\n'
                print(f'{stage} {mode}: 26 semantic configurations, bounds and managed escape fallbacks PASS',flush=True)

if __name__=='__main__':
    main()
