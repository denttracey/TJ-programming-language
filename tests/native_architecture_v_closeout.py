#!/usr/bin/env python3
"""Compiler cache roots and isolation, typed packed writes, diagnostic/IR parity."""
import os,pathlib,subprocess,sys,tempfile
from compiler_test_role import is_selfhost
ROOT=pathlib.Path(__file__).resolve().parents[1];os.chdir(ROOT)
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1')
def run(args,env=BASE):
    r=subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=300)
    assert r.returncode==0,(args,r.returncode,r.stdout[-2000:],r.stderr[-4000:]);return r
with tempfile.TemporaryDirectory(prefix='tj-v-closeout-') as td:
    d=pathlib.Path(td);unit=d/'unit';src=d/'packed.tj';ll=d/'program.ll';exe=d/'program'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_value_cache_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    assert b'PASS' in run([unit,'ordinary'],dict(BASE,TJ_COMPILER_VALUE_CACHE='1')).stdout
    for gc in ('full','generational'):
        for w in ('1','2'):
            assert b'PASS' in run([unit],dict(BASE,TJ_COMPILER_WORKERS=w,TJ_COMPILER_VALUE_CACHE='1',TJ_GC_MODE=gc,TJ_COMPILER_MEMORY_BUDGET_MB='1024')).stdout
    print('Compiler cache roots, collisions, bounded retention and ordinary runtime isolation: PASS',flush=True)
    src.write_text('''fn operand(n:int)->int:
    println(n)
    return n
fn main():
    let b=bytearray()
    compilerPackedPush(b,operand(17))
    compilerPackedPush(b,4294967295)
    compilerPackedSet(b,operand(0),operand(42))
    println(compilerPackedGet(b,0),compilerPackedGet(b,1))
    try:
        compilerPackedSet(b,2,1)
    catch e: Error:
        println("bounds")
''')
    generic=d/'indexed.tj'
    generic.write_text('fn first[T](xs:[]T)->T:\n    let T=xs[0]\n    return T\nfn main():\n    println(first[int]([]int{42}),first[string]([]string{"ok"}))\n')
    plain=d/'plain.tj';plain.write_text('fn main():\n    println(42)\n')
    bad=d/'bad.tj';bad.write_text('fn main():\n    let x:int="bad"\n')
    unicode=d/'unicode.tj';unicode.write_text('fn main():\n    println("λ")\n')
    expected=b'17\n0\n42\n42 4294967295\nbounds'
    fixtures=['examples/architecture_v_generics_test.tj','examples/af_nested_statement_test.tj','examples/native_escape_summary_test.tj','examples/native_parallel_test.tj']
    for c in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        c=pathlib.Path(c).resolve()
        for raw in ('0','1'):
            env=dict(BASE,TJ_COMPILER_RAW_WRITES=raw)
            run([c,'emit-ir',src,'-O3','-o',ll],env)
            text=ll.read_text();assert ('call ptr @tj_compiler_packed_push_raw(' in text)==(raw=='1'),(c,raw)
            run([c,'build',src,'-O3','-o',exe],env)
            for gc in ('full','generational'):
                assert run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()==expected
        for fixture in fixtures:
            run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,TJ_COMPILER_VALUE_CACHE='0'))
            ref=ll.read_bytes()
            for gc in ('full','generational'):
                for w in ('1','2'):
                    run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,TJ_COMPILER_VALUE_CACHE='1',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='262144',TJ_COMPILER_WORKERS=w))
                    assert ref==ll.read_bytes(),(c,fixture,gc,w)
        run([c,'build',generic,'-O3','-o',exe])
        for gc in ('full','generational'):
            assert run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()==b'42 ok'
        for fixture in [plain,unicode,generic,'examples/modules_nested/main.tj',*fixtures]:
            run([c,'emit-ir',fixture,'-O3','-o',ll]);ref=ll.read_bytes()
            for switches in [dict(TJ_COMPILER_PACKED_LEX='1'),dict(TJ_COMPILER_EDGE_COMPACT='1'),dict(TJ_COMPILER_CHUNK_LINES='1'),dict(TJ_COMPILER_PACKED_LEX='1',TJ_COMPILER_EDGE_COMPACT='1',TJ_COMPILER_CHUNK_LINES='1')]:
                run([c,'emit-ir',fixture,'-O3','-o',ll],dict(BASE,**switches))
                assert ref==ll.read_bytes(),(c,fixture,switches)
        ref=subprocess.run([str(c),'check',str(bad)],env=BASE,capture_output=True,timeout=30)
        alt=subprocess.run([str(c),'check',str(bad)],env=dict(BASE,TJ_COMPILER_PACKED_LEX='1'),capture_output=True,timeout=30)
        assert ref.returncode==alt.returncode==1 and ref.stderr==alt.stderr,(c,ref.stderr,alt.stderr)
        if is_selfhost(c, BASE):
            r=run([c,'check',plain],dict(BASE,TJ_COMPILER_PACKED_LEX='1',TJ_COMPILER_FRONTEND_TRACE='1'))
            assert b'TJ frontend direct packed lexer module=' in r.stderr,(c,r.stderr)
        print(f'{c}: typed packed writes, 6 GC runs, 16 cache/worker IR comparisons, 32 storage/pipeline IR comparisons, diagnostic parity PASS',flush=True)
print('Architecture V critical-path qualification: PASS')
