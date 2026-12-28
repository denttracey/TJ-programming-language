#!/usr/bin/env python3
"""One-shot diagnostic: compare phase-boundary live payload and peak RSS.
Not a timed performance claim. Compare exact generated IR across policies.
"""
import argparse, hashlib, json, os, pathlib, platform, re, subprocess, tempfile
P=pathlib.Path
ROOT=P(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('compiler',type=P);ap.add_argument('--source-tree',type=P,default=ROOT);ap.add_argument('--report-json',type=P,required=True);a=ap.parse_args()
    root=a.source_tree.resolve(strict=True);compiler=a.compiler.resolve(strict=True);report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    base={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};base.update(TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1',TJ_GC_MODE='full',TJ_COMPILER_ALLOC_TRACE='1',TJ_COMPILER_RAW_REF_INDEX='0',TJ_COMPILER_RAW_FORMAT_SPAN='0',TJ_PATH=str(root))
    data={'compiler':str(compiler),'source':str(root/'selfhost/compiler_driver.tj'),'platform':platform.platform(),'runs':[]}
    with tempfile.TemporaryDirectory(prefix='tj-r4-memory-policy-') as td:
        out=P(td)/'source.ll'
        for name,settings in [('cache-off',{'TJ_COMPILER_R4_CACHE':'0','TJ_COMPILER_EPOCH_COLLECT':'0'}),('default',{'TJ_COMPILER_R4_CACHE':'1','TJ_COMPILER_EPOCH_COLLECT':'0'}),('early-reclaim',{'TJ_COMPILER_R4_CACHE':'1','TJ_COMPILER_EPOCH_COLLECT':'1'})]:
            out.unlink(missing_ok=True)
            cmd=(['/usr/bin/time','-l'] if platform.system()=='Darwin' else ['/usr/bin/time','-f','TJ peak RSS KiB: %M'])+[str(compiler),'emit-ir',str(root/'selfhost/compiler_driver.tj'),'-O3','-o',str(out)]
            p=subprocess.run(cmd,cwd=root,env=dict(base,**settings),text=True,capture_output=True,timeout=300);log=p.stdout+p.stderr
            peak=re.search(r'(\d+)\s+maximum resident set size',log) if platform.system()=='Darwin' else re.search(r'TJ peak RSS KiB: (\d+)',log)
            phases=[{'phase':m[0],'requests':int(m[1]),'payload_bytes':int(m[2]),'live_payload_bytes':int(m[3])} for m in re.findall(r'TJ compiler allocations: phase=(.*?) requests=(\d+) payload_bytes=(\d+) live_payload_bytes=(\d+)',log)]
            row=dict(policy=name,settings=settings,exit=p.returncode,peak_rss_bytes=int(peak[1])*(1 if platform.system()=='Darwin' else 1024) if peak else None,phases=phases,sha256=hashlib.sha256(out.read_bytes()).hexdigest() if out.is_file() and p.returncode==0 else None,log=log)
            data['runs'].append(row);report.write_text(json.dumps(data,indent=2)+'\n');print(name,row['exit'],row['peak_rss_bytes'],flush=True)
    data['pass']=all(r['exit']==0 and r['peak_rss_bytes'] is not None and r['phases'] and r['sha256'] for r in data['runs']) and len({r['sha256'] for r in data['runs']})==1
    report.write_text(json.dumps(data,indent=2)+'\n');return 0 if data['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
