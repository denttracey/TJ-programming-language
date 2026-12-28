#!/usr/bin/env python3
"""Architecture IV preview: behavior and frontend scan ablation."""
from native_architecture_generic_scopes import BASE, require, run
from pathlib import Path
import tempfile, sys

PROGRAM = '''struct Chain[T]:
    value:T
    next:[]Chain[T]
enum Choice[T]:
    Value(value:T)
    Empty
fn repeat[T](v:T,n:int)->T:
    if n==0:
        return v
    return repeat[T](v,n-1)
fn shadow[T](T:T)->T:
    if true:
        let T:int=7
        println(T)
    return T
class Box[T]:
    value:T
    fn init(self,v:T):
        self.value=v
    fn pick[U](self,v:U)->U:
        return v
class Plain:
    fn pick(self,v:int)->int:
        return v+1
fn main():
    let a:Chain[int]=Chain[int]{value:42,next:[]Chain[int]{}}
    let choice:Choice[int]=Choice[int].Value(42)
    match choice:
        Choice[int].Value(v):
            println(v)
        Empty:
            println(0)
    let b:Box[int]=Box[int](42)
    println(repeat[int](a.value,3),repeat[string]("yes",2))
    println(shadow[string]("ok"))
    println(b.pick("hello"), b.pick(20+22), Box[int](1).pick[bool](true), Box[int](2).pick(9))
    let p:Plain=Plain()
    println(p.pick(4))
'''
EXPECTED='42\n42 yes\n7\nok\nhello 42 true 9\n5\n'
NEG = {
    'method_conflict': '''class Box[T]:
    fn pick[U](self,a:U,b:U)->U:
        return a
fn main():
    let b:Box[int]=Box[int]()
    println(b.pick(1,"bad"))
''',
    'shadow_escape': '''fn f[T](v:T)->T:
    if true:
        let T=v
    return T
fn main():
    println(f[int](1))
''',
}
MODULE='''namespace alpha
fn identity[T](value:T)->T:
    return value
'''
IMPORT='''import "alpha"
fn main():
    println(alpha::identity(42))
'''
def main():
    compilers=[Path(c).resolve(strict=True) for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']]
    with tempfile.TemporaryDirectory(prefix='tj-architecture-iv-') as tmp:
        d=Path(tmp); source=d/'main.tj'; exe=d/'program'; a=d/'a.ll'; b=d/'b.ll'
        (d/'alpha.tj').write_text(MODULE)
        for c in compilers:
            source.write_text(PROGRAM)
            for profile in ('-O0','-O3','-Os'):
                require([c,'build',source,profile,'-o',exe])
                for mode in ('full','generational'):
                    r=require([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='1'))
                    assert r.stdout==EXPECTED,(c,profile,mode,r.stdout)
            for case in (PROGRAM,IMPORT):
                source.write_text(case)
                require([c,'emit-ir',source,'-O3','-o',a])
                require([c,'emit-ir',source,'-O3','-o',b],dict(BASE,TJ_COMPILER_FRONTEND_SCAN='0',TJ_COMPILER_SCOPE_CURSOR='0',TJ_COMPILER_TEMPLATE_PREFLIGHT='0'))
                assert a.read_bytes()==b.read_bytes(),(c,'frontend ablation differs')
            for name,case in NEG.items():
                source.write_text(case);r=run([c,'check',source]);diag=r.stdout+r.stderr
                assert r.returncode==1 and diag.strip() and not any(x in diag.lower() for x in ('panic:','segmentation fault','addresssanitizer')),(c,name,r.returncode,diag)
            print(f'{c}: 6 GC/profile executions, 2 byte-identical frontend ablations, {len(NEG)} clean rejections PASS',flush=True)
    print('Architecture IV preview qualification: PASS',flush=True)
if __name__=='__main__': main()
