#!/usr/bin/env python3
"""Reference lexer/preflight parity, bounded root coloring, and call-handoff GC stress."""
import argparse, os, re, subprocess, tempfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compilers',nargs='+');p.add_argument('--selfhost',action='append',default=[],help='additional self-hosted compilers (also run lexer and preflight ablations)')
a=p.parse_args(); root=Path(__file__).resolve().parents[1];os.chdir(root)
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1')
seed=[Path(c).resolve(strict=True) for c in a.compilers]; selfhost=[Path(c).resolve(strict=True) for c in a.selfhost]
def run(args,env=base,ok=True,timeout=300):
    r=subprocess.run([str(x) for x in args],env=env,capture_output=True,timeout=timeout)
    if ok and r.returncode: raise RuntimeError(f'{args}: {r.returncode}\n{r.stdout.decode(errors="replace")}\n{r.stderr.decode(errors="replace")}')
    return r

def body(ir,name):return re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\) \{\n(.*?)^}',ir,re.M|re.S)[1]
with tempfile.TemporaryDirectory(prefix='tj-compact-handoff-') as td:
    d=Path(td);ll=d/'handoff.ll';exe=d/'handoff';model=d/'model'
    for c in seed+selfhost:
        run([c,'emit-ir','examples/native_phase6_root_handoff_test.tj','-O3','-o',ll]);raw=ll.read_text()
        for name,clears in [('handoff',4),('secondHandoff',2),('branchHandoff',4)]:
            f=body(raw,name);assert '%sir.gc.roots = alloca [2 x ptr]' in f and f.count('store ptr null, ptr %sir.root.')>=clears,(c,name,f)
        run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'])
        for gc in ('full','generational'):
            for fibers in ('0','1'):
                for stress in ('1','5'):
                    env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_GC_NURSERY_BYTES='16384',TJ_ENABLE_FIBERS=fibers,TJ_REQUIRE_GC='1')
                    assert run([exe],env).stdout.strip()==b'Managed call handoff: PASS'
        # The wide model is intentionally small but has more than 64
        # simultaneously rooted SSA values; do not stress every model allocation.
        run([c,'build','tests/structured_root_cfg_model_test.tj','-O3','-o',model])
        assert run([model],dict(base,TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='262144')).stdout.strip()==b'CFG root interference: PASS'
        print(f'{c}: 8 managed handoff GC/task runs; 70 simultaneous CFG roots PASS',flush=True)
    probes=[
      b'fn main():\n    let x=42 # plain\n    println(x)\n',
      b'fn main():\r\n\tlet x = 1.5e-2\r\n\tprintln(x)\r\n',
      b'fn main():\n    println("a\\n\\t\\\\b")\n',
      b'fn main():\n    println(`raw\\text`)\n',
      'fn main():\n    # Unicode comment: café\n    println("é🙂")\n'.encode(),
      b'fn main():\n    # malformed byte \xff\n    println(1)\n',
      b'fn main():\n    println("\xff")\n',
      b'fn main():\n    println("bad\\q")\n',
      b'fn main():\n    println("unterminated)\n',
      b'fn main():\n  println(1)\n',
      b'fn main():\n    let __tj_local_reserved=1\n',
      b'fn main():\n    println(1)\x00\n',
      b'namespace\nfn main():\n    println(1)\n',
      b'fn main():\n    let x: int = 1\n    println(x)\n',
      b'fn main():\n    let a, b = 1\n    println(a)\n',
    ]
    files=[]
    for i,data in enumerate(probes):
        f=d/f'lex{i}.tj';f.write_bytes(data);files.append(f)
    files += [root/'examples'/name for name in ('af_scoped_callables_test.tj','af_generic_constraints_test.tj','af_nested_lambda_test.tj','result_propagation_test.tj','tuple_assignment_test.tj','af_scalar_widening_test.tj','namespaces/main.tj','native_gui_geometry_test.tj')]
    for c in selfhost:
        ref=dict(base,TJ_COMPILER_ASCII_LEXER='0',TJ_COMPILER_TEMPLATE_PREFLIGHT='0',TJ_COMPILER_WORKERS='1')
        fast=dict(base,TJ_COMPILER_ASCII_LEXER='1',TJ_COMPILER_TEMPLATE_PREFLIGHT='1',TJ_COMPILER_WORKERS='1')
        valid=invalid=0
        for src in files:
            r=run([c,'tokens',src],ref,False);q=run([c,'tokens',src],fast,False)
            assert (r.returncode,r.stdout,r.stderr)==(q.returncode,q.stdout,q.stderr),(src,r.stderr,q.stderr)
            if r.returncode: invalid+=1;continue
            valid+=1
            run([c,'emit-ir',src,'-O3','-o',ll],ref);before=ll.read_bytes()
            run([c,'emit-ir',src,'-O3','-o',ll],fast);assert ll.read_bytes()==before,src
        print(f'{c}: {valid} valid lexer/IR and {invalid} invalid diagnostic ablations PASS',flush=True)
print('Phase 6 compact frontend and call handoff: PASS',flush=True)
