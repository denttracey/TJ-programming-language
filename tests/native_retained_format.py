#!/usr/bin/env python3
"""Compiler-only generic byte span formatter: native/VM, GC, bounds, policy."""
import os,pathlib,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1];os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1',TJ_COMPILER_EXTENDED_TYPED='1')
fixture='examples/architecture_retained_format_test.tj'; expected=b'Retained format: PASS\n'
def run(args,env=BASE,ok=True):
    p=subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=300);assert (p.returncode==0)==ok,(args,p.stdout[-4000:],p.stderr[-4000:]);return p
with tempfile.TemporaryDirectory(prefix='tj-format-test-') as d:
    exe=pathlib.Path(d)/'format';ll=exe.with_suffix('.ll');count=0
    cs=[pathlib.Path(x).resolve() for x in sys.argv[1:]]
    assert run([cs[0],'vm-run',fixture]).stdout==expected
    for c in cs:
        run([c,'build',fixture,'-O3','-o',exe])
        for gc in ('full','generational'):
            for compact in ('0','1'):
                assert run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_COMPACT_VALUES=compact,TJ_REQUIRE_GC='1')).stdout==expected
                count+=1
        p=run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,TJ_COMPILER_INTERNALS='0'),ok=False);assert b'compiler-internal' in p.stdout+p.stderr
    print(f'Compiler span formatter: VM parity, {count} GC/representation executions, internal access rejection PASS')
