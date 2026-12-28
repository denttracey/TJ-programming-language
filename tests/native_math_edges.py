#!/usr/bin/env python3
"""Exact finite binary64 reference using rational arithmetic, not libm tolerances."""
import math,random,sys,tempfile
from fractions import Fraction
from pathlib import Path
from native_math import run,literal,ENV

def arr(xs):return '[]float64{'+','.join(map(literal,xs))+'}'

def fixture(path):
    rng=random.Random(2711);tiny=math.ldexp(1.,-1074);big=sys.float_info.max
    means=[[big,big],[big,-big,tiny],[big,-big,1.],[tiny,0.],[tiny,2*tiny],[-tiny,0.],[1.,math.nextafter(1.,2.)],[1.,math.nextafter(1.,0.)],[-big,-big],[big,-big,big,-big,3.]]
    pairs=[([big,big,1.],[2.,-2.,1.]),([tiny,tiny],[.5,.5]),([tiny],[.5]),([-tiny],[.5]),([big,big],[1.,-1.]),([1.,2.],[3.,4.]),([],[])]
    for _ in range(40):
        xs=[math.ldexp(rng.uniform(-1,1),rng.randrange(-1073,1024)) for _ in range(rng.randrange(1,12))];means.append(xs)
        a=[math.ldexp(rng.uniform(-1,1),rng.randrange(-530,530)) for _ in range(7)];b=[math.ldexp(rng.uniform(-1,1),rng.randrange(-530,530)) for _ in a];pairs.append((a,b))
    lines=['import "lib/math"','fn exact(actual: float64, expected: float64, number: int):','    if actual!=expected || (actual==0.0 && math::signbit(actual)!=math::signbit(expected)):', '        println(number,actual,expected)','        exit(2)','fn main():'];n=0
    for xs in means:
        expected=float(sum(map(Fraction.from_float,xs))/len(xs));n+=1;lines.append(f'    exact(math::mean({arr(xs)}),{literal(expected)},{n})')
    for a,b in pairs:
        try:expected=float(sum((Fraction.from_float(x)*Fraction.from_float(y) for x,y in zip(a,b)),Fraction(0)))
        except OverflowError:continue
        n+=1;lines.append(f'    exact(math::sumprod({arr(a)},{arr(b)}),{literal(expected)},{n})')
    lines += ['    println("exact math PASS")'];path.write_text('\n'.join(lines)+'\n');return n

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='tj-exact-math-') as t:
        p=Path(t);src=p/'edges.tj';n=fixture(src)
        for cc in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
            for profile in ('-O0','-O3','-Os'):
                exe=p/'math';run([cc,'build',src,profile,'-o',exe]);assert run([exe])==b'exact math PASS\n'
                print(f'{cc} {profile}: {n} exact rational comparisons PASS',flush=True)
