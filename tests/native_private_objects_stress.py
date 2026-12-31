#!/usr/bin/env python3
"""Exercise stack-array size cap, alias updates, extreme indices, and heap fallback."""
import os,pathlib,re,subprocess,sys,tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
N=(1,2,8,16,32,33,64)
indices=(-9223372036854775808,-100,-1,0,1,7,15,31,32,33,63,64,9223372036854775807)
# Express INT64_MIN without a positive out-of-range literal.
def literal(v):return '(-9223372036854775807 - 1)' if v==-(1<<63) else str(v)
lines=[]
for n in N:
    lines.extend([f'fn array{n}(x: int, index: int) -> int:', '    let a = ['+', '.join(f'x + {j}' for j in range(n))+']', '    let b = a','    b[0] = x + 99','    b[index] = x + 123',f'    return a[0] + b[{n-1}] + a[index]',''])
lines.append('fn main():')
lines.append('    var checksum = 0')
expected=0
for n in N:
    for i in indices:
        x=11
        a=[x+j for j in range(n)];a[0]=x+99
        if 0<=i<n:
            a[i]=x+123
            expected+=a[0]+a[-1]+a[i]
            lines.append(f'    checksum += array{n}({x}, {literal(i)})')
        else:
            lines.extend(['    try:',f'        array{n}({x}, {literal(i)})','        throw Error("Failure", "expected bounds error")','    catch err:','        if toString(err) != "array index out of range":','            throw err'])
lines.append('    println(checksum)')
def run(args,env=base):
    p=subprocess.run([str(a) for a in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode:raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
def body(ir,name):return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^\}',ir,re.M|re.S)[1]
count=0
with tempfile.TemporaryDirectory(prefix='tj-private-stress-') as tmp:
    d=pathlib.Path(tmp);src=d/'stress.tj';src.write_text('\n'.join(lines)+'\n')
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for opt in ('-O0','-O3'):
            ll,exe=d/'stress.ll',d/'stress'
            run([compiler,'emit-ir',src,opt,'-o',ll]);ir=ll.read_text()
            for n in N:
                fn=body(ir,f'array{n}');placed=opt=='-O3' and n<=32
                assert ('@tj_array_fixed(' not in fn)==placed,(compiler,opt,n)
                if placed:assert f'alloca [{n+1} x i64]' in fn and 'icmp ult i64' in fn
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for stress in ('1','10'):
                for fibers,workers in (('0','1'),('1','4')):
                    assert run([exe],dict(base,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers))==str(expected),(compiler,opt,stress,fibers)
                    count+=1
            print(f'{compiler} {opt}: {len(N)*len(indices)} array/edge cases, checksum={expected}, 32-element placement cap PASS',flush=True)
print(f'Private allocation generated stress: PASS ({count} executions)')
