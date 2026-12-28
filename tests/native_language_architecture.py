#!/usr/bin/env python3
"""Differential structural-type, parser-owned unpack and composition qualification."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT), TJ_COMPILER_WORKERS='auto', TJ_GC_NURSERY_BYTES='33554432')
FIXTURES = {
    'language_architecture_types_test': 'Language architecture composition: PASS\n',
    'tuple_arity_test': 'tuple arity: PASS\n',
    'tuple_assignment_test': 'tuple assignment and result composition: PASS\n',
    'generic_hygiene_test': 'generic hygiene: PASS\n',
    'af_nested_lambda_test': '42 52\n42\n',
    'af_numeric_map_key_test': 'Numeric map keys: PASS\n',
}
NEGATIVE = {
    'compound_map_key': 'fn main():\n    var x: map[[]int]string\n',
    'nested_map_key': 'fn main():\n    var x: map[map[string]int]string\n',
    'void_element': 'fn main():\n    var x: []map[string]void\n',
    'unknown_nested_nominal': 'fn main():\n    var x: []map[string][]Missing\n',
    'invariant_array': 'fn main():\n    let x: []int = [1]\n    let y: []float64 = x\n',
    'duplicate_unpack': 'fn pair() -> (int,int):\n    return 1,2\nfn main():\n    let a,a = pair()\n',
    'duplicate_assignment_undefined_rhs': 'fn main():\n    var a = 1\n    a,a = pair()\n',
    'duplicate_assignment_nested': 'fn pair() -> (int,int):\n    return 1,2\nfn main():\n    var a = 1\n    if true:\n        a,a = pair()\n',
    'oversized_unpack': 'fn main():\n    let '+','.join('a'+str(i) for i in range(17))+' = pair()\n',
    'wrong_unpack_arity': 'fn pair() -> (int,int):\n    return 1,2\nfn main():\n    let a,b,c = pair()\n',
    'immutable_unpack': 'fn pair() -> (int,int):\n    return 1,2\nfn main():\n    let a,b = pair()\n    a,b = pair()\n',
    'generic_tuple_collision': 'fn pair() -> (int,int):\n    return 1,2\nfn bad[T](input: T) -> int:\n    let a,T = pair()\n    return a+T\nfn main():\n    println(bad[string]("x"))\n',
    'nonexhaustive_sum': 'enum Choice:\n    A\n    B\nfn main():\n    let x = Choice.A\n    match x:\n        Choice.A:\n            println(1)\n',
}
def run(cmd, env=BASE):
    return subprocess.run([str(x) for x in cmd], env=env, capture_output=True, text=True, timeout=300)
def main():
    compilers = [Path(c).resolve(strict=True) for c in (sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt'])]
    with tempfile.TemporaryDirectory(prefix='tj-language-architecture-') as temp:
        tmp=Path(temp); exe=tmp/'fixture'
        for c in compilers:
            executions=0
            for name,expected in FIXTURES.items():
                for profile in ('-O0','-O3','-Os'):
                    r=run([c,'build',ROOT/'examples'/f'{name}.tj',profile,'-o',exe])
                    if r.returncode: raise RuntimeError(f'{c} {name} {profile}: {r.stderr}')
                    for gc in ('full','generational'):
                        r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'))
                        if r.returncode or r.stdout!=expected: raise RuntimeError(f'{c} {name} {profile} {gc}: {r.returncode} {r.stdout!r} {r.stderr}')
                        executions+=1
            for name,source in NEGATIVE.items():
                src=tmp/f'{name}.tj';src.write_text(source)
                r=run([c,'check',src]);diag=r.stdout+r.stderr
                if r.returncode!=1 or not diag.strip() or 'panic:' in diag.lower(): raise RuntimeError(f'{c} {name}: expected clean rejection: {r.returncode} {diag}')
                if name.startswith('duplicate_') and 'duplicate tuple assignment target' not in diag: raise RuntimeError(f'{c} {name}: lost primary diagnostic: {diag}')
                if name == 'oversized_unpack' and 'tuple destructuring supports at most 16 targets' not in diag: raise RuntimeError(f'{c} {name}: lost arity diagnostic: {diag}')
            print(f'{c}: {executions} profile/GC runs; {len(NEGATIVE)} clean rejections PASS',flush=True)
    print('Language architecture qualification: PASS',flush=True)
if __name__=='__main__': main()
