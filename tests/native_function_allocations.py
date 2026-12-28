#!/usr/bin/env python3
"""Serial inclusive compiler allocation attribution; require identical IR with trace off/on."""
import argparse, hashlib, json, os, re, subprocess, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(); p.add_argument('compiler',type=Path); p.add_argument('--source',type=Path,default=ROOT/'selfhost/compiler_driver.tj'); p.add_argument('--report-json',type=Path,required=True); a=p.parse_args()
compiler=a.compiler.resolve(strict=True); source=a.source.resolve(strict=True)
env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_PARALLEL_LOWER='0',TJ_COMPILER_FUSED_LOWER='0')
report={'source':str(source),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'rows':[],'pass':False}
with tempfile.TemporaryDirectory() as td:
    hashes=[]
    for mode in ('0','1'):
        ll=Path(td)/'output.ll'; ll.unlink(missing_ok=True)
        r=subprocess.run([str(compiler),'emit-ir',str(source),'-O3','-o',str(ll)],cwd=ROOT,env=dict(env,TJ_COMPILER_FUNCTION_ALLOC_TRACE=mode),capture_output=True,text=True,timeout=300)
        a.report_json.with_suffix('.'+mode+'.log').write_text(r.stdout+r.stderr)
        if r.returncode: raise SystemExit(r.stderr)
        hashes.append(hashlib.sha256(ll.read_bytes()).hexdigest())
        rows=[{'routine':fn,'target':bytes.fromhex(target).decode('utf-8',errors='replace'),'requests':int(n),'payload_bytes':int(b)} for fn,target,n,b in re.findall(r'^TJ function allocations: function=(\w+) target=([0-9a-f]*) requests=(\d+) payload_bytes=(\d+)$',r.stderr,re.M)]
        if mode=='0' and rows: raise SystemExit('profiling not opt-in')
        if mode=='1': report['rows']=rows
report['ir_hashes']=hashes; report['pass']=hashes[0]==hashes[1] and {r['routine'] for r in report['rows']}=={'sirCandidateBody','irRenderFunctionBody'} and any(r['requests']>0 for r in report['rows'])
report['totals']={name:{field:sum(r[field] for r in report['rows'] if r['routine']==name) for field in ('requests','payload_bytes')} for name in ('sirCandidateBody','irRenderFunctionBody')}
a.report_json.write_text(json.dumps(report,indent=2)+'\n'); print(f"{len(report['rows'])} function allocation samples, identical IR={hashes[0]==hashes[1]}, pass={report['pass']}"); raise SystemExit(0 if report['pass'] else 1)
