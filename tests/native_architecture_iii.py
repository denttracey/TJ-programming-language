#!/usr/bin/env python3
"""Differential preview qualification; no claim of unrestricted generic AST support."""
from native_architecture_generic_scopes import BASE, ROOT, require, run
from pathlib import Path
import tempfile, sys

MODULE = 'namespace {ns}\nclass Box[T]:\n    private value:T\n    fn init(self,v:T):\n        self.value=v\n    fn pick[U](self,other:U) -> U:\n        let keep:T=self.value\n        return other\n'
MODULE_MAIN = 'import "alpha"\nimport "beta"\nfn main():\n    let a: alpha::Box[int]=alpha::Box[int](42)\n    let b: beta::Box[string]=beta::Box[string]("ok")\n    println(a.pick[string]("yes"), b.pick[int](42))\n'

NEG = {
    'missing_evidence': '''fn empty[T]() -> []T:
    return []T{}
fn main():
    let x=empty()
''',
    'conflicting_argument_evidence': '''fn same[T](a:T,b:T)->T:
    return a
fn main():
    println(same(1,"bad"))
''',
    'escaped_shadow': '''fn fail[T](v:T)->T:
    if true:
        let T=v
    return T
fn main():
    println(fail[int](1))
''',
    'method_wrong_argument': '''class Box[T]:
    fn pick[U](self,v:U)->U:
        return v
fn main():
    let b:Box[int]=Box[int]()
    println(b.pick[int]("bad"))
''',
    'method_wrong_arity': '''class Box[T]:
    fn pick[U](self,v:U)->U:
        return v
fn main():
    let b:Box[int]=Box[int]()
    println(b.pick[int,string](1))
''',
}

def main():
    compilers=[Path(c).resolve(strict=True) for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']]
    with tempfile.TemporaryDirectory(prefix='tj-arch-iii-') as tmp:
        d=Path(tmp); exe=d/'program'; source=d/'main.tj'
        for name in ('alpha','beta'):
            (d/f'{name}.tj').write_text(MODULE.format(ns=name))
        for c in compilers:
            count=0
            for profile in ('-O0','-O3','-Os'):
                require([c,'build',ROOT/'examples/architecture_iii_generics_test.tj',profile,'-o',exe])
                for mode in ('full','generational'):
                    r=require([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'))
                    assert r.stdout=='Architecture III generics: PASS\n',(c,profile,mode,r.stdout)
                    count+=1
            source.write_text(MODULE_MAIN)
            require([c,'build',source,'-O0','-o',exe])
            assert require([exe],dict(BASE,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1')).stdout=='yes 42\n'
            for name,case in NEG.items():
                source.write_text(case);r=run([c,'check',source]);diag=r.stdout+r.stderr
                assert r.returncode==1 and diag.strip() and not any(x in diag.lower() for x in ('panic:','segmentation fault','addresssanitizer')),(c,name,r.returncode,diag)
            print(f'{c}: {count} GC/profile executions, 1 cross-module method execution, {len(NEG)} clean rejections PASS',flush=True)
    print('Architecture III preview qualification: PASS',flush=True)
if __name__=='__main__': main()
