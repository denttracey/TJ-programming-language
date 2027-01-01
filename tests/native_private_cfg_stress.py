#!/usr/bin/env python3
"""Generated mixed reference/CFG stress with independent Python result oracle."""
import os,pathlib,re,subprocess,sys,tempfile
os.chdir(pathlib.Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
source='import "native/concurrency"\n'+pathlib.Path('examples/native_private_cfg_test.tj').read_text().split('fn main():')[0]
source+='''fn changingChild(p: CFGPair, n: int, rounds: int) -> int:
    let h = CFGHolder{child: p, label: n}
    var i = 0
    while i < rounds:
        h.child = CFGPair{x: n + i, y: 2}
        h.label = h.label + 1
        i += 1
    return h.child.x + h.child.y + h.label

fn tracedWorker(n: int) -> int:
    return changingChild(CFGPair{x: 1, y: 2}, n, 129)

fn main():
    var checksum = 0
'''
indices=(-(1<<63),-100,-1,0,1,2,3,31,(1<<63)-1)
expected=0;cases=0
for n in (-11,0,7,101):
    for idx in indices:
        for flag in (False,True):
            literal='(-9223372036854775807 - 1)' if idx==-(1<<63) else str(idx)
            tf=str(flag).lower();a=[n,n+1,n+2]
            if flag:
                if 0<=idx<3:a[idx]=n+10
            else:a[1]=n+20
            if 0<=idx<3:
                expected+=sum(a)+a[idx]
                source+=f'    checksum += cfgArray({n}, {literal}, {tf})\n'
            else:
                source+=f'    try:\n        cfgArray({n}, {literal}, {tf})\n        throw "expected bounds error"\n    catch err:\n        if toString(err) != "array index out of range":\n            throw err\n'
            expected+=n+7 if flag else n+15
            source+=f'    checksum += conditionalEscape({n}, {tf})\n'
            cases+=2
    for rounds in (0,1,2,17,129):
        expected+=(1+2+n) if rounds==0 else (n+rounds-1+2+n+rounds)
        source+=f'    checksum += changingChild(CFGPair{{x: 1, y: 2}}, {n}, {rounds})\n';cases+=1
    for flag in (False,True):
        tf=str(flag).lower()
        expected+=(2*n+15 if flag else n+2) # child.x + label
        source+=f'    let h{cases} = conditionalHolder(CFGPair{{x: 1, y: 2}}, {n}, {tf})\n    checksum += h{cases}.child.x + h{cases}.label\n'
        cases+=1
source+='    let first = spawn(tracedWorker, 10)\n    let second = spawn(tracedWorker, 20)\n    checksum += join(first) + join(second)\n    println(checksum)\n'
expected+=sum(2*n+259 for n in (10,20));cases+=2
def run(args,env=base):
    p=subprocess.run([str(a) for a in args],env=env,text=True,capture_output=True,timeout=180)
    if p.returncode:raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p.stdout.strip()
count=0
with tempfile.TemporaryDirectory(prefix='tj-traced-stress-') as tmp:
    d=pathlib.Path(tmp);src=d/'stress.tj';src.write_text(source)
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for opt in ('-O0','-O3'):
            ll,exe=d/'stress.ll',d/'stress'
            run([compiler,'emit-ir',src,opt,'-o',ll]);first=ll.read_bytes()
            run([compiler,'emit-ir',src,opt,'-o',ll]);assert ll.read_bytes()==first,(compiler,opt,'nondeterministic IR')
            fn=re.search(rb'^define [^\n]*@tj_fn_changingChild\([^\n]*\) \{\n(.*?)^\}',first,re.M|re.S)[1]
            assert fn.count(b'@tj_struct_direct(')==(1 if opt=='-O3' else 2) and b'@tj_struct_fixed(' not in fn,(compiler,opt,fn)
            if opt=='-O3':assert b'load ptr' in fn and b'%sir.gc.roots' in fn
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for stress in ('1','10'):
                for fibers,workers in (('0','1'),('1','4')):
                    assert run([exe],dict(base,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY=stress,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS=workers))==str(expected),(compiler,opt,stress,fibers,expected)
                    count+=1
            print(f'{compiler} {opt}: {cases} CFG/reference cases, checksum={expected}, repeatable IR PASS',flush=True)
print(f'Private CFG generated stress: PASS ({count} executions)')
