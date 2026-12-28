#!/usr/bin/env python3
"""GC tuning qualification: explicit opt-in policy, exact major hints, task parity."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base.update(TJ_GC_MODE='generational',TJ_REQUIRE_GC='1',TJ_GC_NURSERY_ADAPTIVE='1',TJ_GC_NURSERY_BYTES='4096',TJ_GC_MAJOR_INTERVAL='8',TJ_RUNTIME_PROFILE='1')
def run(args,env):
    return subprocess.run([str(x) for x in args],env=env,check=True,capture_output=True,text=True,timeout=180)
with tempfile.TemporaryDirectory() as tmp:
    work=Path(tmp)
    def compile_unit(name):
        exe=work/name
        run([os.getenv('CC','clang'),'-O2','-pthread',f'tests/{name}.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',exe],base)
        return exe
    policy=compile_unit('native_gc_policy_unit');major=compile_unit('native_gc_major_unit')
    print(run([policy],base).stdout.strip(),flush=True)
    for exact in ('0','1'):
        for workers in ('1','4'):
            r=run([major],dict(base,TJ_GC_NURSERY_ADAPTIVE='0',TJ_GC_MAJOR_INDEX_EXACT=exact,TJ_GC_WORKERS=workers,TJ_GC_PARALLEL_MIN_OBJECTS='1'))
            print(r.stdout.strip()+f' workers={workers}',flush=True)
    runs=0
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        exe=work/'tasks'
        run([compiler,'build','examples/native_generational_gc_test.tj','-O3','-o',exe],base)
        for fibers,tlab in [('1','0'),('0','1')]:
            for gc in ('1','4','auto'):
                for exact in ('0','1'):
                    r=run([exe],dict(base,TJ_ENABLE_FIBERS=fibers,TJ_DISABLE_TLAB=tlab,TJ_GC_WORKERS=gc,TJ_GC_MAJOR_INDEX_EXACT=exact,TJ_GC_PARALLEL_MIN_OBJECTS='1'))
                    assert r.stdout.strip()=='Generational GC tasks: PASS checksum=172840',r.stdout+r.stderr
                    m=re.search(r'header_bytes=(\d+) nursery=(\d+) promotion_age=(\d+) changes=(\d+) pressure_majors=(\d+)',r.stderr);assert m,r.stderr
                    header,nursery,age,changes,pressure=map(int,m.groups());assert header<=80 and 4096<=nursery<=32768 and 1<=age<=4,m.groups()
                    print(f'{compiler} adaptive fiber={fibers} tlab_disabled={tlab} gc={gc} exact={exact} nursery={nursery} age={age} changes={changes} pressure_majors={pressure}: PASS',flush=True)
                    runs+=1
    print(f'GC tuning qualification: PASS ({runs} native executions, 5 unit configurations)')
