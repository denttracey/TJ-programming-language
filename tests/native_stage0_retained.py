#!/usr/bin/env python3
"""Strict retained module executions on both compiler implementations."""
import os, pathlib, subprocess, sys, tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1];os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
# Strict retained module qualification.
BASE['TJ_COMPILER_BACKEND']='strict'
BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1')
STRICT=dict(BASE,TJ_COMPILER_FINAL_TRACE='1')
def run(args,env=BASE,success=True):
    p=subprocess.run([str(v) for v in args],env=env,capture_output=True,timeout=300)
    assert (p.returncode==0)==success,(args,p.returncode,p.stdout[-3000:],p.stderr[-3000:]);return p
with tempfile.TemporaryDirectory(prefix='tj-stage0-records-') as td:
    d=pathlib.Path(td); ll=d/'fixture.ll'; exe=d/'fixture'
    wide=d/'wide.tj'
    wide.write_text('struct Wide:\n'+''.join(f'    f{i}: string\n' for i in range(80))+'\nfn wide()->Wide:\n    return Wide{'+','.join(f'f{i}: "{i}"' for i in range(80))+'}\nfn main():\n    let x=wide()\n    println(x.f0,x.f64,x.f79)\n')
    cleanup=d/'finally.tj'
    cleanup.write_text('fn number(n:int)->int:\n    try:\n        if n==0:\n            throw Error("Failure", "bad")\n        return n+1\n    catch e:Error:\n        return -1\n    finally:\n        println("number cleanup")\nfn text(n:int)->string:\n    try:\n        if n==0:\n            throw Error("Failure", "bad")\n        return "managed"\n    catch e:Error:\n        return e\n    finally:\n        println("text cleanup")\nfn main():\n    println(number(41),text(1))\n')
    cases=[('examples/architecture_typed_completion_test.tj','3 three four\n10 99 true 2\n6\nAé é\n66\n30\nok! 3 15\n'.encode()),('examples/architecture_unified_backend_test.tj',b'42 counter\n3 7\n5\n42 9\n1 20\nmanual\n5 -7 -9 4 123\nfalse true\ntrue true\n'),('examples/architecture_typed_final_test.tj',b'4 0 1\ntrue false true false\nmanaged throw\n8 3 7\n118 164\n'),('examples/interfaces_traits_test.tj',b'hi REX! hi cat NAME 3 5 12\n'),(wide,b'0 64 79\n'),(cleanup,b'number cleanup\ntext cleanup\n42 managed\n')]
    for c in sys.argv[1:]:
        c=pathlib.Path(c).resolve(); runs=0
        for src,expected in cases:
            for profile in ('-O0','-O1','-O2','-O3','-Os'):
                p=run([c,'emit-ir',src,profile,'-o',ll],STRICT)
                assert b'text_imports=0 legacy_escape=0' in p.stderr+p.stdout
                assert b'retained borrow summaries' in p.stderr+p.stdout
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,profile])
                for mode in ('full','generational'):
                    for stress in ('1','10'):
                        got=run([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1')).stdout
                        assert got==expected,(src,c,profile,mode,stress,got,expected)
                        runs+=1
        print(f'{c}: {runs} strict retained GC executions PASS',flush=True)
