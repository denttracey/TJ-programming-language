#!/usr/bin/env python3
"""Execute R22 native ABI calls and check internal-only exposure and raw IR."""
import argparse,json,subprocess,tempfile
from pathlib import Path
from native_strict_cfg_regression import ROOT,BASE,STRICT

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);p.add_argument('--report-json',required=True,type=Path);a=p.parse_args();rows=[]
    def save():a.report_json.write_text(json.dumps({'rows':rows,'pass':bool(rows) and all(r['pass'] for r in rows)},indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-r22-') as td:
        d=Path(td);src=d/'r22.tj';ir=d/'out.ll';exe=d/'app'
        src.write_text('''fn main():
    let src=bytearray()
    let ids=bytearray()
    let dst=bytearray()
    compilerPackedPush(src,2)
    compilerPackedPush(src,0)
    compilerPackedPush(src,1)
    compilerPackedPush(ids,8)
    compilerPackedPush(ids,9)
    compilerPackedPush(ids,10)
    if compilerPackedRemap(dst,src,ids,0,3)!=0 || compilerPackedGet(dst,0)!=9 || compilerPackedGet(dst,1)!=7 || compilerPackedGet(dst,2)!=8:
        throw Error("Failure", "remap failed")
    compilerPackedSet(ids,1,0)
    if compilerPackedRemap(dst,src,ids,0,3)!=4294967295 || compilerPackedLen(dst)!=3:
        throw Error("Failure", "rollback failed")
    let records=bytearray()
    let handles=bytearray()
    let locs=bytearray(16)
    compilerPackedAppendRow(records,1,7,-4,0,0,0,0)
    compilerPackedAppendRow(records,0,7,-4,0,0,0,0)
    compilerPackedPush(handles,0)
    compilerPackedPush(handles,1)
    if compilerPackedIndexBlock(records,handles,locs,9)!=0 || compilerPackedGet(locs,0)!=11 || compilerPackedGet(locs,1)!=2 || compilerPackedGet(locs,3)!=1:
        throw Error("Failure", "block index failed")
    if compilerPackedIndexBlock(records,handles,locs,9)!=1:
        throw Error("Failure", "duplicate accepted")
    println("R22 PASS")
''')
        for cc in a.compilers:
            c=str(cc.resolve(strict=True));run=lambda args,env:subprocess.run([str(x) for x in args],cwd=ROOT,env=env,capture_output=True,timeout=300)
            r=run([c,'emit-ir',src,'-O3','-o',ir],dict(STRICT,TJ_COMPILER_INTERNALS='0'));ok=r.returncode!=0 and b'compiler-internal operation' in r.stdout+r.stderr;rows.append(dict(compiler=c,case='public rejection',**{'pass':ok}));save()
            r=run([c,'emit-ir',src,'-O3','-o',ir],STRICT);ok=r.returncode==0 and ir.is_file() and all(x in ir.read_text() for x in ('call i64 @tj_compiler_packed_remap_raw(','call i64 @tj_compiler_packed_index_block_raw('));rows.append(dict(compiler=c,case='raw ABI emission',**{'pass':ok},diagnostic=(r.stdout+r.stderr).decode(errors='replace')[-2000:] if not ok else ''));save()
            if not ok:continue
            r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ir,exe,'-O3'],BASE)
            if r.returncode!=0:rows.append(dict(compiler=c,case='link',**{'pass':False},diagnostic=(r.stdout+r.stderr).decode(errors='replace')[-2000:]));save();continue
            for gc in ('full','generational'):
                for stress in ('0','1'):
                    r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'));ok=r.returncode==0 and r.stdout==b'R22 PASS\n';rows.append(dict(compiler=c,case='execution',gc=gc,stress=stress,**{'pass':ok},diagnostic=(r.stdout+r.stderr).decode(errors='replace')[-2000:] if not ok else ''));save();print(c,gc,stress,'PASS' if ok else 'FAIL',flush=True)
    return 0 if rows and all(r['pass'] for r in rows) else 1
if __name__=='__main__':raise SystemExit(main())
