#!/usr/bin/env python3
"""Check restored GC polls, packed IR, scheduling order and lock profiling."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
from compiler_test_role import is_selfhost
os.chdir(Path(__file__).resolve().parents[1])
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1'
def run(args,env=base):
    r=subprocess.run([str(x) for x in args],env=env,capture_output=True,text=True,timeout=300)
    if r.returncode: raise RuntimeError(f'{args}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r
with tempfile.TemporaryDirectory(prefix='tj-ir-qualification-') as td:
    d=Path(td);src=d/'poll.tj';ll=d/'poll.ll';exe=d/'poll';model=d/'model'
    # A fallback managed loop must contain a real GC poll at its header.
    # The same marker in a string literal must not be changed.
    src.write_text('''import "native/concurrency"
fn managedLoop(values: []string) -> int:
    var n = 0
    while n < 30:
        n += len(values)
    return n
fn main():
    let values = ["value"]
    let t = spawn(managedLoop, values)
    println(join(t))
    println("  ; TJ task loop poll")
''')
    for c in sys.argv[1:] or ['./tjc-stage2-rebuilt']:
        c=str(Path(c).resolve())
        run([c,'build','tests/structured_packed_ir_test.tj','-O0','-o',model])
        for gc in ('full','generational'):
            assert run([model],dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout.strip()=='Packed IR instruction and verifier: PASS'
        run([c,'emit-ir',src,'-O0','-o',ll]);raw=ll.read_text()
        assert not re.search(r'^  ; TJ task loop poll$',raw,re.M),'unrestored GC poll marker'
        f=re.search(r'^define .*@tj_fn_managedLoop\([^\n]*\{\n(.*?)^}',raw,re.M|re.S)
        assert f, 'missing managed loop function'
        # The retained SSA renderer uses sir.bN instead of historical while.cond.N.
        # Require a real conditional loop header, a backward edge to it, and a poll
        # as its first instruction; do not infer a safepoint from a label alone.
        blocks=list(re.finditer(r'^([\w.]+):\n(.*?)(?=^[\w.]+:\n|\Z)',f[1],re.M|re.S))
        assert any(
            block[2].startswith('  call void @tj_gc_poll()\n')
            and re.search(r'^  br i1 .*label %',block[2],re.M)
            and any(re.search(r'^  br label %'+re.escape(block[1])+r'$',later[2],re.M) for later in blocks[i+1:])
            for i,block in enumerate(blocks)
        ), 'missing managed loop safepoint'
        run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
        assert run([exe],dict(base,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1')).stdout=='30\n  ; TJ task loop poll\n'
        print(f'{c}: packed IR verifier and real loop safepoint PASS',flush=True)
        if not is_selfhost(c, base): continue
        ref=None
        for gc in ('full','generational'):
            for balance,workers,arena in [('0','4','0'),('1','1','0'),('1','4','0'),('1','4','1')]:
                env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_BALANCED_IR=balance,TJ_COMPILER_IR_ARENAS=arena,TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_COMPILER_EARLY_PLAN='1',TJ_COMPILER_PARALLEL_CLONES='1',TJ_COMPILER_IR_TRACE='1',TJ_RUNTIME_PROFILE='1',TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='262144')
                r=run([c,'emit-ir','examples/native_phase6_calls_test.tj','-O3','-o',ll],env);raw=ll.read_bytes();assert ref in (None,raw),'schedule changed IR';ref=raw
                assert not re.search(rb'^  ; TJ task loop poll$',raw,re.M)
                if workers=='4':
                    assert re.search(r'IR worker ms=\d+ jobs=\d+ weight=\d+',r.stderr),r.stderr
                    stats=re.findall(r'^TJ profile (runtime_\w+_wait|object_wait|heap_shard_wait) calls=(\d+) total_ns=(\d+) contended=(\d+)$',r.stderr,re.M)
                    assert len(stats)==4 and all(int(n)<=int(calls) for _,calls,_,n in stats),stats
        print(f'{c}: 8 deterministic schedule/arena configurations and lock counters PASS',flush=True)
