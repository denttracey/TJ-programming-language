#!/usr/bin/env python3
"""Checked public class overrides, direct super calls and interface dispatch."""
import argparse
import tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, require, run, direct

SOURCE = """interface Voice:
    fn sound(self) -> string
struct Stack:
    items:[]int
fn pop(s:Stack)->int:
    return s.items.pop()
class Animal implements Voice:
    protected fn hook(self,n:int)->int:
        return n+1
    fn invoke(self,n:int)->int:
        return self.hook(n)
    fn sound(self) -> string:
        return "..."
    fn speak(self) -> string:
        return self.sound()
    fn score(self, n:int) -> int:
        return n+1
    fn tick(self):
        println("animal")
class Dog extends Animal:
    protected fn hook(self,n:int)->int:
        return super().hook(n)*2
    fn sound(self) -> string:
        return "Woof"
    fn score(self, n:int) -> int:
        return super().score(n)*2
    fn tick(self):
        println("dog")
class Pup extends Dog:
    fn sound(self) -> string:
        return super().sound()+"!"
class Cat extends Animal:
    fn sound(self) -> string:
        return "Meow"
fn speak(a:Animal)->string:
    return a.speak()
fn voice(a:Voice)->string:
    return a.sound()
fn main():
    println(Dog().speak())
    let a:Animal=Pup()
    println(a.speak(),voice(a),speak(Cat()),speak(Animal()))
    println(a.score(5))
    a.tick()
    println(a.invoke(4))
    let stack=Stack{items:[1,3,5]}
    println(pop(stack),stack.items.removeAt(0),stack.items)
"""
EXPECTED = "Woof\nWoof! Woof! Meow ...\n12\ndog\n10\n5 1 [3]\n"
NEGATIVE = [
    """class A:
    protected fn f(self)->int:
        return 0
class B extends A:
    fn f(self)->int:
        return 1
""",
    """class A:
    protected fn f(self,n:int)->int:
        return n
class B extends A:
    protected fn f(self,n:string)->int:
        return 1
""",
    """class A:
    fn f(self,n:int)->int:
        return n
class B extends A:
    fn f(self,n:string)->int:
        return 0
""",
    """class A:
    fn f(self,n:int)->int:
        return n
class B extends A:
    fn f(self)->int:
        return 0
""",
    """class A:
    fn f(self)->string:
        return "a"
class B extends A:
    fn f(self)->int:
        return 0
""",
    """class A:
    fn f(self)->int:
        return 0
class B extends A:
    static fn f()->int:
        return 1
""",
]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers",nargs="+",type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-dispatch-") as d:
        d=Path(d);src=d/"virtual.tj";src.write_text(SOURCE);exe=d/"test";ir=d/"test.ll"
        for compiler in a.compilers:
            compiler=compiler.resolve()
            modes={"Go":{}} if compiler.name=="tjc" or "stage2" not in compiler.name else MODES
            for mode,flags in modes.items():
                env=dict(BASE,**flags)
                for opt in ("-O0","-O3"):
                    result=require(run([compiler,"emit-ir",src,opt,"-o",ir],env))
                    direct(result,src,mode)
                    assert "text_imports=0 legacy_escape=0" in result.stderr
                    assert "__tj_local_virtual_Animal_sound" in ir.read_text()
                    require(run([compiler,"build",src,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        got=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1")))
                        assert got.stdout==EXPECTED, (compiler,mode,opt,gc,got.stdout)
                neg=d/"negative.tj"
                for body in NEGATIVE:
                    neg.write_text(body+"fn main():\n    println(0)\n")
                    result=run([compiler,"check",neg],env)
                    assert result.returncode and "invalid override" in result.stderr, result.stderr
                neg.write_text("class A:\n    protected fn f(self)->int:\n        return 1\nfn main():\n    println(A().f())\n")
                result=run([compiler,"check",neg],env)
                assert result.returncode and "protected" in result.stderr, result.stderr
                print(f"{compiler.name} {mode}: 4 execution profiles, {len(NEGATIVE)} override diagnostics PASS",flush=True)
if __name__=="__main__":
    main()
