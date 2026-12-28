#!/usr/bin/env python3
"""Check internal-only exposure and raw ABI calls for the R23 primitives."""
import argparse, json, tempfile
from pathlib import Path
from native_strict_cfg_regression import STRICT, run, detail

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs='+',type=Path)
    p.add_argument('--report-json',required=True,type=Path)
    a=p.parse_args();rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-r23-abi-') as tmp:
        src=Path(tmp)/'check.tj';ir=Path(tmp)/'check.ll'
        for cc in a.compilers:
            c=str(cc.resolve(strict=True))
            for name,call,raw in [('CFG','compilerPackedCFG(a,a,a,a,a)','tj_compiler_packed_cfg_raw'),('definition','compilerPackedDefAt(a,a,a,0,0,0)','tj_compiler_packed_def_at_raw')]:
                src.write_text('fn main():\n    let a=bytearray()\n    println('+call+')\n')
                ir.unlink(missing_ok=True)
                r=run([c,'emit-ir',src,'-O3','-o',ir],dict(STRICT,TJ_COMPILER_INTERNALS='0'))
                ok=r.returncode!=0 and 'compiler-internal operation' in detail(r)
                rows.append(dict(compiler=c,case=name+' public rejection',**{'pass':ok},diagnostic='' if ok else detail(r)))
                ir.unlink(missing_ok=True)
                r=run([c,'emit-ir',src,'-O3','-o',ir],STRICT)
                ok=r.returncode==0 and ir.is_file() and 'call i64 @'+raw+'(' in ir.read_text()
                rows.append(dict(compiler=c,case=name+' raw ABI',**{'pass':ok},diagnostic='' if ok else detail(r)))
    ok=bool(rows) and all(r['pass'] for r in rows)
    a.report_json.write_text(json.dumps({'rows':rows,'pass':ok},indent=2)+'\n')
    for row in rows: print(row['compiler'],row['case'],'PASS' if row['pass'] else 'FAIL',flush=True)
    return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
