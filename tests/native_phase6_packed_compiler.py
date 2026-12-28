#!/usr/bin/env python3
"""Packed columns, read-only publication, split arena budget and deterministic compiler IR."""
import os, subprocess, sys, tempfile
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1'
def run(args,env=base):
    p=subprocess.run([str(x) for x in args],env=env,text=True,capture_output=True,timeout=300)
    if p.returncode: raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p
with tempfile.TemporaryDirectory(prefix='tj-packed-') as td:
    d=Path(td); unit=d/'unit'; ll=d/'test.ll'; exe=d/'test'; src=d/'test.tj'
    run([os.getenv('CC','clang'),'-O2','-pthread','tests/native_compiler_packed_unit.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',unit])
    for gc in ('full','generational'):
        for slab in ('4','8','32'):
            env=dict(base,TJ_COMPILER_ARENAS='1',TJ_COMPILER_ARENA_SPLIT='1',TJ_COMPILER_ARENA_KIB=slab,TJ_COMPILER_ARENA_LIMIT_MB='1',TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_GC_MODE=gc)
            assert 'PASS' in run([unit],env).stdout
    print('Packed columns, sealed graph, split arenas: PASS (6 configurations)',flush=True)
    src.write_text('''struct Pair:\n    n: int\nfn main():\n    let b = bytearray()\n    compilerPackedPush(b, 4294967295)\n    compilerPackedPush(b, 17)\n    let sealed = compilerPackedSeal(b)\n    compilerPackedSet(b, 0, 9)\n    let values: []int = [2, 3, 4]\n    compilerArrayTruncate(values, 2)\n    compilerSealGraph(values)\n    println(compilerPackedGet(sealed, 0), compilerPackedLen(sealed), compilerPackedGet(b, 0), len(values), values[1])\n    let obj = Pair{n: 42}\n    compilerSealGraph(obj)\n    println(obj.n)\n''')
    expected='4294967295 2 9 2 3\n42'
    for comp in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        comp=str(Path(comp).resolve());reference=None
        for gc in ('full','generational'):
            for seal,prune,split,arena in [('0','0','0','0'),('1','1','1','0'),('1','1','1','1'),('1','0','0','1')]:
                env=dict(base,TJ_COMPILER_SEAL_AST=seal,TJ_COMPILER_AST_PRUNE=prune,TJ_COMPILER_ARENA_SPLIT=split,TJ_COMPILER_ARENAS=arena,TJ_COMPILER_ARENA_LIMIT_MB='1',TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_COMPILER_COMPACT_AST='1',TJ_COMPILER_EARLY_PLAN='1',TJ_COMPILER_PARALLEL_CLONES='1',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='262144')
                run([comp,'emit-ir',src,'-O3','-o',ll],env);raw=ll.read_bytes();assert reference in (None,raw),'packed compiler IR mismatch';reference=raw
        run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
        for gc in ('full','generational'):
            assert run([exe],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()==expected
        print(f'{comp}: 8 deterministic emissions, 2 packed-operation GC runs PASS',flush=True)

        # A persisted definition/use index must be rejected after a row,
        # operand, or terminator changes without publishing a fresh snapshot.
        index_env = dict(base, TJ_COMPILER_R25_GRAPH='1', TJ_COMPILER_PERSISTENT_INDEX='1',
                         TJ_COMPILER_INT_BOX_FORWARD='1')
        run([comp, 'build', 'tests/structured_persistent_index_test.tj', '-O0', '-o', exe],
            index_env)
        assert run([exe], index_env).stdout.strip() == 'Persistent graph index: PASS'
        print(f'{comp}: persistent graph index PASS', flush=True)
    if Path('tjc').exists():
        # Stage 0 VM and compiled runtime agree on internal helper results.
        assert run(['./tjc','run',src]).stdout.strip()==expected
        print('Stage 0 VM packed-operation parity: PASS',flush=True)
