#!/usr/bin/env python3
"""Compare adaptive storage off/on for identical strict native programs under both GCs."""
import argparse,json,os,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('compilers',nargs='+',type=Path);p.add_argument('--report-json',type=Path,required=True); a=p.parse_args()
env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
fixtures=['examples/native_array_mutation_test.tj','examples/tuple_arity_test.tj','examples/generic_hygiene_test.tj','examples/native_dynamic_sync_test.tj','examples/native_compound_aggregate_test.tj','examples/native_string_fastpath_test.tj','tests/phase6_unboxed_arrays_test.tj']
rows=[]
with tempfile.TemporaryDirectory() as td:
    exe=Path(td)/'fixture'
    for c in a.compilers:
        for src in fixtures:
            row={'compiler':str(c.resolve()),'source':src,'runs':[],'pass':False}; rows.append(row)
            try:
                r=subprocess.run([str(c.resolve()),'build',src,'-O3','-o',str(exe)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=300)
                if r.returncode: raise RuntimeError(r.stdout+r.stderr)
                for gc in ('full','generational'):
                    for stress in ('0','10'):
                        pair=[]
                        for adaptive in ('0','1'):
                            r=subprocess.run([str(exe)],cwd=ROOT,env=dict(env,TJ_UNBOXED_ARRAYS=adaptive,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'),capture_output=True,text=True,timeout=120)
                            pair.append(r);row['runs'].append(dict(gc=gc,stress=stress,adaptive=adaptive,exit=r.returncode,stdout=r.stdout,stderr=r.stderr))
                        if any(r.returncode for r in pair) or pair[0].stdout!=pair[1].stdout or 'FAIL' in pair[0].stdout: raise RuntimeError(f'{gc} stress={stress}: adaptive mismatch')
                row['pass']=True
            except (RuntimeError,subprocess.TimeoutExpired,OSError) as e: row['error']=str(e)
            print(c,src,'PASS' if row['pass'] else 'FAIL',flush=True);a.report_json.write_text(json.dumps({'rows':rows,'pass':all(r['pass'] for r in rows)},indent=2)+'\n')
raise SystemExit(0 if all(r['pass'] for r in rows) else 1)
