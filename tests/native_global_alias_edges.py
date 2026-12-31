#!/usr/bin/env python3
"""Exercise global publication and repeated borrow edges, including capture."""
import argparse, json, re, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail

SOURCE='''var count: int = 0
var payload: []string = ["initial"]
fn worker(lock: int) -> int:
    var i = 0
    while i < 32:
        mutexLock(lock)
        count += 1
        payload = ["retained",intToString(count)]
        mutexUnlock(lock)
        taskYield()
        i += 1
    return i
fn readBoth(a: any, b: any) -> bool:
    return a == 7 && b == 7
fn repeatRead(x: any) -> bool:
    return readBoth(x,x)
fn captureSecond(a: any, b: any) -> any:
    if a == 7:
        return b
    return 0
fn repeatCapture(x: any) -> any:
    return captureSecond(x,x)
fn safeCaller(x: int) -> bool:
    return repeatRead(x)
fn unsafeCaller(x: int) -> any:
    return repeatCapture(x)
fn main():
    let lock=mutexCreate()
    let a=spawn(worker,lock)
    let b=spawn(worker,lock)
    if join(a)!=32 || join(b)!=32 || count!=64 || payload[0]!="retained" || payload[1]!="64":
        throw Error("Failure", "global publication failed")
    mutexDestroy(lock)
    let retained=unsafeCaller(7)
    var i=0
    while i<200:
        let scratch=[intToString(i),"scratch"]
        i+=1
    if !safeCaller(7) || safeCaller(8) || retained!=7:
        throw Error("Failure", "borrow capture mismatch")
    println("Global and alias edges: PASS")
'''
EARLY='''var first: int = readLater()
var later: int = 2
fn readLater() -> int:
    return later
fn main():
    println("UNEXPECTED ENTRY")
'''

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args();report={'schema':1,'reports':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-global-alias-') as td:
        d=Path(td);src=d/'main.tj';src.write_text(SOURCE);early=d/'early.tj';early.write_text(EARLY)
        for c in a.compilers:
            c=str(Path(c).resolve(strict=True));row={'compiler':c,'pass':False,'runs':[]};report['reports'].append(row)
            ll=d/'app.ll';exe=d/'app';env=dict(STRICT,TJ_COMPILER_INTERNALS='0',TJ_INTERPROCEDURAL_ESCAPE='1',TJ_STACK_BOXES='1',TJ_UNIFIED_RUNTIME='1',TJ_PRECISE_ROOTS='1',TJ_ROOT_LIVENESS='1')
            def build(source):
                ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
                r=run([c,'emit-ir',source,'-O3','-o',ll],env)
                if r.returncode or not ll.is_file() or 'text_imports=0 legacy_escape=0' not in detail(r):return False,detail(r)
                row["emission_trace"]=detail(r)
                r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
                return r.returncode==0 and exe.is_file(),detail(r)
            ok,diagnostic=build(src)
            if not ok:row['diagnostic']=diagnostic;save();continue
            bodies=dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}',ll.read_text(),re.S))
            # Require resolved noncapture to drive the retained stack-box transformation.
            # Exactly four of the fixture parameters are noncapturing (both
            # reader params, its forwarding param, and the first captureSecond param).
            row['borrow_summary']=bool(re.search(r'parameters=13 noncapture=4\b',row['emission_trace']))
            row['safe_stack_promotion']='call void @tj_scalar_stack_int(' in bodies.get('safeCaller','')
            row['unsafe_heap_box']='call void @tj_scalar_stack_int(' not in bodies.get('unsafeCaller','') and 'call ptr @tj_int(' in bodies.get('unsafeCaller','')
            for gc in ('full','generational'):
                for fiber in ('0','1'):
                    r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'))
                    row['runs'].append({'gc':gc,'fiber':fiber,'pass':r.returncode==0 and r.stdout==b'Global and alias edges: PASS\n','diagnostic':detail(r)})
            ok,diagnostic=build(early)
            if ok:
                r=run([exe],BASE);diagnostic=detail(r);row['early_rejected']=r.returncode!=0 and 'module global not initialized' in diagnostic and 'UNEXPECTED ENTRY' not in diagnostic
            else:row['early_rejected']=False
            row['early_diagnostic']=diagnostic
            row['pass']=row['borrow_summary'] and row['safe_stack_promotion'] and row['unsafe_heap_box'] and row['early_rejected'] and len(row['runs'])==4 and all(r['pass'] for r in row['runs']);save();print(c,row['pass'],flush=True)
    report['pass']=all(row['pass'] for row in report['reports']);save();return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
