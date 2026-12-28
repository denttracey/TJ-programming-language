#!/usr/bin/env python3
"""Generated signed-edge facts, joins, loop fallback and recursive-call parity."""
import hashlib, os, pathlib, random, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
rng=random.Random(60417);ops=['==','!=','<','<=','>','>='];compare={'==':lambda x,y:x==y,'!=':lambda x,y:x!=y,'<':lambda x,y:x<y,'<=':lambda x,y:x<=y,'>':lambda x,y:x>y,'>=':lambda x,y:x>=y}
lines=[];expected=0;checks=[];values=[-9223372036854775808,-1000001,-1000000,-11,-1,0,1,11,1000000,1000001,9223372036854775807]
# Each branch establishes one condition; its nested comparison may be implied,
# contradicted or independent. Keep return values small even at int64 extremes.
for i in range(48):
    op1,op2=rng.choice(ops),rng.choice(ops);a,b=rng.choice([-1000000,-10,0,10,1000000]),rng.choice([-1000000,-10,0,10,1000000]);reverse=bool(i%2)
    c1=f'{a} {op1} n' if reverse else f'n {op1} {a}';c2=f'n {op2} {b}' if reverse else f'{b} {op2} n'
    lines += [f'fn test{i}(n: int) -> int:',f'    if {c1}:',f'        if {c2}:',f'            return {i+1}',f'        return {i+2}',f'    if {c2}:',f'        return {i+3}',f'    return {i+4}','']
    for x in values:
        first=compare[op1](a,x) if reverse else compare[op1](x,a);second=compare[op2](x,b) if reverse else compare[op2](b,x)
        result=i+(1 if first and second else 2 if first else 3 if second else 4)
        # INT64_MIN syntax is evaluated using a representable subtraction.
        literal='(-9223372036854775807 - 1)' if x==-9223372036854775808 else str(x)
        checks.append(f'    checksum += test{i}({literal})');expected+=result
lines += ['fn loop(n: int) -> int:','    var i = 0','    var count = 0','    while i < n:','        if i < 2:','            count += 1','        else:','            count += 3','        i += 1','    return count','',
          'fn even(n: int) -> int:','    if n <= 0:','        return 1','    return odd(n - 1)','',
          'fn odd(n: int) -> int:','    if n <= 0:','        return 0','    return even(n - 1)','',
          'fn main():','    var checksum = 0',*checks,'    checksum += loop(7) + even(8) + odd(7)','    println(checksum)'];expected+=17+1+1

def run(args,env=base):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode:raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
count=0
with tempfile.TemporaryDirectory(prefix='tj-phase6-stress-') as td:
    d=pathlib.Path(td);src=d/'corpus.tj';ll=d/'corpus.ll';exe=d/'corpus';src.write_text('\n'.join(lines)+'\n')
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for profile in ('-O0','-O3'):
            run([compiler,'emit-ir',src,profile,'-o',ll]);data=ll.read_bytes();run([compiler,'emit-ir',src,profile,'-o',ll]);assert ll.read_bytes()==data,'nondeterministic IR'
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,profile])
            for gc in ('full','generational'):
                for fibers,workers in (('0','1'),('1','4')):
                    got=run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='5',TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers))
                    assert got==str(expected),(compiler,profile,got,expected);count+=1
            print(f'{compiler} {profile}: {len(checks)} signed comparison cases plus loop/mutual recursion; checksum={expected}; repeatable IR PASS',flush=True)
print(f'Phase 6 generated stress: PASS ({count} executions)')
