#!/usr/bin/env python3
"""Phase G: differential math and GC/parallel execution tests."""
import os, sys, subprocess, tempfile, math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='auto',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432')
MATH=b'12 120 6 120\n2 4 -2\n-0.5 -3 0.75 4 12\n1\ntrue true true\ntrue\ndomain caught\noverflow caught\n'

def run(args,env=ENV,timeout=240):
    p=subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=timeout)
    assert p.returncode==0,(args,p.returncode,p.stdout,p.stderr)
    return p.stdout

def literal(x):
    if math.isinf(x):return 'math::inf()' if x>0 else '-math::inf()'
    if math.isnan(x):return 'math::nan()'
    return repr(float(x))

def math_fixture(path):
    lines=['import "lib/math"','fn verify(actual: float64, expected: float64):','    if math::isnan(expected):','        if !math::isnan(actual):','            exit(2)','        return','    if actual==expected:','        return','    if !math::isfinite(actual) || !math::isfinite(expected) || math::fabs(actual-expected)>8.0*math::ulp(expected):','        println(actual,expected)','        exit(3)','fn main():']
    count=0
    unary={'fabs':[-0.0,-5.2,1e-300],'sqrt':[0.,2.,1e300,1e-300],'cbrt':[-8.,2.,1e300],'exp':[-700.,-1.,0.,1.,700.],'exp2':[-20.,.5,100.],'expm1':[-1e-10,1e-10,2.],'log':[1e-300,.1,2.,1e300],'log2':[.125,3.,1e300],'log10':[.01,2.,1e300],'log1p':[-.9,1e-10,1e5],'sin':[-100.,.1,1e15],'cos':[-100.,.1,1e15],'tan':[-.8,.1,1.4],'asin':[-1.,.1,1.],'acos':[-1.,.1,1.],'atan':[-1e100,.1,1e100],'sinh':[-10.,.1,10.],'cosh':[-10.,.1,10.],'tanh':[-100.,.1,100.],'asinh':[-10.,.1,10.],'acosh':[1.,1.1,100.],'atanh':[-.9,.1,.9],'gamma':[.5,5.,20.],'lgamma':[.5,5.,20.],'erf':[-2.,.1,2.],'erfc':[-2.,.1,2.],'ulp':[0.,1.,-1.,1e-300,sys.float_info.max]}
    for name,values in unary.items():
        f=getattr(math,name,None)
        if f is None:continue
        for x in values:
            lines.append(f'    verify(math::{name}({literal(x)}),{literal(f(x))})');count+=1
    for name,values in {'pow':[(2.,10.),(.5,3.3),(-2.,3.)],'atan2':[(1.,-1.),(-1.,2.)],'hypot':[(3.,4.),(1e300,1e300)],'fmod':[(-7.,3.),(1.,.3)],'remainder':[(7.,4.),(6.,4.)],'copysign':[(2.,-1.),(-2.,1.)],'nextafter':[(1.,2.),(0.,1.),(1.,0.)]}.items():
        for x,y in values:
            lines.append(f'    verify(math::{name}({literal(x)},{literal(y)}),{literal(getattr(math,name)(x,y))})');count+=1
    for n,k in [(0,0),(10,3),(30,15),(66,33),(10,20),(100,2),(9223372036854775807,1)]:
        lines.append(f'    if math::comb({n},{k})!={math.comb(n,k)}:\n        exit(4)');count+=1
    for n in [0,1,2,42,9999999999999999,9223372036854775807]:
        lines.append(f'    if math::isqrt({n})!={math.isqrt(n)}:\n        exit(5)');count+=1
    for xs in [[1e16,1.,-1e16],[.1]*10,[1e-300,2e-300,3e-300],[],[1.,2.,-2.,3.]]:
        lines.append(f'    verify(math::fsum([]float64{{'+','.join(map(literal,xs))+'}),'+literal(math.fsum(xs))+')');count+=1
    lines += ['    verify(math::dist([]float64{0.0,0.0},[]float64{3.0,4.0}),5.0)','    verify(math::sumprod([]float64{1.0,2.0},[]float64{2.0,3.0}),8.0)','    verify(math::prod([]float64{2.0,3.0}),6.0)','    verify(math::mean([]float64{2.0,4.0}),3.0)','    verify(math::fma(2.0,3.0,4.0),10.0)','    println("oracle PASS")'];count+=5
    path.write_text('\n'.join(lines)+'\n');return count

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix='tj-math-') as td:
        tmp=Path(td); src=tmp/'oracle.tj';count=math_fixture(src)
        for cc in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
            for profile in ('-O0','-O3','-Os'):
                exe=tmp/'math';run([cc,'build','examples/math_test.tj',profile,'-o',exe]);
                for gc in ('full','generational'):
                    assert run([exe],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))==MATH
                precision=tmp/'precision';run([cc,'build','examples/phase_g_precision_test.tj',profile,'-o',precision])
                for gc in ('full','generational'):
                    assert run([precision],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))==b'precision PASS\n'
                oracle=tmp/'oracle';run([cc,'build',src,profile,'-o',oracle]);assert run([oracle])==b'oracle PASS\n'
            print(f'{cc}: math smoke 6/6; precision 6/6; Python math oracle {count} checks x 3 profiles PASS',flush=True)
            parallel=tmp/'parallel'
            run([cc,'build','examples/math_parallel_test.tj','-O3','-o',parallel])
            for fibers in ('0','1'):
                assert run([parallel],dict(ENV,TJ_ENABLE_FIBERS=fibers,TJ_GC_STRESS_EVERY='1'))==b'parallel math PASS\n'
            print(f'{cc}: 2 parallel math executions PASS',flush=True)
