#!/usr/bin/env python3
"""Bounded raw byte keys and nonescaping scalar-array temporaries."""
import argparse
import itertools
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, direct, require, run

ALLOC = '''fn byteWork(data:bytes, n:int)->int:
    var sum=0
    for i in 0..n:
        sum+=data[i%4]
    return sum
fn privateWork(i:int)->int:
    let xs=[]int{i,i+2,i+4}
    xs[i%3]+=3
    return xs[0]+xs[1]+xs[2]
fn freshWork(n:int)->int:
    var sum=0
    for i in 0..n:
        sum+=privateWork(i)
    return sum
fn main():
    let n=parseInt(arg(0))
    let data=bytes.fromhex("00ff0102")
    println(byteWork(data,n),freshWork(n))
'''

SEMANTICS = '''import "native/concurrency"
fn byteRead(b:bytes,i:int)->int:
    return b[i]
fn bufferRead(b:bytearray,i:int)->int:
    return b[i]
fn privateInt(i:int,write:bool)->int:
    let a=[]int{10,20,30}
    if write:
        a[i]=7
    return a[i]
fn privateFloat(i:int)->float:
    let a=[]float{1.5,3.0}
    a[i]+=0.5
    return a[i]
fn privateBool(i:int)->bool:
    let a=[]bool{true,false}
    a[i]=!a[i]
    return a[i]
fn extended(i:int)->int:
    let a=[]int{4,5}
    if i==1:
        println("extended")
    return a[i]
fn returned(n:int)->[]int:
    return []int{n,n+1}
fn opaque(a:[]int)->int:
    return a[1]
fn callEscape(n:int)->int:
    let a=[]int{n,n+1}
    return opaque(a)
fn resized(n:int)->int:
    let a=[]int{n,n+1}
    push(a,n+2)
    return a[2]
fn nonentry(flag:bool)->int:
    if flag:
        let a=[]int{8,9}
        return a[0]
    return 0
fn reader(b:bytearray)->int:
    var s=0
    for i in 0..100:
        s+=bufferRead(b,i%2)
    return s
fn requireEqual(ok:bool):
    if !ok:
        throw "temporary semantics mismatch"
fn main():
    let data=bytes.fromhex("00ff")
    let b=bytearray()
    b.append(0)
    b.append(255)
    requireEqual(byteRead(data,0)==0 && byteRead(data,1)==255)
    requireEqual(bufferRead(b,0)==0 && bufferRead(b,1)==255)
    requireEqual(privateInt(0,false)==10 && privateInt(2,true)==7)
    requireEqual(privateFloat(1)==3.5 && !privateBool(0) && privateBool(1))
    requireEqual(extended(1)==5)
    let escaped=returned(5)
    escaped[0]=8
    requireEqual(escaped[0]==8 && escaped[1]==6)
    requireEqual(callEscape(7)==8 && resized(7)==9 && nonentry(true)==8)
    for invalid in []int{-1,2,9223372036854775807,(-9223372036854775807-1)}:
        try:
            byteRead(data,invalid)
            throw "missing bytes bounds error"
        catch err:string:
            requireEqual(err=="bytes index out of range")
        try:
            bufferRead(b,invalid)
            throw "missing buffer bounds error"
        catch err:string:
            requireEqual(err=="bytes index out of range")
        var index=invalid
        if invalid==2:
            index=3
        try:
            privateInt(index,false)
            throw "missing array read bounds error"
        catch err:string:
            requireEqual(err=="array index out of range")
        try:
            privateInt(index,true)
            throw "missing array write bounds error"
        catch err:string:
            requireEqual(err=="array index out of range")
    let a=spawn(reader,b)
    let c=spawn(reader,b)
    requireEqual(join(a)+join(c)==25500)
    println("temporary allocation semantics PASS")
'''

def body(ir, name):
    m = re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\n.*?^}', ir, re.M|re.S)
    assert m, name
    return m.group()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs='+',type=Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-temporary-') as tmp:
        d=Path(tmp)
        alloc=d/'alloc.tj'; sem=d/'sem.tj'; ll=d/'probe.ll'; exe=d/'program'
        alloc.write_text(ALLOC);sem.write_text(SEMANTICS)
        for ci,c in enumerate(args.compilers):
            c=c.resolve(); stage='Stage 0' if ci==0 else 'Stage 2'
            for mode,flags in ({'Go':{}} if ci==0 else MODES).items():
                env=dict(BASE,**flags,TJ_REQUIRE_GC='1')
                r=require(run([c,'emit-ir',alloc,'-O3','-o',ll],env))
                direct(r,alloc,mode)
                assert 'text_imports=0 legacy_escape=0' in r.stderr,r.stderr
                ir=ll.read_text()
                assert '@tj_array_index_int_raw(' in body(ir,'byteWork')
                assert 'call ptr @tj_int(' not in body(ir,'byteWork')
                assert 'alloca [4 x i64]' in body(ir,'privateWork')
                assert '@tj_check_array_bounds(' in body(ir,'privateWork')
                assert '@tj_array_int_fixed(' not in body(ir,'privateWork')
                require(run([c,'build',alloc,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    counts=[]
                    for n in (100,10100):
                        r=require(run([exe,str(n)],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE='1')))
                        assert r.stdout==f'{n//4*258} {3*n*(n-1)//2+9*n}\n',r.stdout
                        m=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',r.stderr)
                        assert m,r.stderr
                        counts.append(m.groups())
                    assert counts[0]==counts[1],(stage,mode,gc,counts)
                    print(f'{stage} {mode} {gc}: constant allocations {counts[0]} over 100 -> 10100 iterations',flush=True)
                require(run([c,'emit-ir',sem,'-O3','-o',ll],env))
                ir=ll.read_text()
                for name,typ in [('privateInt','i64'),('privateFloat','double'),('privateBool','i1'),('extended','i64')]:
                    fn=body(ir,name)
                    assert re.search(r'alloca \[\d+ x '+typ+r'\]',fn),name
                    assert '@tj_check_array_bounds(' in fn,name
                    assert not re.search(r'call ptr @tj_array_(?:int|float|bool)_fixed\(',fn),name
                for name in ('returned','callEscape','resized','nonentry'):
                    assert '@tj_array_int_fixed(' in body(ir,name),name
                for name in ('byteRead','bufferRead'):
                    assert '@tj_array_index_int_raw(' in body(ir,name),name
                    assert 'call ptr @tj_int(' not in body(ir,name),name
                for opt in ('-O0','-O1','-O2','-O3','-Os'):
                    require(run([c,'build',sem,opt,'-o',exe],env))
                    configurations=list(itertools.product(('full','generational'),('0','1'),('0','1'))) if opt in ('-O0','-O3') else [('full','0','1'),('generational','1','0')]
                    for gc,fibers,raw in configurations:
                        # Stress every allocation; shared bytearray read retains its guard.
                        r=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers,TJ_UNBOXED_ARRAYS=raw,TJ_GC_STRESS_EVERY='1')))
                        assert r.stdout=='extended\ntemporary allocation semantics PASS\n',r.stdout
                print(f'{stage} {mode}: 22 semantic configurations, bounds and escape fallbacks PASS',flush=True)
if __name__=='__main__':
    main()
