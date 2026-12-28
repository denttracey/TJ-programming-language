#!/usr/bin/env python3
"""Deterministic generated CFG corpus: clone cap, repeat emission, runtime parity."""
import hashlib, os, pathlib, random, re, subprocess, sys, tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
RNG=random.Random(40320)
N=40
coeffs=[(RNG.randint(2,9),RNG.randint(-9,9),RNG.randint(-9,9)) for _ in range(N)]
lines=[]
for i,(k,b,c) in enumerate(coeffs):
    lines += [f'fn pick{i}(n: int, flag: bool) -> int:', '    if flag:',
              f'        return n * {k} + ({b})','    else:',f'        return n + ({c})','',
              f'fn probe{i}(n: int, flag: bool) -> int:',
              f'    return pick{i}(n, true) + pick{i}(n + 1, true) + pick{i}(n, false) + pick{i}(n, flag)','']
lines += ['fn main():','    var checksum = 0']
expected=0
for i,(k,b,c) in enumerate(coeffs):
    for x in (-3,0,5):
        flag=(i+x)%2==0
        lines += [f'    checksum += probe{i}({x}, {str(flag).lower()})']
        expected += x*k+b+(x+1)*k+b+x+c+(x*k+b if flag else x+c)
lines += ['    println(checksum)']
def run(args,env=BASE):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
count=0
with tempfile.TemporaryDirectory(prefix='tj-cfg-stress-') as tmp:
    d=pathlib.Path(tmp); source=d/'corpus.tj'; source.write_text('\n'.join(lines)+'\n')
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for profile in ('-O0','-O3'):
            ll=d/'corpus.ll'; exe=d/'corpus'; digest=None
            for repeat in range(2):
                run([compiler,'emit-ir',source,profile,'-o',ll]);data=ll.read_bytes()
                current=hashlib.sha256(data).hexdigest();assert digest is None or digest==current,'nondeterministic emission';digest=current
            clone_names=re.findall(rb'^define [^\n]*@tj_fn_(__tj_spec_\d+)\(',data,re.M)
            assert len(set(clone_names))==len(clone_names),'duplicate clone definition'
            assert len(clone_names)==(64 if profile=='-O3' else 0),(compiler,profile,len(clone_names))
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,profile])
            for stress in ('1','10'):
                for fibers,workers in (('0','1'),('1','4')):
                    got=run([exe],dict(BASE,TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers))
                    assert got==str(expected),(compiler,profile,expected,got)
                    count+=1
            print(f'{compiler} {profile}: 40 CFG callees, {len(clone_names)} clones, checksum={expected}, repeatable IR PASS',flush=True)
print(f'Generated CFG stress: PASS ({count} executions)')
