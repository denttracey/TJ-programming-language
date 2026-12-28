#!/usr/bin/env python3
"""Sanitize stack-box promotion, including stress collection and both schedulers."""
import argparse, json, os, re, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail
from native_global_alias_edges import SOURCE


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers', nargs=2)
    p.add_argument('--report-json', type=Path, required=True)
    a=p.parse_args()
    report={'schema':1,'reports':[],'pass':False}
    flags=['-fsanitize=address,undefined','-fno-sanitize-recover=all']
    cc=os.environ.get('CC','clang')
    def checked(args,env):
        r=run(args,env)
        if r.returncode: raise RuntimeError(detail(r))
        return r
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    try:
        with tempfile.TemporaryDirectory(prefix='tj-stack-sanitize-') as td:
            d=Path(td); src=d/'app.tj';src.write_text(SOURCE)
            rt=d/'runtime.o'; raw=d/'raw.ll'; instr=d/'instrumented.ll'; obj=d/'app.o';exe=d/'app'
            checked([cc,'-O1','-g','-fno-omit-frame-pointer',*flags,'-pthread','-c','runtime/tj_runtime.c','-o',rt],BASE)
            for c in a.compilers:
                c=str(Path(c).resolve(strict=True));row={'compiler':c,'runs':[],'pass':False};report['reports'].append(row)
                env=dict(STRICT,TJ_INTERPROCEDURAL_ESCAPE='1',TJ_STACK_BOXES='1',TJ_UNIFIED_RUNTIME='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1',TJ_COMPILER_INTERNALS='0')
                try:
                    r=checked([c,'emit-ir',src,'-O3','-o',raw],env)
                    text=raw.read_text();row['strict']='text_imports=0 legacy_escape=0' in detail(r)
                    row['promoted']='call void @tj_scalar_stack_int(' in text
                    assert row['strict'] and row['promoted']
                    text,n=re.subn(r'(?m)^(define [^\n]*?)\s*\{$',r'\1 sanitize_address {',text);assert n
                    instr.write_text(text)
                    checked([cc,'-O1','-g','-fno-omit-frame-pointer','-Wno-override-module',*flags,'-c',instr,'-o',obj],BASE)
                    checked([cc,*flags,obj,rt,'-pthread','-lm','-o',exe],BASE)
                    for gc in ('full','generational'):
                        for fiber in ('0','1'):
                            r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1',ASAN_OPTIONS='detect_stack_use_after_return=1:detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1'))
                            good=r.returncode==0 and r.stdout==b'Global and alias edges: PASS\n' and b'ERROR: AddressSanitizer' not in r.stderr and b'runtime error:' not in r.stderr
                            row['runs'].append({'gc':gc,'fiber':fiber,'pass':good,'diagnostic':detail(r)})
                            print(c,gc,fiber,'PASS' if good else 'FAIL',flush=True)
                    row['pass']=len(row['runs'])==4 and all(r['pass'] for r in row['runs'])
                except Exception as e:row['diagnostic']=str(e);print(c,'FAIL',str(e),flush=True)
                save()
        report['pass']=len(report['reports'])==2 and all(r['pass'] for r in report['reports'])
    except Exception as e:report['diagnostic']=str(e);print('FAIL',str(e),flush=True)
    save();return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
