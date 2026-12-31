#!/usr/bin/env python3
"""Native fixed-width unsigned scalars: all physical lexer paths and GC modes."""
import argparse
import random
import re
import tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, direct, require, run

WIDTHS = (8, 16, 32, 64)
SOURCE = '''fn observe(label:string, n:int)->int:
    println(label)
    return n

fn throughFinally(x:uint16)->uint16:
    try:
        return x + uint16(1)
    finally:
        println("cleanup")

fn main():
    let a=uint64(-1)
    println(a, a>>1, a/uint64(2), a%uint64(3), a>uint64(1),toString(a))
    println(uint8(255)+uint8(1), ~uint8(0), int(uint32(-1)), int(a))
    var v=uint16(8)
    try:
        v <<= observe("count",16)
    catch e:
        println(errorCode(asType(e,"Error")), errorMessage(asType(e,"Error")),v)
    try:
        v /= uint16(0)
    catch e:
        println(errorCode(asType(e,"Error")),v)
    try:
        println(a >> -1)
    catch e:
        println(errorCode(asType(e,"Error")))
    var x:uint32
    x += uint32(3)
    x *= uint32(4)
    x &= uint32(14)
    x |= uint32(1)
    x ^= uint32(3)
    x <<= 2
    x >>= 1
    x -= uint32(2)
    x %= uint32(7)
    println(x)
    println(uint64(uint8(-1)), uint16(uint64(-1)), uint8(uint32(-1)))
    var i=uint8(255)
    i++
    i--
    println(i,throughFinally(uint16(7)))
'''
EXPECTED='''18446744073709551615 9223372036854775807 9223372036854775807 0 true 18446744073709551615
0 255 4294967295 -1
count
ShiftOutOfRange shift count must be between 0 and 15 8
DivisionByZero 8
ShiftOutOfRange
5
255 65535 255
cleanup
255 8
'''
ALLOC='''fn work(n:int, shift:int)->uint32:
    var acc=uint32(0)
    for i in 0..n:
        let a=uint32(i)
        acc ^= ((a & uint32(255)) << shift) >> shift
    return acc
fn main():
    let n=parseInt(args()[0])
    let s=parseInt(args()[1])
    if work(n,s)!=uint32(0):
        exit(1)
    println("unsigned PASS")
'''
NEGATIVES=[
    'let a:uint8 = 1',
    'let a:uint16 = uint8(1)',
    'let a = uint32(true)',
    'let a = uint8("1")',
    'let a = uint8(1.0)',
    'let a = uint64()',
    'let a = uint8(1) + 1',
    'let a = uint8(1) + uint16(1)',
    'let a = uint64(1) < 1',
    'let a = uint8(1) << uint8(2)',
    'let a = uint8(1) >> true',
    'let a:any = uint8(1)',
    'let a = uint8(1)\n    a += uint8(1)',
    'let a = []uint8{uint8(1)}',
    'let a = [uint32(1)]',
    'let a = {"x":uint64(1)}',
    'throw uint8(1)',
    'let a = asType(uint8(1),"int")',
    'let a = intToString(uint8(1))',
]

def random_fixture():
    rng=random.Random(0x1C26)
    text=''
    for width in WIDTHS:
        typ=f'uint{width}'
        text+=f'''fn calc{width}(a:{typ},b:{typ},count:int)->{typ}:
    println(a+b,a-b,a*b,a/b,a%b,a&b,a|b,a^b,~a,-a,a<<count,a>>count,a<b,a<=b,a>b,a>=b,a==b,a!=b)
    return a^b
'''
    text+='fn main():\n'
    expected=[]
    for w in WIDTHS:
        mask=(1<<w)-1
        cases=[(mask,1,0),(1<<(w-1),1,w-1),(0,mask,w-1)]+[(rng.getrandbits(w),rng.getrandbits(w) or 1,rng.randrange(w)) for _ in range(16)]
        def signed(x): return "-9223372036854775807-1" if x==1<<63 else (x if x<1<<63 else x-(1<<64))
        for a,b,n in cases:
            text+=f'    println(calc{w}(uint{w}({signed(a)}),uint{w}({signed(b)}),{n}))\n'
            vals=[(a+b)&mask,(a-b)&mask,(a*b)&mask,a//b,a%b,a&b,a|b,a^b,(~a)&mask,(-a)&mask,(a<<n)&mask,a>>n,a<b,a<=b,a>b,a>=b,a==b,a!=b]
            expected.append(' '.join(str(v).lower() for v in vals))
            expected.append(str(a^b))
    return text,'\n'.join(expected)+'\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-unsigned-') as dest:
        d=Path(dest); src=d/'unsigned.tj'; rnd=d/'random.tj'; alloc=d/'alloc.tj'; bad=d/'bad.tj'; ll=d/'unsigned.ll'; exe=d/'program'
        src.write_text(SOURCE); alloc.write_text(ALLOC); random_text,expected=random_fixture();rnd.write_text(random_text)
        for i,c in enumerate(args.compilers):
            compiler=c.resolve(strict=True); stage='Stage 0' if i==0 else 'Stage 2'
            if i==0:
                r=require(run([compiler,'vm-run',src],BASE));assert r.stdout==EXPECTED,r.stdout
                r=require(run([compiler,'vm-run',rnd],BASE));assert r.stdout==expected,r.stdout
                print('Stage 0 VM unsigned oracle PASS',flush=True)
            for mode,flags in ({'Go':{}} if i==0 else MODES).items():
                env=dict(BASE,**flags)
                r=require(run([compiler,'emit-ir',rnd,'-O3','-o',ll],env));direct(r,rnd,mode)
                assert 'text_imports=0 legacy_escape=0' in r.stderr,r.stderr
                code=ll.read_text()
                for width in WIDTHS:
                    body=re.search(rf'^define i{width} @tj_fn_calc{width}\(i{width} %arg0, i{width} %arg1, i64 %arg2\).*?^}}',code,re.M|re.S)
                    assert body,f'missing native ABI for uint{width}'
                    block=body.group()
                    for op in ('udiv','urem','lshr','shl','icmp ult','icmp ugt','add','mul','and','or','xor'):
                        assert f' = {op} i{width} ' in block,(width,op)
                    assert not re.search(r'call .*@tj_(binary|unary|unbox_int)',block)
                for opt in ('-O0','-O1','-O2','-O3','-Os'):
                    require(run([compiler,'build',src,opt,'-o',exe],env))
                    for gc in ('full','generational'):
                        r=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')));assert r.stdout==EXPECTED,(stage,opt,gc,r.stdout)
                require(run([compiler,'build',rnd,'-O3','-o',exe],env))
                r=require(run([exe],env));assert r.stdout==expected,r.stdout
                for body in NEGATIVES:
                    bad.write_text('fn main():\n    '+body+'\n')
                    r=run([compiler,'check',bad],env)
                    assert r.returncode!=0,(stage,mode,body,r.stdout,r.stderr)
                require(run([compiler,'build',alloc,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    counts=[]
                    for n in (100000,200000,400000):
                        r=require(run([exe,str(n),'2'],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE='1')))
                        assert r.stdout=='unsigned PASS\n',r.stdout
                        m=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',r.stderr);assert m,r.stderr
                        counts.append(m.groups())
                    assert len(set(counts))==1,counts
                    print(f'{stage} {mode} {gc}: allocation counts {counts[0]}, zero iteration delta',flush=True)
                print(f'{stage} {mode}: 10 profile/GC runs, 76 random/boundary oracles, {len(NEGATIVES)} negative cases, native ABI PASS',flush=True)
if __name__=='__main__':
    main()
