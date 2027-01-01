#!/usr/bin/env python3
"""Explicit native imports, trusted scalar C ABI and allocation-free buffer spans."""
import argparse
import os
from pathlib import Path
import re
import sys
import tempfile
from native_elif_only import BASE, MODES, require, run

FFI = '''import "native/concurrency"
import "native/ffi"
fn worker(path:string)->int:
    return asInt(ffiCall(path,"sum",["i64","i64","i64"],[]any{40,2}))
fn main():
    let path=arg(0)
    println(worker(path))
    println(asFloat(ffiCall(path,"mixed",["f64","i32","f64","i64","cstring"],[]any{2,1.5,40,"abc"})))
    println(asInt(ffiCall(path,"zero",["i32"],[]any{})))
    ffiCall(path,"nothing",["void"],[]any{})
    let t=spawn(worker,path)
    println(join(t))
    try:
        ffiCall(path,"missing",["i32"],[]any{})
    catch err:
        println(toString(err))
    try:
        ffiCall(path,"zero",["i32","i32"],[]any{2147483648})
    catch err:
        println(toString(err))
    try:
        ffiCall(path,"mixed",["f64","i32","f64","i64","cstring"],[]any{2,1.5,40,"a\\0b"})
    catch err:
        println(toString(err))
'''
C_SOURCE = """#include <stdint.h>
#include <string.h>
int64_t sum(int64_t a,int64_t b){return a+b;}
double mixed(int32_t a,double b,int64_t c,const char *d){return a+b+c+strlen(d);}
int32_t zero(void){return 7;}
void nothing(void){}
"""
FFI_EXPECTED = "42\n46.5\n7\n42\nFFI library or symbol unavailable\ninvalid FFI signature or argument\ninvalid FFI signature or argument\n"
BUFFER = '''fn hot(dst:bytearray,source:bytes,n:int):
    for i in 0..n:
        dst.extendRange(source,1,3)
        dst.consume(3)
fn main():
    let buf=bytearray()
    let source=bytesFromHex("00112233ff")
    hot(buf,source,parseInt(arg(0)))
    buf.extendRange(source,1,3)
    let before=buf.freeze()
    buf.extendRange(buf,0,3)
    println(before.hex(),buf.hex())
    buf.extendRange(buf,6,0)
    try:
        buf.extendRange(source,-1,3)
    catch err:
        println(toString(err))
    try:
        buf.extendRange(source,4,2)
    catch err:
        println(toString(err))
    println(buf.hex())
'''
SHARED = '''import "native/concurrency"
fn worker(buf:bytearray)->int:
    for i in 0..200:
        buf.extendRange(buf,0,1)
    return 1
fn main():
    let buf=bytearray()
    buf.extend(bytesFromHex("42"))
    let t=spawn(worker,buf)
    for i in 0..200:
        buf.extendRange(buf,0,1)
    println(join(t),buf.length(),buf.readAt(400,1).hex())
'''
BUFFER_EXPECTED = "112233 112233112233\ninvalid bytearray operation\ninvalid bytearray operation\n112233112233\n"
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers",nargs="+",type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-phase5-") as tmp:
        d=Path(tmp)
        lib=d/("native.dylib" if sys.platform=="darwin" else "native.so")
        c=d/"native.c"; c.write_text(C_SOURCE)
        require(run([os.getenv("CC","clang"),"-dynamiclib" if sys.platform=="darwin" else "-shared","-fPIC",c,"-o",lib],BASE))
        ffi=d/"ffi.tj"; ffi.write_text(FFI)
        buf=d/"buffer.tj"; buf.write_text(BUFFER)
        shared=d/"shared.tj"; shared.write_text(SHARED)
        exe=d/"test"; ir=d/"test.ll"; neg=d/"negative.tj"
        for compiler in a.compilers:
            compiler=compiler.resolve()
            modes=MODES if "stage2" in compiler.name else {"Go":{}}
            for mode,flags in modes.items():
                env=dict(BASE,**flags)
                for opt in ("-O0","-O3"):
                    require(run([compiler,"build",ffi,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        for fibers in ("0","1"):
                            got=require(run([exe,lib],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS="4")))
                            assert got.stdout==FFI_EXPECTED,(compiler,mode,opt,gc,fibers,got.stdout)
                for expr in ('ffiCall("x","y",["void"],[]any{})','(ffiCall)("x","y",["void"],[]any{})','f"{ffiCall(path,path,[],[])}"'):
                    neg.write_text('fn main():\n    let path="x"\n    println('+expr+')\n')
                    got=run([compiler,"check",neg],env)
                    assert got.returncode and 'requires import "native/ffi"' in got.stderr,(expr,got.stderr)
                neg.write_text('import "native/no_such_module"\nfn main():\n    println(0)\n')
                assert run([compiler,"check",neg],env).returncode
                # A native import grants access to this file, not its dependencies.
                helper=d/"helper.tj"
                helper.write_text('fn callNative(path:string)->any:\n    return ffiCall(path,"zero",["i32"],[]any{})\n')
                neg.write_text('import "native/ffi"\nimport "./helper.tj"\nfn main():\n    println(callNative(arg(0)))\n')
                got=run([compiler,"check",neg],env)
                assert got.returncode and 'requires import "native/ffi"' in got.stderr,got.stderr
                neg.write_text('fn main():\n    # ffiCall in prose\n    println("ffiCall", `ffiCall`)\n')
                require(run([compiler,"check",neg],env))
                require(run([compiler,"emit-ir",buf,"-O3","-o",ir],env))
                assert "call ptr @tj_buffer_extend_range_raw(" in ir.read_text()
                require(run([compiler,"build",buf,"-O3","-o",exe],env))
                for gc in ("full","generational"):
                    counts=[]
                    for n in ("100","10100"):
                        got=require(run([exe,n],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_RUNTIME_PROFILE="1")))
                        assert got.stdout==BUFFER_EXPECTED,got.stdout
                        profile=re.search(r"TJ GC allocations: requests=(\d+)",got.stderr)
                        assert profile,got.stderr
                        counts.append(int(profile.group(1)))
                    assert counts[0]==counts[1],(compiler,mode,gc,counts)
                    print(f"{compiler.name} {mode} {gc}: buffer allocations {counts}; FFI PASS",flush=True)
                require(run([compiler,"build",shared,"-O3","-o",exe],env))
                for gc in ("full","generational"):
                    for fibers in ("0","1"):
                        got=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS="4")))
                        assert got.stdout=="1 401 42\n",(compiler,mode,gc,fibers,got.stdout)
                print(f"{compiler.name} {mode}: 4 shared buffer configurations PASS",flush=True)
if __name__=="__main__":
    main()
