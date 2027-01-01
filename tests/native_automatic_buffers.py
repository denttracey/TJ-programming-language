#!/usr/bin/env python3
"""Checked automatic immutable fusion, optimized/unoptimized parity and heap slope."""
import argparse
from pathlib import Path
import re
import tempfile
from native_elif_only import BASE, MODES, require, run

PROGRAM = '''fn receiver(buf:bytearray)->bytearray:
    println("receiver")
    return buf
fn source(data:bytes)->bytes:
    println("source")
    return data
fn bound(label:string,value:int)->int:
    println(label)
    return value
fn hot(dst:bytearray,src:bytes,n:int):
    for i in 0..n:
        dst.extend(bytesSlice(src,1,3))
        dst.consume(3)
fn manual(dst:bytearray,src:bytes,n:int):
    for i in 0..n:
        dst.extendRange(src,1,3)
        dst.consume(3)
fn text(a:string,b:string,c:string)->string:
    return a+b+c
fn binary(a:bytes,b:bytes,c:bytes)->bytes:
    return a.concat(b).concat(c)
fn late()->string:
    println("late")
    return "c"
fn main():
    let buf=bytearray()
    let src=bytesFromHex("00112233ff")
    let n=parseInt(arg(0))
    if arg(1)=="manual":
        manual(buf,src,n)
    else:
        hot(buf,src,n)
    receiver(buf).extend(bytesSlice(source(src),bound("offset",1),bound("count",3)))
    buf.extend(src.slice(5,0))
    buf.extend(src.slice(0,1))
    try:
        receiver(buf).extend(bytesSlice(source(src),bound("bad offset",-1),bound("bad count",3)))
    catch err:
        println(toString(err))
    try:
        buf.extend(src.slice(4,2))
    catch err:
        println(toString(err))
    try:
        buf.extend(bytesSlice(src,9223372036854775807,1))
    catch err:
        println(toString(err))
    try:
        println(bytesSlice(src,0,-1).decode())
    catch err:
        println(toString(err))
    println(buf.hex())
    println(bytesSlice(src,0,4).decode().encode().hex(),src.slice(5,0).decode())
    println(text("a","\\0",bytesFromHex("c3a9").decode()).encode().hex())
    println(binary(src,bytesFromHex(""),src).hex())
    println("a"+"b"+late())
'''
EXPECTED = ("receiver\nsource\noffset\ncount\nreceiver\nsource\nbad offset\nbad count\n"
            "bytes slice out of range\nbytes slice out of range\nbytes slice out of range\n"
            "bytes slice out of range\n11223300\n00112233 \n6100c3a9\n00112233ff00112233ff\nlate\nabc\n")
SHARED = '''import "native/concurrency"
struct Work:
    buf: bytearray
    src: bytes
fn worker(work:Work)->int:
    let buf=work.buf
    let src=work.src
    for i in 0..100:
        buf.extend(bytesSlice(src,0,1))
    return 1
fn main():
    let src=bytesFromHex("42")
    let buf=bytearray()
    let t=spawn(worker,Work{buf:buf,src:src})
    for i in 0..100:
        buf.extend(src.slice(0,1))
    println(join(t),buf.length(),buf.readAt(199,1).hex())
'''
ARRAY = '''fn constant()->int:
    let a=[]int{10,20,30}
    a[1]=42
    return a[0]+a[1]+a[2]
fn dynamic(i:int)->int:
    let a=[]int{10,20,30}
    return a[i]
fn main():
    println(constant(),dynamic(2))
    try:
        println(dynamic(-1))
    catch err:
        println(toString(err))
'''
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers",nargs="+",type=Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-automatic-") as tmp:
        d=Path(tmp); source=d/"fusion.tj"; source.write_text(PROGRAM)
        shared=d/"shared.tj"; shared.write_text(SHARED)
        array=d/"array.tj"; array.write_text(ARRAY)
        exe=d/"test"; ir=d/"test.ll"
        for c in args.compilers:
            c=c.resolve()
            for mode,flags in (MODES if "stage2" in c.name else {"Go":{}}).items():
                env=dict(BASE,**flags)
                for opt in ("-O0","-O3"):
                    emitted=require(run([c,"emit-ir",source,opt,"-o",ir],env))
                    if mode=="packed":
                        assert f"direct packed lexer module={source}" in emitted.stderr,emitted.stderr
                    ll=ir.read_text()
                    for symbol in ("tj_buffer_extend_slice_raw","tj_bytes_slice_decode_raw","tj_string_concat3","tj_bytes_concat3"):
                        assert ("call ptr @"+symbol+"(" in ll)==(opt=="-O3"),(c,mode,opt,symbol)
                    require(run([c,"build",source,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        counts=[]
                        for n,path in (("100","fused"),("1100","fused"),("100","manual"),("1100","manual")):
                            got=require(run([exe,n,path],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_REQUIRE_GC="1",TJ_RUNTIME_PROFILE="1")))
                            assert got.stdout==EXPECTED,(c,mode,opt,gc,repr(got.stdout))
                            count=re.search(r"TJ GC allocations: requests=(\d+)",got.stderr)
                            assert count,got.stderr
                            counts.append(int(count[1]))
                        if opt=="-O3":
                            assert counts[0]==counts[1] and counts[2]==counts[3],(c,mode,gc,counts)
                        else:
                            assert counts[1]>counts[0],(c,mode,gc,counts)
                        print(f"{c.name} {mode} {opt} {gc}: allocations {counts}, parity PASS",flush=True)
                require(run([c,"build",shared,"-O3","-o",exe],env))
                for gc in ("full","generational"):
                    for fibers in ("0","1"):
                        got=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_REQUIRE_GC="1",TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS="4")))
                        assert got.stdout=="1 200 42\n",(c,mode,gc,fibers,got.stdout)
                require(run([c,"emit-ir",array,"-O3","-o",ir],env))
                ll=ir.read_text()
                constant=re.search(r"define [^\n]*@tj_fn_constant\([^\n]*\{\n(.*?)^\}",ll,re.M|re.S)[1]
                dynamic=re.search(r"define [^\n]*@tj_fn_dynamic\([^\n]*\{\n(.*?)^\}",ll,re.M|re.S)[1]
                assert "alloca [4 x i64]" in constant and "call void @tj_check_array_bounds(" not in constant
                assert "call void @tj_check_array_bounds(" in dynamic
                require(run([c,"build",array,"-O3","-o",exe],env))
                got=require(run([exe],env))
                assert got.stdout.startswith("82 30\n") and ("out of range" in got.stdout or "out of bounds" in got.stdout),(c,mode,got.stdout)
                print(f"{c.name} {mode}: shared append and array bounds PASS",flush=True)

if __name__=="__main__":
    main()
