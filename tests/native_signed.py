#!/usr/bin/env python3
"""Fixed-width signed scalar parity: native LLVM, VM, lexers, GC and boundaries."""
import argparse
import random
import re
import tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, direct, require, run

WIDTHS = (8, 16, 32)
SOURCE = '''fn observe(label:string, n:int)->int:
    println(label)
    return n
fn main():
    println(int8(127)+int8(1), int16(32767)+int16(1), int32(2147483647)+int32(1))
    println(int8(-128)/int8(-1),int16(-32768)/int16(-1),int32(-2147483648)/int32(-1))
    println(int8(-128)%int8(-1),int16(-32768)%int16(-1),int32(-2147483648)%int32(-1))
    println(int(int8(-1)),int32(int8(-128)),uint32(int8(-1)),uint64(int16(-1)),int8(uint32(255)),int16(uint8(255)))
    var n:int16
    n -= int16(1)
    n++
    n--
    println(n, toString(n), n>>1)
    try:
        n <<= observe("count",16)
    catch e:
        println(errorCode(asType(e,"Error")),errorMessage(asType(e,"Error")),n)
    try:
        n /= int16(0)
    catch e:
        println(errorCode(asType(e,"Error")),n)
    try:
        println(int32(-1)>>-1)
    catch e:
        println(errorCode(asType(e,"Error")))
'''
EXPECTED='''-128 -32768 -2147483648
-128 -32768 -2147483648
0 0 0
-1 -128 4294967295 18446744073709551615 -1 255
-1 -1 -1
count
ShiftOutOfRange shift count must be between 0 and 15 -1
DivisionByZero -1
ShiftOutOfRange
'''
ALLOC='''fn work(n:int, shift:int)->int32:
    var acc=int32(0)
    for i in 0..n:
        let a=int32(i)
        acc ^= ((a & int32(255)) << shift) >> shift
    return acc
fn main():
    if work(parseInt(args()[0]),parseInt(args()[1]))!=int32(0):
        exit(1)
    println("signed PASS")
'''
NEGATIVES=[
    'let a:int8 = 1', 'let a:int16 = int8(1)', 'let a = int32(true)',
    'let a = int8("1")', 'let a = int16(1.0)', 'let a = int8()',
    'let a = int8(1) + 1', 'let a = int8(1) + int16(1)',
    'let a = int8(1) + uint8(1)', 'let a = int32(1) < 1',
    'let a = int8(1) << int8(2)', 'let a = int8(1) >> true',
    'let a:any = int8(1)', 'let a = int8(1)\n    a += int8(1)',
    'let a = []int8{int8(1)}', 'let a = [int32(1)]',
    'let a = {"x":int16(1)}', 'throw int8(1)',
    'let a = asType(int8(1),"int")', 'let a = intToString(int8(1))',
]

def random_fixture():
    rng=random.Random(0x1D26)
    text=''
    for w in WIDTHS:
        t=f'int{w}'
        text+=f'''fn calc{w}(a:{t},b:{t},n:int)->{t}:
    println(a+b,a-b,a*b,a/b,a%b,a&b,a|b,a^b,~a,-a,a<<n,a>>n,a<b,a<=b,a>b,a>=b,a==b,a!=b)
    return a^b
'''
    text+='fn main():\n'; expected=[]
    for w in WIDTHS:
        lo,hi=-(1<<(w-1)),(1<<(w-1))-1
        def wrap(n): return (n-lo)%(1<<w)+lo
        cases=[(lo,-1,w-1),(hi,1,0),(-1,hi,w-1),(0,lo,w-1)]+[(rng.randint(lo,hi),rng.randint(lo,hi) or 1,rng.randrange(w)) for _ in range(20)]
        for a,b,n in cases:
            text+=f'    println(calc{w}(int{w}({a}),int{w}({b}),{n}))\n'
            q=abs(a)//abs(b)*(-1 if (a<0)!=(b<0) else 1)
            vals=[wrap(a+b),wrap(a-b),wrap(a*b),wrap(q),a-q*b,a&b,a|b,a^b,~a,wrap(-a),wrap(a<<n),a>>n,a<b,a<=b,a>b,a>=b,a==b,a!=b]
            expected += [' '.join(str(v).lower() for v in vals),str(a^b)]
    return text,'\n'.join(expected)+'\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-signed-') as dest:
        d=Path(dest);src=d/'signed.tj';rnd=d/'random.tj';alloc=d/'alloc.tj';bad=d/'bad.tj';ll=d/'signed.ll';exe=d/'program'
        src.write_text(SOURCE);alloc.write_text(ALLOC);random_text,expected=random_fixture();rnd.write_text(random_text)
        for i,c in enumerate(args.compilers):
            compiler=c.resolve(strict=True);stage='Stage 0' if i==0 else 'Stage 2'
            if i==0:
                assert require(run([compiler,'vm-run',src],BASE)).stdout==EXPECTED
                assert require(run([compiler,'vm-run',rnd],BASE)).stdout==expected
                print('Stage 0 VM signed oracle PASS',flush=True)
            for mode,flags in ({'Go':{}} if i==0 else MODES).items():
                env=dict(BASE,**flags)
                r=require(run([compiler,'emit-ir',rnd,'-O3','-o',ll],env));direct(r,rnd,mode)
                assert 'text_imports=0 legacy_escape=0' in r.stderr,r.stderr
                code=ll.read_text()
                for w in WIDTHS:
                    body=re.search(rf'^define i{w} @tj_fn_calc{w}\(i{w} %arg0, i{w} %arg1, i64 %arg2\).*?^}}',code,re.M|re.S)
                    assert body,f'missing int{w} native ABI'
                    for op in ('sdiv','srem','ashr','shl','icmp slt','icmp sgt','add','mul','and','or','xor'):
                        assert f' = {op} i{w} ' in body.group(),(w,op)
                    assert not re.search(r'call .*@tj_(binary|unary|unbox_int)',body.group())
                    assert '.overflow' in body.group()
                for opt in ('-O0','-O1','-O2','-O3','-Os'):
                    require(run([compiler,'build',src,opt,'-o',exe],env))
                    for gc in ('full','generational'):
                        r=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')));assert r.stdout==EXPECTED,(stage,opt,gc,r.stdout)
                require(run([compiler,'build',rnd,'-O3','-o',exe],env))
                assert require(run([exe],env)).stdout==expected
                for body in NEGATIVES:
                    bad.write_text('fn main():\n    '+body+'\n')
                    assert run([compiler,'check',bad],env).returncode!=0,(stage,mode,body)
                require(run([compiler,'build',alloc,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    counts=[]
                    for n in (100000,200000,400000):
                        r=require(run([exe,str(n),'2'],dict(env,TJ_GC_MODE=gc,TJ_RUNTIME_PROFILE='1')))
                        assert r.stdout=='signed PASS\n',r.stdout
                        m=re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)',r.stderr);assert m,r.stderr
                        counts.append(m.groups())
                    assert len(set(counts))==1,counts
                    print(f'{stage} {mode} {gc}: allocation counts {counts[0]}, zero iteration delta',flush=True)
                print(f'{stage} {mode}: 10 profile/GC runs, 72 random/boundary oracles, {len(NEGATIVES)} negatives, native ABI PASS',flush=True)
if __name__=='__main__':
    main()
