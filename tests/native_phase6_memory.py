#!/usr/bin/env python3
"""Compact runtime differential, scalar LLVM assertions, and white-box GC checks."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
clean={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base=dict(clean,TJ_REQUIRE_GC='1',TJ_GC_MIN_BYTES='4096',TJ_GC_NURSERY_BYTES='4096',TJ_GC_STRESS_EVERY='5')
def run(args,env=base):
    return subprocess.run([str(x) for x in args],env=env,check=True,capture_output=True,text=True,timeout=180)
with tempfile.TemporaryDirectory() as td:
    d=Path(td);unit=d/'unit';exe=d/'fixture';ir=d/'fixture.ll'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_gc_compact_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    configurations=0
    for gc in ('full','generational'):
        for compact in ('0','1'):
            for serial_sweep in ('0','1'):
                for execution in ('serial','parallel'):
                    env=dict(base,TJ_GC_MODE=gc,TJ_COMPACT_VALUES=compact,TJ_GC_BATCH_SERIAL_SWEEP=serial_sweep,TJ_GC_WORKERS='4',TJ_GC_PARALLEL_MIN_OBJECTS='1')
                    assert 'PASS' in run([unit,execution],env).stdout
                    configurations+=1
    print(f'Compact GC white-box matrix: PASS ({configurations} configurations)',flush=True)
    runs=0;expected=sum(i//7+i%13 for i in range(200))
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        src='examples/native_phase6_memory_test.tj'
        for profile in ('-O0','-O3'):
            run([compiler,'emit-ir',src,profile,'-o',ir],clean);text=ir.read_text()
            if profile=='-O3':
                body=re.search(r'define i64 @tj_fn_scalarStep\([^\n]+\n(.*?)\n}',text,re.S)[1]
                assert 'sdiv i64' in body and 'srem i64' in body and '@tj_int_div(' not in body and '@tj_int_rem(' not in body,body
                body=re.search(r'define i64 @tj_fn_dynamicDivisor\([^\n]+\n(.*?)\n}',text,re.S)[1]
                assert '@tj_int_div(' in body and '@tj_int_rem(' in body,body
            run([compiler,'build',src,profile,'-o',exe],clean);
            for gc in ('full','generational'):
                for compact in ('0','1'):
                    for fibers,tlab in [('1','0'),('0','1')]:
                        env=dict(base,TJ_GC_MODE=gc,TJ_COMPACT_VALUES=compact,TJ_ENABLE_FIBERS=fibers,TJ_DISABLE_TLAB=tlab,TJ_GC_WORKERS='4')
                        actual=run([exe],env).stdout.strip()
                        assert actual==f'Compiler memory runtime: PASS checksum={expected}',actual
                        runs+=1
            print(f'{compiler} {profile}: compact storage, scalar division and 8 GC/task runs PASS',flush=True)
    print(f'Compiler memory differential: PASS ({runs} executions)')
