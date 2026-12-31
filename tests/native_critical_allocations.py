#!/usr/bin/env python3
"""Opt-in allocation changes: verify proofs, representation, concurrency and IR parity."""
import argparse, itertools, os, pathlib, re, subprocess, tempfile
from compiler_test_role import is_selfhost
ROOT=pathlib.Path(__file__).resolve().parents[1]
FIXTURE='fn reader(a: any) -> bool:\n    return a == 7\nfn branch(x: int, yes: bool) -> bool:\n    if yes:\n        return reader(x)\n    return false\nfn looped(x: int, n: int) -> bool:\n    var i=0\n    var result=false\n    while i<n:\n        result=reader(x+i)\n        i+=1\n    return result\nfn escape(x: int, yes: bool) -> any:\n    if yes:\n        let a: any=x\n        return a\n    return 0\nfn main():\n    if !branch(7,true) || branch(7,false) || branch(9,true) || !looped(6,2) || escape(9,true)!=9:\n        throw Error("Failure", "branch stack proof failed")\n    println("Branch stack boxes: PASS")\n'

def run(args, env, expected=None):
    r=subprocess.run([str(x) for x in args],cwd=ROOT,env=env,capture_output=True,text=True,timeout=300)
    if r.returncode or (expected and expected not in r.stdout):
        raise RuntimeError(f"{args}: exit={r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout

def body(ir,name):
    m=re.search(r'^define [^\n]+@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)
    assert m,name
    return m[1]

def main():
    p=argparse.ArgumentParser();p.add_argument('compilers',nargs='+');a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")}
    env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    with tempfile.TemporaryDirectory(prefix='tj-critical-') as tmp:
        work=pathlib.Path(tmp);source=work/'branch.tj';source.write_text(FIXTURE)
        libs=['-ldl','-lm'] if os.uname().sysname!='Darwin' else ['-lm']
        unit=work/'fields-unit'
        run(['clang','-O1','-pthread',ROOT/'tests/native_scalar_fields_unit.c','-o',unit,*libs],env)
        for gc,raw,compact,parallel in itertools.product(('full','generational'),('0','1'),('0','1'),('serial','parallel')):
            run([unit,parallel],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=raw,TJ_COMPACT_VALUES=compact),'Scalar fields: PASS')
        print('Scalar field runtime: 16/16 configurations PASS',flush=True)
        for i,name in enumerate(a.compilers):
            c=pathlib.Path(name).resolve();ll=work/f'{i}.ll';exe=work/f'{i}-branch'
            opt=dict(env,TJ_COMPILER_BRANCH_STACK_BOXES='1',TJ_COMPILER_STACK_ROOT_ELISION='1')
            run([c,'emit-ir',source,'-O3','-o',ll],opt)
            text=ll.read_text();b=body(text,'branch')
            assert 'call void @tj_scalar_stack_int(' in b and 'redundant GC mirror omitted' in b
            for fn in ('looped','escape'):
                assert 'call void @tj_scalar_stack_int(' not in body(text,fn),fn
                assert 'redundant GC mirror omitted' not in body(text,fn),fn
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
            for gc,raw in itertools.product(('full','generational'),('0','1')):
                run([exe],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=raw,TJ_GC_STRESS_EVERY='1'),'Branch stack boxes: PASS')
            print(f'{c}: branch proof, cycle/escape rejection, 4 GC/field executions PASS',flush=True)
            parallel=work/f'{i}-parallel'
            run([c,'build','examples/native_managed_parallel_test.tj','-O3','-o',parallel],env)
            for gc,raw,fibers in itertools.product(('full','generational'),('0','1'),('0','1')):
                run([parallel],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=raw,TJ_ENABLE_FIBERS=fibers,TJ_GC_STRESS_EVERY='5'),'Managed parallel allocation, synchronization, channels: PASS')
            print(f'{c}: 8 managed parallel GC/field/fiber executions PASS',flush=True)
            if is_selfhost(c,env):
                for fixture in ('examples/af_nested_statement_test.tj','examples/native_managed_parallel_test.tj'):
                    run([c,'emit-ir',fixture,'-O3','-o',ll],env);base=ll.read_bytes()
                    for scope,catalog,workers in itertools.product(('0','1'),('0','1'),('1','4')):
                        run([c,'emit-ir',fixture,'-O3','-o',ll],dict(env,TJ_COMPILER_SCOPE_REUSE=scope,TJ_COMPILER_SIGNATURE_CATALOG=catalog,TJ_COMPILER_WORKERS=workers))
                        assert ll.read_bytes()==base,(fixture,scope,catalog,workers)
                    print(f'{c}: {fixture}: 8 scope/catalog/worker IR comparisons PASS',flush=True)
    print('Critical allocation experiments: PASS',flush=True)
if __name__=='__main__':main()
