#!/usr/bin/env python3
"""Exercise the actual native retained-target verifier on positive/negative CFGs.
The generated fixture uses the checked-in verifier, not a duplicate model.
No new source-corpus entry and no compatibility compilation.
"""
import argparse
import json
from pathlib import Path
import tempfile
from native_strict_cfg_regression import BASE, STRICT, run, detail


def source():
    return '''import "selfhost/ir/model"

fn fixture(input: int) -> bool:
    var mode=input
    let plan = sirDirectPlan(true)
    plan.retain=true
    plan.compactTarget=mode>=6
    if mode>=6:
        mode-=6
    var destination="right"
    if mode==5:
        destination="missing"
    sirTargetEmit(plan,14,["%condition","left",destination])
    sirTargetEmit(plan,2,["left"])
    sirTargetEmit(plan,13,["join"])
    sirTargetEmit(plan,2,["right"])
    sirTargetEmit(plan,13,["join"])
    sirTargetEmit(plan,2,["join"])
    var incoming=["%result","i64","1","left","2","right"]
    if mode==1:
        incoming[5]="entry"
    elif mode==2:
        incoming[5]="left"
    elif mode==3:
        incoming=["%result","i64","1","left"]
    elif mode==4:
        incoming[5]="missing"
    sirTargetEmit(plan,11,incoming)
    sirTargetEmit(plan,15,["i64","%result"])
    plan.blockCount=4
    if input==12:
        compilerPackedSet(plan.targetIDs,0,len(plan.targetPool))
    return sirTargetVerify(plan)

# Exercise the branch-only fast path and corrupt tape shape independently.
fn noPhiFixture(mode:int,compact:bool)->bool:
    let plan=sirDirectPlan(true)
    plan.retain=true
    plan.compactTarget=compact
    var target="done"
    if mode==1:
        target="missing"
    sirTargetEmit(plan,13,[target])
    sirTargetEmit(plan,2,["done"])
    if mode==2:
        sirTargetEmit(plan,2,["done"])
    elif mode==3:
        sirTargetEmit(plan,1,["no terminator"])
    else:
        sirTargetEmit(plan,15,["i64","0"])
    plan.blockCount=2
    if mode==4:
        compilerPackedSet(plan.targetStarts,1,4294967295)
    if mode==5:
        plan.blockCount=3
    if mode==6:
        compilerPackedSet(plan.targetKinds,0,0)
    return sirTargetVerify(plan)

fn main():
    if !fixture(0):
        throw Error("Failure", "valid phi graph rejected")
    var mode=1
    while mode<=5:
        if fixture(mode):
            throw Error("Failure", "invalid phi graph accepted")
        mode+=1
    if !fixture(6):
        throw Error("Failure", "valid packed phi graph rejected")
    mode=7
    while mode<=12:
        if fixture(mode):
            throw Error("Failure", "invalid packed graph accepted")
        mode+=1
    for compact in [false,true]:
        if !noPhiFixture(0,compact):
            throw Error("Failure", "valid branch-only graph rejected")
        mode=1
        while mode<=6:
            if noPhiFixture(mode,compact):
                throw Error("Failure", "invalid branch-only graph accepted")
            mode+=1
    println("Retained target verifier: PASS (4 valid, 23 invalid)")
'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers', nargs='+')
    p.add_argument('--report-json', type=Path)
    a=p.parse_args()
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-target-verifier-') as td:
        d=Path(td); src=d/'fixture.tj'; src.write_text(source())
        for c in a.compilers:
            c=str(Path(c).resolve(strict=True)); ll=d/'fixture.ll'; exe=d/'fixture'; ll.unlink(missing_ok=True); exe.unlink(missing_ok=True)
            row={'compiler':c,'emission':False,'link':False,'runs':[],'pass':False}; reports.append(row)
            r=run([c,'emit-ir',src,'-O3','-o',ll],STRICT)
            row['emission']=r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(r)
            if not row['emission']: row['diagnostic']=detail(r); continue
            r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
            row['link']=r.returncode==0 and exe.is_file()
            if not row['link']: row['diagnostic']=detail(r); continue
            for mode in ('full','generational'):
                r=run([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY='10',TJ_REQUIRE_GC='1'))
                row['runs'].append({'gc':mode,'pass':r.returncode==0 and r.stdout==b'Retained target verifier: PASS (4 valid, 23 invalid)\n','diagnostic':detail(r)})
            row['pass']=len(row['runs'])==2 and all(r['pass'] for r in row['runs'])
    for r in reports: print(f"{r['compiler']}: {'PASS' if r['pass'] else 'FAIL'}",flush=True)
    if a.report_json: a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    return 0 if reports and all(r['pass'] for r in reports) else 1

if __name__=='__main__': raise SystemExit(main())
