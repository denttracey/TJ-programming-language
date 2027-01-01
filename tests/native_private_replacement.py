#!/usr/bin/env python3
"""Phase 4C: checked private replacement, cross-write identity fallbacks."""
import argparse
import itertools
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, direct, require, run
from native_temporary_allocations import body
from native_aggregate_temporaries import profile

PAIR = """struct Pair:
    a:int
    b:int
    f:float
    yes:bool
"""
WORK = PAIR + """fn fixedWork(n:int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.0,yes:true},Pair{a:1,b:2,f:1.0,yes:true}}
    var total=0
    for i in 0..n:
        let index=i%2
        let old=ring[index]
        let other=old
        ring[index]=Pair{a:old.a+1,b:old.b+2,f:-old.f,yes:!old.yes}
        if old.yes:
            total+=1
        if old.f==1.0:
            total+=1
        total+=other.a+other.b
    for j in 0..2:
        let item=ring[j]
        if item.f==1.0:
            total+=1
        total+=item.a+item.b
    return total
fn growingWork(n:int)->int:
    let ring=[]Pair{}
    for i in 0..2:
        push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    var total=0
    for i in 0..n:
        let index=i%2
        let old=ring[index]
        let other=old
        if old.yes:
            total+=1
        if old.f==1.0:
            total+=1
        total+=other.a+other.b
        ring[index]=Pair{a:old.a+1,b:old.b+2,f:-old.f,yes:!old.yes}
    for item in ring:
        if item.f==1.0:
            total+=1
        total+=item.a+item.b
    return total
fn main():
    let n=parseInt(arg(0))
    println(fixedWork(n),growingWork(n))
"""
NEGATIVE = PAIR + """import "native/concurrency"
struct Tagged:
    a:int
    label:string
var published:Pair=Pair{a:0,b:0,f:0.0,yes:false}
fn mark(events:[]int,n:int)->int:
    events[0]=events[0]*10+n
    return n
fn fixedBounds(j:int,events:[]int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.0,yes:true},Pair{a:3,b:4,f:2.0,yes:false}}
    try:
        ring[j]=Pair{a:mark(events,5),b:mark(events,6),f:3.0,yes:false}
    catch msg:string:
        if msg!="array index out of range":
            throw msg
        events[0]=events[0]*10+3
    finally:
        events[0]=events[0]*10+4
    return ring[0].a+ring[1].a+ring[0].b+ring[1].b
fn growBounds(j:int,events:[]int)->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    ring[j]=Pair{a:mark(events,1),b:mark(events,2),f:3.0,yes:false}
    return ring[0].a+ring[0].b
fn growLocal(j:int,events:[]int)->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    try:
        ring[j]=Pair{a:mark(events,5),b:mark(events,6),f:3.0,yes:false}
    catch msg:string:
        if msg!="array index out of range":
            throw msg
        events[0]=events[0]*10+3
    finally:
        events[0]=events[0]*10+4
    return ring[0].a+ring[0].b
fn exits(n:int)->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    var total=0
    for i in 0..n:
        if i==4:
            break
        let old=ring[0]
        if i==1:
            continue
        total+=old.a
        ring[0]=Pair{a:old.a+1,b:old.b,f:old.f,yes:old.yes}
        if i==3:
            return total+ring[0].a
    return total+ring[0].a
fn badRhs(events:[]int)->int:
    events[0]+=1
    throw "rhs"
    return 0
fn rhsError(events:[]int)->int:
    let ring=[]Pair{Pair{a:1,b:2,f:1.0,yes:true}}
    try:
        ring[0]=Pair{a:9,b:badRhs(events),f:3.0,yes:false}
    catch msg:string:
        if msg!="rhs":
            throw msg
    return ring[0].a+ring[0].b
fn oldAfter()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return old.a+ring[0].a
fn oldBranch(flag:bool)->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    if flag:
        ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return old.a+ring[0].a
fn oldLoop(n:int)->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    var total=0
    for i in 0..n:
        total+=old.a
        ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return total
fn repeatedOwner()->int:
    let ring=[]Pair{}
    let p=Pair{a:1,b:2,f:1.0,yes:true}
    for i in 0..2:
        push(ring,p)
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return ring[1].a
fn identicalOwner()->int:
    let p=Pair{a:1,b:2,f:1.0,yes:true}
    let ring=[]Pair{p,p}
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return ring[1].a
fn oldReturn()->Pair:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return old
fn retain(sink:[]Pair,p:Pair):
    push(sink,p)
fn retained()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let sink=[]Pair{}
    retain(sink,ring[0])
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return sink[0].a
fn stash(ring:[]Pair):
    published=ring[0]
fn retainedArray()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    stash(ring)
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return published.a
fn globalEscape()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    published=ring[0]
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return published.a
fn closureEscape()->Callable[int]:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    let read:Callable[int]=lambda[int](: old.a)
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return read
fn worker(p:Pair)->int:
    return p.a
fn shared()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let job=spawn(worker,ring[0])
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    return join(job)
fn mutate(p:Pair):
    p.a=30
fn fieldMutation()->int:
    let ring=[]Pair{}
    push(ring,Pair{a:1,b:2,f:1.0,yes:true})
    let old:Pair=ring[0]
    ring[0]=Pair{a:10,b:20,f:2.0,yes:false}
    mutate(old)
    return ring[0].a+old.a
fn referenceFields()->string:
    let ring=[]Tagged{}
    push(ring,Tagged{a:1,label:"old"})
    let old:Tagged=ring[0]
    ring[0]=Tagged{a:2,label:"new"}
    return old.label+ring[0].label
fn must(flag:bool):
    if !flag:
        throw "replacement mismatch"
fn main():
    must(oldAfter()==11 && oldBranch(false)==2 && oldBranch(true)==11)
    must(oldLoop(12)==12 && repeatedOwner()==1 && identicalOwner()==1)
    must(oldReturn().a==1 && retained()==1 && retainedArray()==1 && globalEscape()==1)
    let f=closureEscape()
    must(f()==1 && shared()==1 && fieldMutation()==40 && referenceFields()=="oldnew")
    let events=[]int{0}
    must(fixedBounds(0,events)==18 && events[0]==564)
    events[0]=0
    must(growLocal(0,events)==11 && events[0]==564)
    must(exits(2)==3 && exits(10)==10)
    for invalid in []int{-1,2,9223372036854775807,(-9223372036854775807-1)}:
        events[0]=0
        must(fixedBounds(invalid,events)==10 && events[0]==5634)
        events[0]=0
        must(growLocal(invalid,events)==3 && events[0]==5634)
        events[0]=0
        try:
            growBounds(invalid,events)
            throw "missing bounds error"
        catch msg:string:
            must(msg=="array index out of range" && events[0]==12)
    events[0]=0
    must(growBounds(0,events)==3 && events[0]==12)
    events[0]=0
    must(rhsError(events)==3 && events[0]==1)
    println("private replacement semantics PASS")
"""

def expected(n):
    a = [1, 1]; b = [2, 2]; f = [1, 1]; yes = [True, True]
    total = 0
    for i in range(n):
        j = i % 2
        total += a[j] + b[j] + int(f[j] == 1) + int(yes[j])
        a[j] += 1; b[j] += 2; f[j] = -f[j]; yes[j] = not yes[j]
    return total + sum(a) + sum(b) + sum(x == 1 for x in f)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers", nargs="+", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-private-replace-") as td:
        d = Path(td); work = d/"work.tj"; neg = d/"neg.tj"; ll=d/"test.ll"; exe=d/"test"
        work.write_text(WORK); neg.write_text(NEGATIVE)
        for ci, cc in enumerate(args.compilers):
            cc = cc.resolve()
            for mode, flags in ({"Go": {}} if ci == 0 else MODES).items():
                env = dict(BASE, **flags, TJ_REQUIRE_GC="1")
                for opt in ("-O2", "-O3"):
                    r = require(run([cc,"emit-ir",work,opt,"-o",ll],env))
                    direct(r,work,mode)
                    ir=ll.read_text(); fixed=body(ir,"fixedWork"); grow=body(ir,"growingWork")
                    assert grow.count("call ptr @tj_struct_direct(")==1,grow
                    assert "@tj_array_set_ref_raw(" not in grow,grow
                    assert all("@tj_field_set_"+t+"_raw(" in grow for t in ("int","float","bool")),grow
                    if opt == "-O3":
                        assert not re.search(r"call ptr @tj_(struct_(?:direct|fixed)|array_fixed)\(",fixed),fixed
                        assert "@tj_array_set_ref_raw(" not in fixed and "@tj_check_array_bounds(" in fixed and "alloca [3 x double]" in fixed,fixed
                    require(run([cc,"build",work,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        counts=[]
                        for n in (100,10100):
                            r=require(run([exe,str(n)],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE="1")))
                            assert r.stdout==f"{expected(n)} {expected(n)}\n",r.stdout
                            counts.append(profile(r.stderr))
                        if opt=="-O3":
                            assert counts[0]==counts[1],(mode,opt,gc,counts)
                        print(f"{cc.name} {mode} {opt} {gc} allocation counters: {counts}",flush=True)
                    # Reference array allocation count must not grow with loop
                    # length in the growable-only -O2 path either.
                    if opt=="-O2":
                        growOnly=d/"grow.tj"
                        growOnly.write_text(WORK.replace("println(fixedWork(n),growingWork(n))","println(growingWork(n))"))
                        require(run([cc,"build",growOnly,opt,"-o",exe],env))
                        for gc in ("full","generational"):
                            counts=[]
                            for n in (100,10100):
                                r=require(run([exe,str(n)],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE="1")))
                                assert r.stdout==f"{expected(n)}\n",r.stdout
                                counts.append(profile(r.stderr))
                            assert counts[0]==counts[1],(mode,opt,gc,counts)
                            print(f"{cc.name} {mode} {opt} {gc} grow-only constant: {counts}",flush=True)
                require(run([cc,"emit-ir",neg,"-O3","-o",ll],env))
                ir=ll.read_text()
                for name in ("oldAfter","oldBranch","oldLoop","repeatedOwner","oldReturn","retained","retainedArray","globalEscape","closureEscape","shared","fieldMutation","referenceFields","fixedBounds","growLocal"):
                    fn=body(ir,name)
                    assert "@tj_array_set_ref_raw(" in fn or re.search(r"@tj_(?:parallel_)?setindex\(",fn),(name,fn)
                    assert "@tj_struct_direct(" in fn or "@tj_struct_fixed(" in fn,(name,fn)
                exits=body(ir,"exits")
                assert exits.count("call ptr @tj_struct_direct(")==1 and "@tj_array_set_ref_raw(" not in exits,exits
                # The older traced-slot optimization may split this literal
                # array, but must still retain two distinct record allocations.
                duplicate=body(ir,"identicalOwner")
                assert duplicate.count("call ptr @tj_struct_direct(")==2 and "@tj_field_set_int_raw(" not in duplicate,duplicate
                semantic=0
                for opt in ("-O0","-O1","-O2","-O3","-Os"):
                    for src in (work,neg):
                        require(run([cc,"build",src,opt,"-o",exe],env))
                        configs=itertools.product(("full","generational"),("0","1"),("0","1")) if opt in ("-O2","-O3") else [("full","0","1"),("generational","1","0")]
                        for gc,fibers,raw in configs:
                            argv=[exe,"12"] if src==work else [exe]
                            r=require(run(argv,dict(env,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers,TJ_UNBOXED_FIELDS=raw,TJ_GC_STRESS_EVERY="1")))
                            assert r.stdout==(f"{expected(12)} {expected(12)}\n" if src==work else "private replacement semantics PASS\n"),r.stdout
                            semantic+=1
                print(f"{cc.name} {mode}: {semantic} semantic configurations PASS",flush=True)

if __name__=="__main__":
    main()
