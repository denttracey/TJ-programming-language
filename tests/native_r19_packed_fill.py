#!/usr/bin/env python3
"""Cross-compiler raw span and monotonic clock regression."""
import os, pathlib, subprocess, sys, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
source='''fn main():
    let p=bytearray()
    let start=monotonicMillis()
    if compilerPackedFill(p,513,4294967295)!=0:
        throw Error("Failure", "wrong first offset")
    if compilerPackedFill(p,0,0)!=513 || compilerPackedFill(p,3,123456789)!=513:
        throw Error("Failure", "wrong offset")
    var i=0
    while i<516:
        var expected=4294967295
        if i>=513:
            expected=123456789
        if compilerPackedGet(p,i)!=expected:
            throw Error("Failure", "wrong word")
        i+=1
    var rejected=0
    try:
        compilerPackedFill(p,-1,0)
    catch err:
        rejected+=1
    try:
        compilerPackedFill(p,1,4294967296)
    catch err:
        rejected+=1
    if rejected!=2 || compilerPackedLen(p)!=516 || monotonicMillis()<start:
        throw Error("Failure", "invalid reservation or clock")
    println("R19 PASS")
'''
env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")}
env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
with tempfile.TemporaryDirectory() as tmp:
    d=pathlib.Path(tmp); src=d/'test.tj'; exe=d/'test'; ll=d/'inspection.ll'; src.write_text(source)
    for c in sys.argv[1:]:
        c=str(pathlib.Path(c).resolve(strict=True))
        public_env=dict(env,TJ_COMPILER_INTERNALS='0')
        r=subprocess.run([c,'emit-ir',str(src),'-O3','-o',str(ll)],env=public_env,cwd=ROOT,capture_output=True,text=True,timeout=120)
        assert r.returncode!=0 and 'compiler-internal operation' in (r.stdout+r.stderr),(c,r.stdout,r.stderr)
        for action,out in [('emit-ir',ll),('build',exe)]:
            subprocess.run([c,action,str(src),'-O3','-o',str(out)],env=env,cwd=ROOT,check=True,timeout=180)
        text=ll.read_text()
        assert 'call i64 @tj_compiler_packed_fill_raw(' in text and 'call i64 @tj_monotonic_millis_raw()' in text,c
        for gc in ['full','generational']:
            r=subprocess.run([str(exe)],env=dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'),capture_output=True,text=True,timeout=120)
            assert r.returncode==0 and r.stdout.strip()=='R19 PASS',(c,gc,r.stdout,r.stderr)
            print(c,gc,'PASS',flush=True)
