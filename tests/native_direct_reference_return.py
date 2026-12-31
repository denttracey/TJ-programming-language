#!/usr/bin/env python3
"""Qualify caller-rooted native reference returns and mutable parameter aliasing."""
import argparse
import json
import os
import platform
from pathlib import Path
import re
import tempfile
from native_strict_cfg_regression import BASE, STRICT, run, detail
from native_scalar_constructors import body

FIXTURE = """
struct Packet:
    count:int
    name:string
    data:[]int
fn readName(p:Packet)->string:
    return p.name
fn chooseName(p:Packet,flag:bool)->string:
    if flag:
        return p.name
    return "replacement"
fn loopName(p:Packet,n:int)->string:
    var i=0
    while i<n:
        p.count+=1
        i+=1
    return p.name
fn mutateNames(a:Packet,b:Packet,n:int)->string:
    var i=0
    while i<n:
        a.count+=1
        b.count+=2
        i+=1
    if n>0:
        a.name=b.name
    return a.name
fn readData(p:Packet)->[]int:
    return p.data
fn useName(n:int,flag:bool,data:[]int)->int:
    let p=Packet{count:n,name:"abc",data:data}
    return len(readName(p))+len(chooseName(p,flag))
fn useLoop(n:int,data:[]int)->int:
    let p=Packet{count:3,name:"abc",data:data}
    let value=loopName(p,n)
    return len(value)+p.count
fn useTwo(n:int,data:[]int)->int:
    let a=Packet{count:1,name:"a",data:data}
    let b=Packet{count:2,name:"long",data:data}
    let value=mutateNames(a,b,n)
    return len(value)+len(a.name)+a.count+b.count
fn useAlias(n:int,data:[]int)->int:
    let a=Packet{count:1,name:"same",data:data}
    let value=mutateNames(a,a,n)
    return len(value)+a.count
fn useData(n:int,data:[]int)->int:
    let p=Packet{count:n,name:"abc",data:data}
    let values=readData(p)
    return values[0]+len(values)
fn main():
    let data=[5,6]
    if useName(1,true,data)!=6 || useName(1,false,data)!=14 || useLoop(0,data)!=6 || useLoop(4,data)!=10 || useTwo(0,data)!=5 || useTwo(3,data)!=20 || useAlias(0,data)!=5 || useAlias(3,data)!=14 || useData(1,data)!=7:
        throw Error("Failure", "native reference return mismatch")
    println("Native reference return and aliasing: PASS")
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compilers', nargs='+')
    parser.add_argument('--report-json', type=Path)
    parser.add_argument('--sanitize', action='store_true')
    args = parser.parse_args()
    reports = []
    switches = dict(TJ_COMPILER_SCALAR_CONSTRUCTOR_IR='1',TJ_COMPILER_SCALAR_FIELD_IR='1',
                    TJ_COMPILER_NATIVE_AGGREGATE_ABI='1',TJ_COMPILER_NATIVE_AGGREGATE_MUTATION='1')
    with tempfile.TemporaryDirectory(prefix='tj-native-reference-') as folder:
        folder = Path(folder)
        source = folder/'fixture.tj'
        source.write_text(FIXTURE)
        flags = ['-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-fno-sanitize-recover=all']
        if args.sanitize:
            compiled = run(['clang',*flags,'-pthread','-c','runtime/tj_runtime.c','-o',folder/'runtime.o'],BASE)
            if compiled.returncode: raise RuntimeError(detail(compiled))
        for compiler in args.compilers:
            compiler = str(Path(compiler).resolve(strict=True))
            for refs in ('0','1'):
                settings = dict(STRICT, **switches, TJ_COMPILER_NATIVE_AGGREGATE_REFS=refs)
                irfile,exe = folder/'source.ll', folder/'program'
                emitted = run([compiler,'emit-ir',source,'-O3','-o',irfile],settings)
                if emitted.returncode: raise RuntimeError(detail(emitted))
                ir=irfile.read_text()
                for caller,callee in [('useName','readName'),('useName','chooseName'),('useLoop','loopName'),('useTwo','mutateNames'),('useData','readData')]:
                    text = body(ir,caller)
                    called = 'call i64 @tj_fn___tj_native_aggregate_'+callee+'(' in text
                    assert called==(refs=='1'),(compiler,refs,caller,callee,text)
                    if refs=='1':
                        assert '@tj_struct_' not in text,(caller,text)
                        assert '@tj_gc_enter' in text and 'store ptr null' in text,(caller,text)
                if refs=='1':
                    for callee in ('readName','chooseName','loopName','mutateNames','readData'):
                        clone=body(ir,'__tj_native_aggregate_'+callee)
                        assert clone.startswith('define internal i64 ') and 'store ptr' in clone,(callee,clone)
                    assert '@tj_fn___tj_native_aggregate_mutateNames' not in body(ir,'useAlias')
                if args.sanitize:
                    annotated = folder/'san.ll'
                    annotated.write_text(re.sub(r'(?m)^(define [^\n]*?)\s*\{$',r'\1 sanitize_address {',ir))
                    program = run(['clang',*flags,'-Wno-override-module','-c',annotated,'-o',folder/'program.o'],BASE)
                    if program.returncode: raise RuntimeError(detail(program))
                    extra = ['-ldl','-lm'] if platform.system()=='Linux' else []
                    linked = run(['clang',*flags,folder/'program.o',folder/'runtime.o','-pthread',*extra,'-o',exe],BASE)
                else:
                    linked=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',irfile,exe,'-O3'],BASE)
                if linked.returncode: raise RuntimeError(detail(linked))
                for gc in ('full','generational'):
                    result=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1',ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1'))
                    assert result.returncode==0 and result.stdout==b'Native reference return and aliasing: PASS\n',detail(result)
                    reports.append(dict(compiler=compiler,refs=refs,gc=gc,pass_=True))
    if args.report_json: args.report_json.write_text(json.dumps(dict(reports=reports),indent=2)+'\n')
    print(f'Native rooted reference returns: {len(reports)} executions PASS')

if __name__=='__main__': main()
