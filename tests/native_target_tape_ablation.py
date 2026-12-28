#!/usr/bin/env python3
"""Compare packed and reference retained renderers byte-for-byte."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from native_strict_cfg_regression import STRICT, run, detail


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler')
    p.add_argument('--report-json',type=Path)
    group=p.add_mutually_exclusive_group()
    group.add_argument('--native',action='store_true',help='use native TJ operand arena')
    group.add_argument('--frozen-render',action='store_true',help='compare verified immutable row/operand snapshots')
    group.add_argument('--columnar',action='store_true',help='compare native columnar SSA emission')
    p.add_argument('--skip-selfhost',action='store_true')
    a=p.parse_args(); c=str(Path(a.compiler).resolve(strict=True)); rows=[]
    entries=['examples/hello.tj','examples/language_control_test.tj','examples/lambda_capture_test.tj','examples/architecture_v_structural_test.tj','examples/phase_i_http_test.tj']
    tasks=[(e,profile) for e in entries for profile in ('O0','O1','O2','O3','Os')]
    if not a.skip_selfhost: tasks.append(('selfhost/compiler_driver.tj','O3'))
    key='TJ_COMPILER_R20_FROZEN_RENDER' if a.frozen_render else ('TJ_COMPILER_COLUMNAR_IR' if a.columnar else ('TJ_COMPILER_NATIVE_COMPACT_TARGET' if a.native else 'TJ_COMPILER_COMPACT_TARGET'))
    with tempfile.TemporaryDirectory(prefix='tj-tape-ablation-') as td:
        path=Path(td)/'source.ll'
        for src,profile in tasks:
            row={'entry':src,'profile':profile,'pass':False,'sha256':{}};rows.append(row)
            for mode in ('0','1'):
                path.unlink(missing_ok=True)
                r=run([c,'emit-ir',src,'-'+profile,'-o',path],dict(STRICT,**{key:mode}))
                if r.returncode or not path.is_file() or 'text_imports=0 legacy_escape=0' not in detail(r):
                    row['diagnostic']=detail(r);break
                row['sha256'][mode]=hashlib.sha256(path.read_bytes()).hexdigest()
            row['pass']=len(row['sha256'])==2 and row['sha256']['0']==row['sha256']['1']
            print(f"{profile} {src}: {'PASS' if row['pass'] else 'FAIL'}",flush=True)
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'compiler':c,'arena_flag':key,'cases':rows},indent=2)+'\n')
    return 0 if all(r['pass'] for r in rows) else 1

if __name__=='__main__':raise SystemExit(main())
