#!/usr/bin/env python3
"""Signed bitwise execution, shifts, strict IR and allocation parity."""
import argparse
import random
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, direct, require, run

SOURCE = '''struct Flags:
    bits: int

fn observe(label: string, n: int) -> int:
    println(label)
    return n

fn arrayTarget(a: []int) -> []int:
    println("array")
    return a

fn mapTarget(m: map[string]int) -> map[string]int:
    println("map")
    return m

fn fieldTarget(s: Flags) -> Flags:
    println("field")
    return s

fn key() -> string:
    println("key")
    return "x"

fn shift(a: int64, n: int64) -> int:
    return a << n

fn right(a: int, n: int) -> int:
    return a >> n

fn leaf(a: int, b: int)->int:
    return ((a & b) | (a ^ b)) ^ ~a ^ (a << 3) ^ (b >> 1)

fn main():
    let low = -9223372036854775807 - 1
    let high = 9223372036854775807
    println(12&10, 12|10, 12^10, ~12, ~low, ~high)
    println(shift(1,63), right(low,63), right(-7,1), shift(high,1), shift(-1,0), right(high,0))
    println((1+2<<3) | (4^2&3), 1<<2<<3, ~1+2)
    println(observe("left", 6) & observe("right", 3))
    var i: int64=12
    i &= 10
    i |= 1
    i ^= 3
    i <<= 2
    i >>= 1
    println("local", i)
    let a = []int{12}
    arrayTarget(a)[observe("index",0)] ^= observe("rhs",3)
    let m = {"x": 12}
    mapTarget(m)[key()] <<= observe("rhs", 2)
    let s = Flags{bits: 12}
    fieldTarget(s).bits |= observe("rhs", 1)
    println("aggregate", a[0], m["x"], s.bits)
    var counter=0
    for var j=1; j<16; j<<=1:
        counter += j
    println("for", counter)
    for bad in []int{-1, 64, low, high}:
        try:
            println(shift(1,bad))
        catch e:
            let error = asType(e,"Error")
            println(errorCode(error),errorMessage(error))
        try:
            println(right(-1,bad))
        catch e:
            println(errorCode(asType(e,"Error")))
    try:
        i <<= 64
        println("wrong")
    catch e:
        println("local unchanged", i)
    try:
        a[0] >>= -1
    catch e:
        println("array unchanged", a[0])
    try:
        m["x"] <<= 64
    catch e:
        println("map unchanged", m["x"])
    try:
        s.bits >>= -1
    catch e:
        println("field unchanged", s.bits)
    try:
        try:
            println(1 + (1 << 64))
        finally:
            println("cleanup")
    catch e:
        println(errorCode(asType(e,"Error")))
    println(false && ((1 << 64)==0), true || ((1 >> -1)==0))
    println("leaf",leaf(9,13))
'''
EXPECTED = """8 14 6 -13 9223372036854775807 -9223372036854775808
-9223372036854775808 -1 -4 -2 -1 9223372036854775807
30 32 0
left
right
2
local 20
array
index
rhs
map
key
rhs
field
rhs
aggregate 15 48 13
for 15
""" + ("ShiftOutOfRange shift count must be between 0 and 63\nShiftOutOfRange\n"*4) + """local unchanged 20
array unchanged 15
map unchanged 48
field unchanged 13
cleanup
ShiftOutOfRange
false true
leaf -75
"""
ALLOC = '''fn bitWork(n: int, shift: int)->int:
    var acc=0
    for i in 0..n:
        let part = ((i & 255) << shift) >> shift
        acc ^= part | 0
    return acc

fn main():
    let n=parseInt(args()[0])
    let s=parseInt(args()[1])
    if bitWork(n,s)!=0:
        exit(1)
    println("scalar PASS")
'''
MASK=(1<<64)-1


def signed(n):
    n &= MASK
    return n-(1<<64) if n >= 1<<63 else n


def random_fixture():
    rng = random.Random(0x721)
    cases = [(signed(rng.getrandbits(64)), signed(rng.getrandbits(64)), rng.randrange(64)) for _ in range(64)]
    text = '''fn calc(a:int,b:int,n:int):
    println(a&b,a|b,a^b,~a,a<<n,a>>n)
fn main():
'''
    expected = []
    for a,b,n in cases:
        text += f"    calc({a},{b},{n})\n"
        expected.append(" ".join(map(str, (a&b,a|b,a^b,~a,signed(a<<n),a>>n))))
    return text, "\n".join(expected)+"\n"


def inspect_ir(ir):
    body = re.search(r"^define i64 @tj_fn_leaf\(.*?^}",ir,re.M|re.S)
    assert body, "missing native scalar leaf"
    code=body.group()
    for op in ("and","or","xor","shl","ashr"):
        assert f" = {op} i64 " in code, code
    assert not re.search(r"call .*@tj_(int\(|unbox|binary|unary|gc_poll)",code), code
    for name, op in (("shift","shl"),("right","ashr")):
        body=re.search(rf"^define i64 @tj_fn_{name}\(.*?^}}",ir,re.M|re.S)
        assert body, name
        code=body.group()
        assert f" = {op} i64 " in code and "and i64 " in code and "@tj_raise_library_error" in code,code
        assert not re.search(r"call .*@tj_(int\(|unbox|binary|unary)",code),code


def check_allocations(exe, env):
    for gc in ("full","generational"):
        counts=[]
        for n in (100000,200000,400000):
            result=require(run([exe,str(n),"2"],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE="1")))
            assert result.stdout=="scalar PASS\n",result.stdout
            m=re.search(r"TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)",result.stderr)
            assert m,result.stderr
            counts.append(m.groups())
        assert len(set(counts))==1,(gc,counts)
        print(f"  {gc}: allocations {counts[0]}, zero iteration-dependent allocation delta",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers",nargs="+",type=Path)
    args=parser.parse_args()
    compilers=[p.resolve(strict=True) for p in args.compilers]
    with tempfile.TemporaryDirectory(prefix="tj-bitwise-") as d:
        d=Path(d); src=d/"bits.tj"; rnd=d/"random.tj"; alloc=d/"alloc.tj"; bad=d/"bad.tj"; ll=d/"bits.ll"; exe=d/"program"
        src.write_text(SOURCE)
        random_text,random_expected=random_fixture();rnd.write_text(random_text)
        alloc.write_text(ALLOC);bad.write_text("fn main():\n    println(1 << 64)\n")
        for index,compiler in enumerate(compilers):
            stage="Stage 0" if index==0 else "Stage 2"
            modes={"Go":{}} if index==0 else MODES
            if index==0:
                # The VM oracle has a pre-existing long/composed-program stack
                # issue (reproduced with ordinary arithmetic on Phase 1A).
                # Keep all native checks intact and exercise the VM in small,
                # independent fixtures as well as the randomized oracle.
                vm=d/"vm.tj"
                vm.write_text(SOURCE.split("    var counter=0")[0])
                result=require(run([compiler,"vm-run",vm],BASE))
                assert result.stdout==EXPECTED.split("for 15\n")[0],result.stdout
                vm.write_text("""fn main():
    var count=0
    for var i=1; i<16; i<<=1:
        count += i
    var n=1
    try:
        n <<= 64
    catch e:
        println(errorCode(asType(e,"Error")),n)
    println(count)
""")
                result=require(run([compiler,"vm-run",vm],BASE))
                assert result.stdout=="ShiftOutOfRange 1\n15\n",result.stdout
                result=require(run([compiler,"vm-run",rnd],BASE))
                assert result.stdout==random_expected,result.stdout
                print("Stage 0 VM differential oracle PASS",flush=True)
            for mode,flags in modes.items():
                env=dict(BASE,**flags)
                for opt in ("-O0","-O1","-O2","-O3","-Os"):
                    result=require(run([compiler,"emit-ir",src,opt,"-o",ll],env))
                    assert "text_imports=0 legacy_escape=0" in result.stderr,result.stderr
                    direct(result,src,mode)
                    inspect_ir(ll.read_text())
                    require(run([compiler,"build",src,opt,"-o",exe],env))
                    for gc in ("full","generational"):
                        result=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1")))
                        assert result.stdout==EXPECTED,(stage,mode,opt,gc,result.stdout,EXPECTED)
                require(run([compiler,"build",rnd,"-O3","-o",exe],env))
                result=require(run([exe],env));assert result.stdout==random_expected,(stage,mode,result.stdout)
                require(run([compiler,"build",bad,"-O3","-o",exe],env))
                result=run([exe],env)
                assert result.returncode!=0 and "shift count must be between 0 and 63" in result.stderr,result
                require(run([compiler,"build",alloc,"-O3","-o",exe],env))
                print(f"{stage} {mode}: 10 GC/profile executions, 64 randomized cases, uncaught shift check PASS",flush=True)
                check_allocations(exe,env)


if __name__=="__main__":
    main()
