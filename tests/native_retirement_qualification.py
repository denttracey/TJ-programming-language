#!/usr/bin/env python3
"""Retained-only native CLI, unified renderers, and private-slot alias promotion."""
import argparse, hashlib, json, re, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail

SOURCE='''fn read(x: any) -> bool:
    return x == 7
fn safeSlot(x: int) -> bool:
    var local: any = x
    return read(local)
fn unsafeSlot(x: int) -> any:
    var local: any = x
    return local
fn main():
    let kept = unsafeSlot(7)
    var i = 0
    while i < 100:
        let scratch = [intToString(i),"scratch"]
        i += 1
    if !safeSlot(7) || safeSlot(8) || kept != 7:
        throw Error("Failure", "private-slot alias mismatch")
    println("Private-slot aliases: PASS")
'''

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    compilers=[str(Path(c).resolve(strict=True)) for c in a.compilers]
    report={'schema':1,'retirement':[],'renderers':[],'aliases':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-retirement-') as td:
        d=Path(td);ll=d/'app.ll';exe=d/'app';src=d/'alias.tj';src.write_text(SOURCE)
        for mode in ('reference','unknown'):
            ll.unlink(missing_ok=True)
            r=run([compilers[1],'emit-ir','examples/hello.tj','-O0','-o',ll],dict(BASE,TJ_COMPILER_BACKEND=mode))
            report['retirement'].append({'mode':mode,'pass':r.returncode!=0 and not ll.exists(),'diagnostic':detail(r)})
        # Different retained renderers, not different compiler backends.
        for source in ('examples/hello.tj','examples/lambda_capture_test.tj','examples/phase_i_http_test.tj'):
            for profile in ('O0','O3'):
                row={'source':source,'profile':profile,'hashes':{},'pass':False}
                for packed in ('0','1'):
                    for mode in ('0','1','2'):
                        ll.unlink(missing_ok=True)
                        r=run([compilers[1],'emit-ir',source,'-'+profile,'-o',ll],dict(STRICT,TJ_COMPILER_NATIVE_COMPACT_TARGET=packed,TJ_COMPILER_TARGET_FAST_RENDER=mode))
                        if r.returncode or not ll.exists() or 'text_imports=0 legacy_escape=0' not in detail(r):
                            row['diagnostic']=detail(r);break
                        row['hashes'][packed+':'+mode]=hashlib.sha256(ll.read_bytes()).hexdigest()
                row['pass']=len(row['hashes'])==6 and len(set(row['hashes'].values()))==1
                report['renderers'].append(row);save()
        for c in compilers:
            row={'compiler':c,'runs':[],'pass':False};report['aliases'].append(row)
            ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
            r=run([c,'emit-ir',src,'-O3','-o',ll],dict(STRICT,TJ_COMPILER_INTERNALS='0'))
            if r.returncode or not ll.exists():row['diagnostic']=detail(r);save();continue
            bodies=dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}',ll.read_text(),re.S))
            row['safe_stack']='call void @tj_scalar_stack_int(' in bodies.get('safeSlot','')
            row['unsafe_heap']='call ptr @tj_int(' in bodies.get('unsafeSlot','') and 'call void @tj_scalar_stack_int(' not in bodies.get('unsafeSlot','')
            r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
            if r.returncode:row['diagnostic']=detail(r);save();continue
            for gc in ('full','generational'):
                for fiber in ('0','1'):
                    r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'))
                    row['runs'].append({'gc':gc,'fiber':fiber,'pass':r.returncode==0 and r.stdout==b'Private-slot aliases: PASS\n','diagnostic':detail(r)})
            row['pass']=row['safe_stack'] and row['unsafe_heap'] and all(x['pass'] for x in row['runs']);save()
    report['pass']=all(x['pass'] for k in ('retirement','renderers','aliases') for x in report[k]);save()
    print('Native retirement and unified rendering:', 'PASS' if report['pass'] else 'FAIL',flush=True)
    return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
