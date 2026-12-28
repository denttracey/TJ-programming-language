#!/usr/bin/env python3
"""Run new revision behavior at O0 and O3; inspect actual private calls,
not just clone declarations, and stress both collectors."""
import argparse, json, os, pathlib, re, subprocess, tempfile
from native_direct_fields import ROOT,run
from native_scalar_constructors import body
ABI={'TJ_COMPILER_SCALAR_CONSTRUCTOR_IR':'1','TJ_COMPILER_SCALAR_FIELD_IR':'1','TJ_COMPILER_NATIVE_AGGREGATE_ABI':'1','TJ_COMPILER_NATIVE_AGGREGATE_REFS':'1','TJ_COMPILER_NATIVE_AGGREGATE_MUTATION':'1'}
CASES={'boolean_literals_test':'Boolean literal control flow: PASS','math_random_test':'Math random: PASS','native_cfg_mutable_aggregate_test':'Native CFG mutable aggregates: PASS'}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2,type=pathlib.Path);p.add_argument('--report-json',type=pathlib.Path,required=True);a=p.parse_args();report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_INTERNALS='1')
    rows=[]
    def save():report.write_text(json.dumps({'cases':rows,'executions':sum(len(r['runs']) for r in rows)},indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-revision-critical-') as td:
        d=pathlib.Path(td);ll=d/'program.ll';exe=d/'program'
        for c in (x.resolve(strict=True) for x in a.compilers):
            for case,expected in CASES.items():
                for opt in ('-O0','-O3'):
                    settings=dict(env,**ABI) if opt=='-O3' else env
                    run([c,'emit-ir',ROOT/'examples'/f'{case}.tj',opt,'-o',ll],settings)
                    checks=[]
                    if case=='native_cfg_mutable_aggregate_test' and opt=='-O3':
                        ir=ll.read_text();prefix='__tj_native_aggregate_'
                        for caller,callee in [('readUpdate','makePacket'),('readUpdate','updatePacket'),('readBoth','updateBoth'),('handoff','freshName'),('readLoop','replaceLoop')]:
                            assert re.search(r'call i64 @tj_fn_'+prefix+callee+r'\(',body(ir,caller)),(c,caller,callee)
                            checks.append(caller+' -> '+callee)
                        alias=body(ir,'aliasUpdate');assert '@tj_fn_updateBoth(' in alias and '@tj_fn_'+prefix+'updateBoth(' not in alias,(c,alias)
                        checks.append('aliased arguments retain ordinary managed call')
                        for callee in ('updatePacket','updateBoth','freshName','replaceLoop'):
                            f=body(ir,prefix+callee);assert '@tj_gc_enter' in f and '@tj_gc_leave' in f and 'store ptr' in f,(c,callee)
                        checks.append('private functions contain traced roots and pointer stores')
                    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,opt],env)
                    row={'compiler':str(c),'case':case,'opt':opt,'ir_checks':checks,'runs':[]};rows.append(row)
                    for gc in ('full','generational'):
                        run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'),expected);row['runs'].append({'gc':gc,'stress_every':1,'pass':True});save()
                    print(c.name,case,opt,'2/2 PASS',flush=True)
    return 0
if __name__=='__main__':raise SystemExit(main())
