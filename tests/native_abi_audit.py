#!/usr/bin/env python3
"""Check LLVM scalar widths/arity for all declared C runtime entry points.
Not a proof of call effects, pointer layouts, ownership or platform ABI attributes.
"""
import os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
TYPE = r'(?:void|ptr|i\d+|double|float)'
DEF = re.compile(r'^define[^\n]*?\b('+TYPE+r')\s+@(tj_\w+)\(([^)]*)\)', re.M)
DECL = re.compile(r'^declare\s+('+TYPE+r')\s+@(tj_\w+)\(([^)]*)\)', re.M)
def args(s):
    return tuple(x.strip().split()[0] for x in s.split(',') if x.strip())
with tempfile.TemporaryDirectory(prefix='tj-abi-') as temp:
    runtime = Path(temp)/'runtime.ll'
    subprocess.run([os.environ.get('CC','clang'),'-S','-emit-llvm','-O0','-pthread','runtime/tj_runtime.c','-o',str(runtime)],check=True,timeout=180)
    definitions = {name:(ret,args(params)) for ret,name,params in DEF.findall(runtime.read_text())}
    assert definitions, 'No C runtime definitions parsed'
    for cc in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        checked={}
        for path in ('examples/hello.tj','examples/native_parallel_test.tj','examples/af_callable_resolution_test.tj'):
            ir=Path(temp)/'program.ll'
            subprocess.run([cc,'emit-ir',path,'-o',str(ir)],check=True,timeout=180)
            decls=DECL.findall(ir.read_text()); assert decls, 'No runtime declarations parsed'
            for ret,name,params in decls:
                expected=(ret,args(params)); actual=definitions.get(name)
                assert expected==actual,(cc,path,name,expected,actual)
                checked[name]=expected
        print(f'{cc}: {len(checked)} distinct runtime declaration widths/arities match C definitions: PASS',flush=True)
