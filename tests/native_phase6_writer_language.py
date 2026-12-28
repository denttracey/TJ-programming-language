#!/usr/bin/env python3
"""Language sugar, compiler capability gate, direct numeric lookups and IR snapshots."""
import os, subprocess, sys, tempfile
from pathlib import Path
from compiler_test_role import is_selfhost
os.chdir(Path(__file__).resolve().parents[1])
base = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
internal = dict(base, TJ_COMPILER_INTERNALS='1')
def run(args, env=base, fail=False):
    p = subprocess.run(list(map(str,args)), env=env, capture_output=True, text=True, timeout=300)
    if (p.returncode != 0) != fail:
        raise AssertionError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p
source = '''struct Info:
    size: int
    name: string
fn scaled(value: int, scale: int = 2, offset: int = -1) -> int:
    return value * scale + offset
fn main():
    fn summary(value: Info, suffix: string = "bytes") -> string:
        return f"{{{value.name}}}: {scaled(value.size)} {suffix}"
    let i = Info{size: 8, name: "test"}
    println(summary(i))
    println(summary(i, "units"))
    println(scaled(8, 3, 4))
    let values: map[string]any = {"a": 21, "b": "42", "c": true, "d": 4.0, "e": "invalid"}
    var n = mapInt(values, "a")
    n += mapInt(values, "b")
    for key in []string{"c", "d", "e", "missing"}:
        try:
            n += mapInt(values, key)
        catch err:
            n += 1
    println(n)
'''
expected = '{test}: 15 bytes\n{test}: 15 units\n28\n67\n'
negative = [
    'fn main():\n    println(compilerEpoch())\n',
    'fn main():\n    println(compilerStartWorkers(2))\n',
    'fn main():\n    println(compilerGCProfile())\n',
    'fn main():\n    println(compilerPackedGet([1], 0))\n',
    'fn main():\n    println(f"bad {1")\n',
    'fn main():\n    println(f"bad }")\n',
    'fn main():\n    println(f"\n',
    'fn f(n: int = 1, k: int):\n    println(n, k)\nfn main():\n    f(1, 2)\n',
    'fn f(n: int = "bad"):\n    println(n)\nfn main():\n    f()\n',
    'fn f(n: int):\n    println(n)\nfn main():\n    f()\n',
    'fn main():\n    let n = 7\n    fn local() -> int:\n        return n\n    println(local())\n',
    'fn __tj_local_1_x_y():\n    println(1)\nfn main():\n    __tj_local_1_x_y()\n',
    'struct Info:\n    size: int\nfn main():\n    let x = Info{size: 2}\n    println(x.siz)\n',
]
private_src='''fn main():
    let a: []int = [1, 2]
    compilerArrayExtend(a, a)
    let b: []int = [3, 4]
    compilerSealGraph(b)
    compilerArrayExtend(a, b)
    println(len(a), a[0], a[2], a[5])
'''
with tempfile.TemporaryDirectory(prefix='tj-writer-language-') as td:
    d=Path(td); src=d/'main.tj'; ll=d/'main.ll'; exe=d/'main'; private=d/'private.tj'; bad=d/'bad.tj'
    src.write_text(source); private.write_text(private_src)
    if Path('tjc').exists():
        assert run(['./tjc','vm-run',src]).stdout==expected
        assert run(['./tjc','vm-run',private],internal).stdout.strip()=='6 1 1 4'
        print('Stage 0 VM language and bulk-append parity: PASS',flush=True)
    for name in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        c=str(Path(name).resolve())
        for text in negative:
            bad.write_text(text)
            run([c,'check',bad],fail=True)
        run([c,'check',private],fail=True)
        run([c,'check',private],internal)
        for opt in ('-O0','-O3','-Os'):
            run([c,'emit-ir',src,opt,'-o',ll])
            assert 'call i64 @tj_map_int_i64(' in ll.read_text(), 'missing direct scalar map lookup'
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,opt])
            for gc in ('full','generational'):
                assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==expected
        run([c,'build',private,'-O3','-o',exe],internal)
        assert run([exe],dict(base,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1')).stdout.strip()=='6 1 1 4'
        run([c,'check','examples/tj-torrent.tj'])
        print(f'{c}: {len(negative)+1} negative checks, 6 native language executions, bulk append and typed CLI PASS',flush=True)
        if not is_selfhost(c, base): continue
        for example in ('native_phase6_calls_test','native_structured_managed_test','native_private_cfg_test','native_traced_payload_test'):
            ref=None
            for packed,fine in [('0','0'),('1','0'),('1','1')]:
                env=dict(internal,TJ_COMPILER_COLUMNAR_IR=packed,TJ_COMPILER_FINE_IR_JOBS=fine,TJ_COMPILER_BALANCED_IR='1',TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_COMPILER_EARLY_PLAN='1',TJ_COMPILER_PARALLEL_CLONES='1',TJ_GC_MODE='generational')
                run([c,'emit-ir',f'examples/{example}.tj','-O3','-o',ll],env)
                raw=ll.read_bytes(); assert ref in (None,raw), f'columnar or fine scheduling changed {example}'; ref=raw
            run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
            for gc in ('full','generational'):
                run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))
        print(f'{c}: 12 deterministic columnar emissions and 8 native GC stress runs PASS',flush=True)
