#!/usr/bin/env python3
"""Alternating, identical-source strict serial compiler revision benchmark.
Timing is a measurement, not a correctness threshold. Both revisions run under
matching GC, worker and environment settings. Check exact IR SHA256 per trial.
Record individual phases, peak RSS, compiler/source hashes and all raw logs.
"""
import argparse, hashlib, json, os, platform, re, signal, statistics, subprocess, tempfile, time
from pathlib import Path
from native_strict_cfg_regression import STRICT, ROOT


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers',nargs=2,type=Path,help='validated baseline then candidate')
    p.add_argument('--trials',type=int,default=3)
    p.add_argument('--sources',nargs='+',default=['examples/phase_i_http_test.tj','examples/tj-torrent.tj','selfhost/compiler_driver.tj'])
    p.add_argument('--gc',nargs='+',choices=['full','generational'],default=['full','generational'])
    p.add_argument('--report-json',type=Path,required=True)
    p.add_argument('--allow-revision-ir-change', action='store_true', help='require deterministic IR within each revision; cross-revision IR may differ')
    a=p.parse_args()
    if a.trials<1: p.error('positive trial count required')
    compilers=[c.resolve(strict=True) for c in a.compilers]
    report_path=a.report_json.resolve();report_path.parent.mkdir(parents=True,exist_ok=True)
    logs=report_path.parent/(report_path.stem+'-logs');logs.mkdir(exist_ok=True)
    report={'schema':1,'platform':platform.platform(),'machine':platform.machine(),'trials':a.trials,'allow_revision_ir_change':a.allow_revision_ir_change,'compilers':[{'path':str(c),'sha256':sha(c)} for c in compilers],'rows':[],'pass':False}
    def save(): report_path.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-compiler-performance-') as td:
        ll=Path(td)/'program.ll'
        for gc in a.gc:
            env=dict(STRICT,TJ_COMPILER_PHASE_TRACE='1',TJ_COMPILER_WORKERS='1',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_PARALLEL_LOWER='0',TJ_COMPILER_FUSED_LOWER='0',TJ_COMPILER_NATIVE_COMPACT_TARGET='0',TJ_GC_MODE=gc,TJ_REQUIRE_GC='1',TJ_GC_NURSERY_BYTES='33554432',TJ_GC_WORKERS='1',TJ_COMPILER_MEMORY_BUDGET_MB='2048')
            for source in a.sources:
                source_path=Path(source).resolve(strict=True)
                row={'source':source,'source_sha256':sha(source_path),'gc':gc,'settings':{k:v for k,v in env.items() if k.startswith('TJ_')},'runs':[],'pass':False};report['rows'].append(row)
                for i in range(a.trials):
                    for rev in ((0,1) if i%2==0 else (1,0)):
                        ll.unlink(missing_ok=True)
                        cmd=['/usr/bin/time','-l' if platform.system()=='Darwin' else '-v',str(compilers[rev]),'emit-ir',str(source_path),'-O3','-o',str(ll)]
                        t=time.monotonic()
                        with subprocess.Popen(cmd,env=env,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True) as child:
                            try:
                                output,_=child.communicate(timeout=300);rc=child.returncode
                            except subprocess.TimeoutExpired:
                                os.killpg(child.pid,signal.SIGKILL)
                                output,_=child.communicate();rc=124
                        diagnostic=output.decode(errors='replace')
                        wall=time.monotonic()-t
                        darwin=platform.system()=='Darwin'
                        rss=re.search(r'(\d+)\s+maximum resident set size' if darwin else r'Maximum resident set size \(kbytes\):\s*(\d+)',diagnostic)
                        phases={name:int(ms) for name,ms in re.findall(r'^TJ compiler phase: (.*?) ms=(\d+)$',diagnostic,re.M)}
                        subphases={name:int(ms) for name,ms in re.findall(r'^TJ finalization (index|effects|indexed rendering) ms=(\d+)',diagnostic,re.M)}
                        good=rc==0 and ll.is_file() and rss is not None and 'text_imports=0 legacy_escape=0' in diagnostic and {'load/parse','check','IR instructions','IR finalization'}<=phases.keys()
                        record={'trial':i+1,'revision':rev,'exit':rc,'pass':good,'wall_seconds':wall,'peak_rss_bytes':int(rss.group(1))*(1 if darwin else 1024) if rss else None,'sha256':sha(ll) if good else None,'phases_ms':phases,'finalization_subphases_ms':subphases}
                        (logs/f'{len(report["rows"]):02d}-{i+1}-{rev}.log').write_text(diagnostic)
                        row['runs'].append(record);save()
                        print(source,gc,i+1,rev,'PASS' if good else 'FAIL',round(wall,3),flush=True)
                runs=row['runs'];row['cross_revision_ir_equal']=len({r['sha256'] for r in runs})==1
                deterministic=all(len({r['sha256'] for r in runs if r['revision']==rev})==1 for rev in (0,1))
                row['pass']=len(runs)==a.trials*2 and all(r['pass'] for r in runs) and deterministic and (a.allow_revision_ir_change or row['cross_revision_ir_equal'])
                if row['pass']:
                    row['median']={str(rev):{key:statistics.median(r[key] for r in runs if r['revision']==rev) for key in ('wall_seconds','peak_rss_bytes')} for rev in (0,1)}
                print(source,gc,'deterministic IR',row['pass'],'cross-revision equal',row['cross_revision_ir_equal'],row.get('median'),flush=True);save()
    report['pass']=bool(report['rows']) and all(r['pass'] for r in report['rows']);save()
    return 0 if report['pass'] else 1

if __name__=='__main__': raise SystemExit(main())
