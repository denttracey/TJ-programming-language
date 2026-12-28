#!/usr/bin/env python3
"""Strict retained dispatch regressions with exact output and four GC modes."""
import argparse, gzip, json, os, tempfile, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail
CASES = {
 'af_callable_resolution_test': b'42 42 42 42 42 42\n',
 'af_compound_constraints_test': b'TJ 42\n',
 'af_generic_constraints_test': b'TJ native TJ\n',
 'af_language_followup_test': b'42 42 2.5\n42 42\ncleanup\n42\ncleanup\nbad\n42\nnone\n4 a\n2 b\n9 c\n4\n',
 'af_nested_lambda_test': b'42 52\n42\n',
 'af_nested_statement_test': b'42 42\n',
 'af_scoped_callables_test': b'42\n42\n42\n42\n42\n',
 'af_statement_lambda_test': b'41 41 42 42\n42 36\nvoid block\n',
 'architecture_v_structural_test': b'42 ok 7 yes 9\n12 fallback\n5\n42 -1 0\n',
 'callable_arity_test': b'7 42 sum=42\nping\n9 ok\n36 42\n',
 'generic_functions_test': b'42\nhello\n3\n2 99 1\npair cleanup\n17 success\npair cleanup\npair rejected\n42\nanswer: 42 other: 7 3\nanswer: 5\noriginal\ncallback cleanup\ncallback rejected\ngeneric functions: PASS\n',
 'interfaces_traits_test': b'hi REX! hi cat NAME 3 5 12\n',
 'lambda_capture_test': b'42 40 42\n42 43 42\n42\ncallback ok\n',
 'language_architecture_types_test': b'Language architecture composition: PASS\n',
 'phase_i_callable_parallel_test': b'parallel callable iteration PASS\n',
 'phase_i_hardening_test': b'hardening PASS\n',
 'phase_i_http_test': b'HTTP PASS\n',
 'phase_i_security_edges_test': b'security edges PASS\n',
 'phase_i_server_lifecycle_test': b'server lifecycle PASS\n',
 'phase_i_web_features_test': b'sessions PASS\nweb features PASS\n',
 'super_static_test': b'super and static methods: PASS\n',
 'tuple_assignment_test': b'tuple assignment and result composition: PASS\n',
 'module_execution': b'main\n42\n',
}
def qualify(task):
    compiler, profile, case = task
    row = dict(case=case, profile=profile, emission=False, link=False, runs=[], **{'pass':False})
    with tempfile.TemporaryDirectory(prefix='tj-strict-dispatch-') as td:
        d=Path(td); ll=d/'source.ll'; exe=d/'program'
        src=f'examples/{case}.tj'
        if case=='module_execution':
            src=d/'module.tj'; src.write_text('fn main():\n    println("main")\nlet x=40\nprintln(x+2)\n')
        try:
            p=run([compiler,'emit-ir',src,'-'+profile,'-o',ll],STRICT)
            row['emission']=p.returncode==0 and ll.is_file() and ll.stat().st_size>0 and 'text_imports=0 legacy_escape=0' in detail(p)
            if not row['emission']: row['diagnostic']=detail(p); return row
            p=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-'+profile],BASE)
            row['link']=p.returncode==0 and exe.is_file()
            if not row['link']: row['diagnostic']=detail(p); return row
            for mode,stress in [('full','0'),('generational','0'),('full','10'),('generational','10')]:
                result=dict(mode=mode,stress=stress,**{'pass':False})
                row['runs'].append(result)
                try:
                    with tempfile.TemporaryDirectory(dir=d) as files:
                        args=[exe,files] if case=='phase_i_hardening_test' else [exe]
                        p=run(args,dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'),timeout=120)
                        result['pass']=p.returncode==0 and p.stdout==CASES[case]
                        if result['pass'] and case=='phase_i_hardening_test':
                            f=Path(files); result['pass']=(f/'upload').read_bytes()==bytes.fromhex('00ff80') and (f/'sessions').stat().st_mode&0o777==0o600 and gzip.decompress((f/'gzip').read_bytes())==b'hello world '*256
                        result['diagnostic']='' if result['pass'] else detail(p)
                except (subprocess.TimeoutExpired,OSError,ValueError) as e: result['diagnostic']=str(e)
            row['pass']=all(r['pass'] for r in row['runs']) and len(row['runs'])==4
        except (subprocess.TimeoutExpired,OSError) as e: row['diagnostic']=str(e)
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=Path);p.add_argument('--jobs',type=int,default=2);p.add_argument('--profiles',nargs='+',default=['O3'],choices=['O0','O1','O2','O3','Os']);p.add_argument('--cases',nargs='+',choices=list(CASES),default=list(CASES));a=p.parse_args()
    reports=[]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for compiler in a.compilers:
            c=str(Path(compiler).resolve(strict=True)); rows=[]
            tasks=[(c,p,n) for p in a.profiles for n in a.cases]
            for row in pool.map(qualify,tasks):
                rows.append(row); print(f"{c} {row['profile']} {row['case']}: {'PASS' if row['pass'] else 'FAIL'}",flush=True)
            reports.append(dict(compiler=c,cases=rows))
    if a.report_json: a.report_json.write_text(json.dumps(dict(schema=1,reports=reports),indent=2)+'\n')
    return 0 if all(r['pass'] for c in reports for r in c['cases']) else 1
if __name__=='__main__': raise SystemExit(main())
