#!/usr/bin/env python3
"""Fresh-process paired retained-emission benchmark (no LLVM linking)."""
import argparse, hashlib, json, os, platform, re, signal, statistics, subprocess, tempfile, time
from pathlib import Path
from native_strict_cfg_regression import STRICT

def trial(compiler, source, key, mode, directory, timeout, extra_env=None):
    ll=directory/'program.ll'; measure=directory/'time.txt'; log=directory/'stderr.txt'
    for path in (ll,measure,log):path.unlink(missing_ok=True)
    darwin=platform.system()=='Darwin'
    # macOS reports bytes, Linux GNU time reports KiB.
    cmd=['/usr/bin/time', '-l' if darwin else '-v', compiler,'emit-ir',source,'-O3','-o',str(ll)]
    env=dict(STRICT,TJ_COMPILER_BACKEND='strict',**{key:mode})
    env.update(extra_env or {})
    start=time.monotonic()
    with log.open('wb') as stream:
        p=subprocess.Popen(cmd,env=env,stdout=stream,stderr=stream,start_new_session=True)
        try:rc=p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL);p.wait();rc=124
    wall=time.monotonic()-start
    diagnostic=log.read_text(errors='replace')
    match=re.search(r'(\d+)\s+maximum resident set size',diagnostic) if darwin else re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)',diagnostic)
    rss=int(match.group(1))*(1 if darwin else 1024) if match else None
    good=rc==0 and ll.is_file() and rss is not None and 'text_imports=0 legacy_escape=0' in diagnostic
    return {'mode':mode,'pass':good,'exit':rc,'wall_seconds':wall,'peak_rss_bytes':rss,'sha256':hashlib.sha256(ll.read_bytes()).hexdigest() if good else None,'diagnostic':diagnostic[-3000:] if not good else '', 'worker_counts':[int(x) for x in re.findall(r'TJ compiler [^\n]*?workers=(\d+)',diagnostic)], 'lowering_lanes':[int(x) for x in re.findall(r'TJ compiler lowering wave lanes=(\d+)',diagnostic)], 'fused_functions':[int(x) for x in re.findall(r'TJ compiler lowering wave lanes=\d+ fused=(\d+)',diagnostic)], 'pool_workers':[int(x) for x in re.findall(r'TJ pool workers=(\d+)',diagnostic)]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--trials',type=int,default=3);p.add_argument('--timeout',type=int,default=300);p.add_argument('--skip-selfhost',action='store_true');p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    if a.trials<1 or a.timeout<1:p.error('positive trials and timeout required')
    entries=['examples/phase_i_http_test.tj','examples/tj-torrent.tj']
    if not a.skip_selfhost:entries.append('selfhost/compiler_driver.tj')
    report={'schema':1,'platform':platform.platform(),'machine':platform.machine(),'trials':a.trials,'cases':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-packed-bench-') as d:
        for i,compiler in enumerate(a.compilers):
            compiler=str(Path(compiler).resolve(strict=True));key=['TJ_COMPILER_COMPACT_TARGET','TJ_COMPILER_NATIVE_COMPACT_TARGET'][i]
            for source in entries:
                row={'compiler':compiler,'entry':source,'flag':key,'runs':[],'pass':False};report['cases'].append(row)
                for j in range(a.trials):
                    for mode in (('0','1') if j%2==0 else ('1','0')):
                        r=trial(compiler,source,key,mode,Path(d),a.timeout);row['runs'].append(r);save()
                        if not r['pass']:break
                    if not row['runs'][-1]['pass']:break
                row['pass']=len(row['runs'])==2*a.trials and all(r['pass'] for r in row['runs']) and len({r['sha256'] for r in row['runs']})==1
                if row['pass']:
                    row['median']={mode:{k:statistics.median(r[k] for r in row['runs'] if r['mode']==mode) for k in ('wall_seconds','peak_rss_bytes')} for mode in ('0','1')}
                print(compiler,source,'PASS' if row['pass'] else 'FAIL',row.get('median',''),flush=True);save()
    report['pass']=all(x['pass'] for x in report['cases']);save();return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
