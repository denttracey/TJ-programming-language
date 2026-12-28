#!/usr/bin/env python3
"""Strict internal module-slot storage and selector qualification; not source-global lowering."""
import argparse, json, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, run, detail

EXPECTED=b'Module global storage: PASS\n'
SOURCE=Path('tests/fixtures/phase_b_module_slots.tj.in')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    # Start without the individual strict flags. Conflicting legacy values
    # are intentionally set: the explicit strict selector must override them.
    env=dict(BASE,TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1',TJ_COMPILER_RETAIN_TARGET='0',TJ_COMPILER_EXTENDED_TYPED='0')
    report={'schema':1,'reports':[],'pass':False}
    def save(): a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-module-slots-') as td:
        d=Path(td); source=d/'module-slots.tj'; source.write_bytes(SOURCE.read_bytes())
        for compiler in a.compilers:
            c=str(Path(compiler).resolve(strict=True));ll=d/'slots.ll';exe=d/'slots';ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
            row={'compiler':c,'emission':False,'link':False,'gate':False,'runs':[],'pass':False};report['reports'].append(row)
            try:
                r=run([c,'emit-ir',source,'-O3','-o',ll],env)
                row['emission']=r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(r)
                if not row['emission']: row['diagnostic']=detail(r);continue
                r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
                row['link']=r.returncode==0 and exe.is_file()
                if not row['link']:row['diagnostic']=detail(r);continue
                r=run([c,'check',source],dict(env,TJ_COMPILER_INTERNALS='0'))
                row['gate']=r.returncode!=0 and 'compiler-internal operation' in detail(r)
                for gc in ('full','generational'):
                    for fiber in ('0','1'):
                        r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_GC_STRESS_EVERY='10',TJ_REQUIRE_GC='1'))
                        row['runs'].append({'gc':gc,'fibers':fiber,'pass':r.returncode==0 and r.stdout==EXPECTED,'diagnostic':detail(r)})
                row['pass']=row['gate'] and all(x['pass'] for x in row['runs']) and len(row['runs'])==4
            finally:save();print(c, 'PASS' if row['pass'] else 'FAIL',flush=True)
        r=run([a.compilers[0],'vm-run',source],BASE)
        report['vm_pass']=r.returncode==0 and r.stdout==EXPECTED
        report['vm_diagnostic']=detail(r)
        report['pass']=all(x['pass'] for x in report['reports']) and report['vm_pass'];save()
    return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
