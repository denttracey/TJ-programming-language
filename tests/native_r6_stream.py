#!/usr/bin/env python3
"""Compare final native SSA streaming against buffered and legacy formatting.
Keep the source, optimization, and worker count fixed within each comparison."""
import argparse, hashlib, json, os, pathlib, subprocess, tempfile, time
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compiler',type=pathlib.Path);p.add_argument('--report-json',type=pathlib.Path,required=True)
p.add_argument('--selfhost',action='store_true',help='also compare the full self-hosted compiler source')
a=p.parse_args();c=a.compiler.resolve(strict=True);root=pathlib.Path(__file__).resolve().parents[1]
base={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")}
base.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1',TJ_COMPILER_BACKEND='strict')
rows=[];passed=True
sources=['examples/hello.tj','examples/native_structured_managed_test.tj','examples/af_nested_statement_test.tj','examples/native_cfg_mutable_aggregate_test.tj','examples/phase_i_http_test.tj']
if a.selfhost:sources.append('selfhost/compiler_driver.tj')
with tempfile.TemporaryDirectory(prefix='tj-r6-stream-') as td:
    out=pathlib.Path(td)/'program.ll'
    for src in sources:
        for gc in ('full','generational'):
            hashes=[]
            for mode,flags in [('direct',{'TJ_COMPILER_DIRECT_STREAM':'1'}),('buffered',{'TJ_COMPILER_DIRECT_STREAM':'0'}),('whole-string',{'TJ_COMPILER_STREAM_IR':'0'})]:
                out.unlink(missing_ok=True);t=time.monotonic()
                r=subprocess.run([str(c),'emit-ir',src,'-O3','-o',str(out)],cwd=root,env=dict(base,TJ_GC_MODE=gc,**flags),capture_output=True,text=True,timeout=180)
                h=hashlib.sha256(out.read_bytes()).hexdigest() if r.returncode==0 and out.is_file() else None
                row=dict(source=src,gc=gc,mode=mode,exit=r.returncode,sha256=h,seconds=time.monotonic()-t)
                if r.returncode:row['log']=r.stdout+r.stderr
                rows.append(row);hashes.append(h)
            ok=all(hashes) and len(set(hashes))==1;passed=passed and bool(ok)
            print(src,gc,'3/3 PASS' if ok else 'FAIL',flush=True)
a.report_json.parent.mkdir(parents=True,exist_ok=True);a.report_json.write_text(json.dumps(dict(runs=rows,passed=passed),indent=2)+'\n')
raise SystemExit(0 if passed else 1)
