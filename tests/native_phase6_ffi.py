#!/usr/bin/env python3
"""Platform C ABI, bounded pointer tokens, callbacks, and explicit native imports."""
import argparse,os,sys,tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, direct, require, run

C = r'''
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include <pthread.h>
typedef struct { int32_t a; double b; } Pair;
typedef struct { Pair p; uint16_t c; } Nested;
int64_t sum8(int32_t a,int32_t b,int32_t c,int32_t d,int32_t e,int32_t f,int32_t g,int32_t h) {
    return (int64_t)a+b+c+d+e+f+g+h;
}
Pair pair(Pair x) { return (Pair){x.a+1,x.b+0.5}; }
Nested nested(Nested n) { n.p.a+=5; n.c+=1; return n; }
uint64_t unsigned64(uint64_t x) { return x; }
int8_t signed8(int8_t x) { return x; }
float float32(float x) { return x+0.5f; }
double variadic(int32_t count,...) {
    va_list ap; va_start(ap,count); double s=0;
    for(int i=0;i<count;i++) s+=va_arg(ap,double);
    va_end(ap); return s;
}
int32_t apply(int32_t (*f)(int32_t,int32_t),int32_t a,int32_t b) { return f(a,b)+f(b,a); }
Pair apply_pair(Pair (*f)(Pair),Pair p) { return f(p); }
void fill(void *p) { memcpy(p,"abc",3); }
const char *greet(void) { return "hello"; }
void *same(void *p) { return p; }
void *null_pointer(void) { return 0; }
struct ThreadArgs { int32_t (*f)(int32_t,int32_t); };
static void *other_thread(void *p) {
    struct ThreadArgs *a=p; (void)a->f(2,3); return 0;
}
void foreign_thread(int32_t (*f)(int32_t,int32_t)) {
    pthread_t t; struct ThreadArgs a={f};
    if (!pthread_create(&t,0,other_thread,&a)) pthread_join(t,0);
}
'''
SOURCE = '''import "native/ffi"
import "native/concurrency"
fn callback(values:[]any)->any:
    return asInt(values[0])*2+asInt(values[1])
fn pairCallback(values:[]any)->any:
    let p=values[0]
    return []any{asInt(ffiField(p,0))+2,asFloat(ffiField(p,1))+1.5}
fn failing(values:[]any)->any:
    throw "callback exception"
fn worker(path:string)->int:
    return asInt(ffiCall(path,"sum8",["i64","i32","i32","i32","i32","i32","i32","i32","i32"],[]any{1,2,3,4,5,6,7,8}))
fn main():
    let lib=arg(0)
    println(worker(lib))
    let p=ffiCall(lib,"pair",["struct(i32,f64)","struct(i32,f64)"],[]any{[]any{3,2.5}})
    println(asInt(ffiField(p,0)),asFloat(ffiField(p,1)))
    let n=ffiCall(lib,"nested",["struct(struct(i32,f64),u16)","struct(struct(i32,f64),u16)"],[]any{[]any{[]any{2,5.5},600}})
    println(asInt(ffiField(ffiField(n,0),0)),asFloat(ffiField(ffiField(n,0),1)),asInt(ffiField(n,1)))
    println(asFloat(ffiCall(lib,"variadic",["f64","i32","...","f64","f64","f64"],[]any{3,1.5,2.5,3.5})))
    println(asInt(ffiCall(lib,"unsigned64",["u64","u64"],[]any{-1})),asInt(ffiCall(lib,"signed8",["i8","i8"],[]any{-128})),asFloat(ffiCall(lib,"float32",["f32","f32"],[]any{1.5})))
    let b=ffiAlloc(3)
    ffiWrite(b,0,"xyz".encode())
    println(ffiRead(b,0,3).decode())
    ffiCall(lib,"fill",["void","ptr"],[]any{b})
    println(ffiRead(b,0,3).decode())
    let f=ffiSymbol(lib,"greet")
    println(asString(ffiCallPtr(f,["cstring"],[]any{})),ffiIsNull(f))
    let empty=ffiCall(lib,"null_pointer",["ptr"],[]any{})
    println(ffiIsNull(empty),ffiIsNull(ffiCall(lib,"same",["ptr","ptr"],[]any{empty})))
    ffiFree(b)
    try:
        ffiRead(b,0,1)
        throw "unreachable"
    catch err:
        println(toString(err))
    try:
        ffiFree(b)
        throw "unreachable"
    catch err:
        println(toString(err))
    let h=ffiHandler(callback)
    println(asInt(ffiCall(lib,"apply",["i32","callback(i32,i32,i32)","i32","i32"],[]any{h,3,4})))
    # Start parallel execution before the next callback, exercising
    # mutator reentry and GC handoff while worker scheduling is active.
    let job=spawn(worker,lib)
    println(asInt(ffiCall(lib,"apply",["i32","callback(i32,i32,i32)","i32","i32"],[]any{h,3,4})))
    let hp=ffiHandler(pairCallback)
    let result=ffiCall(lib,"apply_pair",["struct(i32,f64)","callback(struct(i32,f64),struct(i32,f64))","struct(i32,f64)"],[]any{hp,[]any{3,2.5}})
    println(asInt(ffiField(result,0)),asFloat(ffiField(result,1)))
    try:
        ffiCall(lib,"apply",["i32","callback(i32,i32,i32)","i32","i32"],[]any{ffiHandler(failing),3,4})
        throw "unreachable"
    catch err:
        println(toString(err))
    try:
        ffiCall(lib,"foreign_thread",["void","callback(i32,i32,i32)"],[]any{h})
        throw "unreachable"
    catch err:
        println(toString(err))
    try:
        ffiCall(lib,"variadic",["f64","i32","...","f32"],[]any{1,1.5})
        throw "unreachable"
    catch err:
        println(toString(err))
    try:
        ffiCall(lib,"pair",["struct(i32,,f64)","struct(i32,f64)"],[]any{[]any{3,2.5}})
        throw "unreachable"
    catch err:
        println(toString(err))
    try:
        ffiCall(lib,"signed8",["i8","i8"],[]any{128})
        throw "unreachable"
    catch err:
        println(toString(err))
    println(join(job))
'''
EXPECTED = """36
4 3
7 5.5 601
7.5
-1 -128 2
xyz
abc
hello false
true true
invalid FFI buffer span
FFI buffer is not owned, already freed or in use
21
21
5 4
callback exception
FFI callback failed or invoked on a foreign thread
invalid FFI signature or argument
invalid FFI signature or argument
invalid FFI signature or argument
36
"""
# Representative service entry point from every public native module.
SERVICES = {
    "archive":"archiveCRC32(bytes(0))",
    "bittorrent":"httpSeedPiece",
    "compression":"gzipNativeAvailable()",
    "concurrency":"taskYield()",
    "crypto":"sha1Bytes(\"x\".encode())",
    "ffi":"ffiAlloc(1)",
    "filesystem":"fileExists(\"/x\")",
    "gui":"guiNativeOpen",
    "math":"mathNativeUnary",
    "network":"tcpConnect(\"localhost\",1)",
    "process":"runProcess(\"echo\",[]string{})",
    "sqlite":"dbFileOpen",
    "tls":"tlsNativeAvailable()",
}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers",nargs="+",type=Path); a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-phase6-ffi-") as tmp:
        d=Path(tmp); c=d/"fixture.c"; c.write_text(C)
        lib=d/("fixture.dylib" if sys.platform=="darwin" else "fixture.so")
        require(run([os.getenv("CC","clang"),"-dynamiclib" if sys.platform=="darwin" else "-shared","-fPIC","-pthread",c,"-o",lib],BASE))
        src=d/"ffi.tj"; src.write_text(SOURCE)
        exe=d/"ffi"; ir=d/"ffi.ll"; neg=d/"bad.tj"
        for compiler in a.compilers:
            compiler=compiler.resolve()
            modes=MODES if "stage2" in compiler.name else {"Go":{}}
            for mode,flags in modes.items():
                env=dict(BASE,**flags)
                for opt in ("-O0","-O3","-Os"):
                    emitted=require(run([compiler,"emit-ir",src,opt,"-o",ir],env))
                    direct(emitted,src,mode)
                    assert "call ptr @tj_ffi_handler(ptr @tj_fn_callback)" in ir.read_text()
                    require(run([compiler,"build",src,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        for fibers in ("0","1"):
                            got=require(run([exe,lib],dict(env,TJ_GC_MODE=gc,TJ_REQUIRE_GC="1",TJ_GC_STRESS_EVERY="1",TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS="4")))
                            assert got.stdout==EXPECTED,(compiler,mode,opt,gc,fibers,got.stdout,got.stderr)
                for module,expr in SERVICES.items():
                    neg.write_text("fn main():\n    "+expr+"\n")
                    got=run([compiler,"check",neg],env)
                    assert got.returncode and f'requires import "native/{module}"' in got.stderr,(module,got.stderr)
                # Module access is local, not transitive, and interpolation is checked.
                neg.write_text('fn main():\n    let data="x".encode()\n    println(f"{sha1Bytes(data)}")\n')
                got=run([compiler,"check",neg],env)
                assert got.returncode and 'requires import "native/crypto"' in got.stderr,got.stderr
                neg.write_text('import "native/ffi"\nfn nope(n:int)->int:\n    return n\nfn main():\n    ffiHandler(nope)\n')
                got=run([compiler,"check",neg],env)
                assert got.returncode and "ffiHandler requires" in got.stderr,got.stderr
                print(f"{compiler.name} {mode}: 12 native executions, {len(SERVICES)} service import rejections, callback checks PASS",flush=True)
if __name__=="__main__":main()
