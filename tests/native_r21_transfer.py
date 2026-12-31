#!/usr/bin/env python3
"""Verify private graph transfer, public builtin rejection and optimized execution."""
import argparse,hashlib,json,re,subprocess,tempfile
from pathlib import Path
from native_strict_cfg_regression import STRICT,BASE,ROOT
from native_fused_lowering import fixture

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage0',type=Path);p.add_argument('stage2',type=Path);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    c0,c2=[str(x.resolve(strict=True)) for x in (a.stage0,a.stage2)];rows=[]
    def save():a.report_json.write_text(json.dumps({'rows':rows,'pass':bool(rows) and all(x['pass'] for x in rows)},indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-r21-') as td:
        d=Path(td);src=d/'transfer.tj';ll=d/'out.ll';exe=d/'app'
        src.write_text('''fn main():
    let b=bytearray()
    compilerPackedFill(b,128,77)
    let frozen=compilerPackedTake(b)
    if compilerPackedLen(b)!=0 || compilerPackedGet(frozen,127)!=77:
        throw Error("Failure", "transfer failed")
    compilerPackedPush(b,99)
    if compilerPackedGet(frozen,0)!=77:
        throw Error("Failure", "alias changed")
    if compilerPackedSpanGet(frozen,126,2,1)!=77 || compilerPackedSpanGet(frozen,127,2,0)!=4294967295:
        throw Error("Failure", "span lookup failed")
    let r=bytearray()
    let h=bytearray()
    compilerPackedAppendRow(r,0,7,-4,0,2,2,2)
    compilerPackedPush(h,0)
    if compilerPackedValidateRows(r,h,4)!=0 || compilerPackedValidateRows(r,h,3)!=2:
        throw Error("Failure", "batch span check failed")
    compilerPackedSet(h,0,1)
    if compilerPackedValidateRows(r,h,4)!=1:
        throw Error("Failure", "row check failed")
    println("R21 PASS")
''')
        for c in (c0,c2):
            public=subprocess.run([c,'emit-ir',str(src),'-O3','-o',str(ll)],cwd=ROOT,env=dict(STRICT,TJ_COMPILER_INTERNALS='0'),capture_output=True,timeout=180)
            assert public.returncode!=0 and b'compiler-internal operation' in public.stdout+public.stderr
            subprocess.run([c,'emit-ir',str(src),'-O3','-o',str(ll)],cwd=ROOT,env=STRICT,check=True,timeout=180)
            assert 'call i64 @tj_compiler_packed_validate_rows_raw(' in ll.read_text() and 'call i64 @tj_compiler_packed_span_get_raw(' in ll.read_text()
            subprocess.run([c,'build',str(src),'-O3','-o',str(exe)],cwd=ROOT,env=STRICT,check=True,timeout=300)
            for gc in ('full','generational'):
                r=subprocess.run([str(exe)],cwd=ROOT,env=dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'),capture_output=True,timeout=120)
                rows.append(dict(compiler=c,gc=gc,case='builtin',**{'pass':r.returncode==0 and r.stdout==b'R21 PASS\n'},stderr=r.stderr.decode(errors='replace')[-1000:]));save()
        src.write_text(fixture())
        for gc in ('full','generational'):
            env=dict(STRICT,TJ_GC_MODE=gc,TJ_COMPILER_MEMORY_BUDGET_MB='2048',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_WORKER_TRACE='1')
            ref=None
            for name,w,transfer,persistent,ownership in [('serial','1','0','0','0'),('parallel','4','0','0','0'),('transfer','4','1','0','0'),('persistent-fallback','4','1','1','0'),('ownership-fallback','4','1','0','1')]:
                ll.unlink(missing_ok=True)
                r=subprocess.run([c2,'emit-ir',str(src),'-O3','-o',str(ll)],cwd=ROOT,env=dict(env,TJ_COMPILER_WORKERS=w,TJ_COMPILER_FUSED_LOWER='1',TJ_COMPILER_R21_TRANSFER_RENDER=transfer,TJ_COMPILER_PERSISTENT_ARENAS=persistent,TJ_DISABLE_OWNERSHIP=ownership),capture_output=True,timeout=300)
                log=r.stderr.decode(errors='replace');digest=hashlib.sha256(ll.read_bytes()).hexdigest() if r.returncode==0 and ll.is_file() else None
                if name=='serial':ref=digest
                fused=sum(map(int,re.findall(r'\bfused=(\d+)',log)))
                ok=bool(digest and digest==ref and 'text_imports=0 legacy_escape=0' in log and (w=='1' or fused>0))
                rows.append({'case':name,'gc':gc,'sha256':digest,'fused':fused,'pass':ok,'diagnostic':log[-3000:] if not ok else ''});save()
                print(gc,name,'PASS' if ok else 'FAIL',flush=True)
    return 0 if all(x['pass'] for x in rows) else 1
if __name__=='__main__':raise SystemExit(main())
