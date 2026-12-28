#!/usr/bin/env python3
"""Measure equal input across Stage 0, native defaults and opt-in modes.

Correctness gates: strict retained emission, identical per-mode IR across
trials, renderer equivalence and serial/parallel IR equality with identical
optimization policy. Cross-backend and root-elision IR may differ.
"""
import argparse, hashlib, json, os, platform, re, signal, statistics, subprocess, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage0', type=Path)
    p.add_argument('native', type=Path)
    p.add_argument('--source', type=Path, default=ROOT/'selfhost/compiler_driver.tj')
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--gc', nargs='+', choices=['full','generational'], default=['full','generational'])
    p.add_argument('--report-json', type=Path, required=True)
    p.add_argument('--modes', nargs='+', choices=['stage0','native-default','native-boxed','native-reference-render','native-all-serial','native-all-parallel'])
    a = p.parse_args()
    if a.trials < 1: p.error('positive trial count required')
    c0,c2 = a.stage0.resolve(strict=True), a.native.resolve(strict=True)
    source = a.source.resolve(strict=True)
    report_path = a.report_json.resolve(); report_path.parent.mkdir(parents=True,exist_ok=True)
    logs=report_path.parent/(report_path.stem+'-logs'); logs.mkdir(exist_ok=True)
    base = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
    base.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_PARALLEL_LOWER='0',TJ_COMPILER_FUSED_LOWER='0',TJ_COMPILER_UNBOXED_ARRAYS='1',TJ_UNBOXED_ARRAYS='0',TJ_COMPILER_PERSISTENT_ARENAS='0',TJ_COMPILER_STACK_ROOT_ELISION='0',TJ_COMPILER_NATIVE_COMPACT_TARGET='0',TJ_COMPILER_TARGET_FAST_RENDER='2',TJ_COMPILER_PHASE_TRACE='1',TJ_COMPILER_FINAL_TRACE='1',TJ_GC_WORKERS='1',TJ_GC_NURSERY_BYTES='33554432',TJ_REQUIRE_GC='1',TJ_COMPILER_MEMORY_BUDGET_MB='2048')
    all_opts = dict(TJ_UNBOXED_ARRAYS='1',TJ_COMPILER_PERSISTENT_ARENAS='1',TJ_COMPILER_STACK_ROOT_ELISION='1')
    specs = {
        'stage0': (c0, {}), 'native-default': (c2, {}),
        'native-boxed': (c2, {'TJ_COMPILER_UNBOXED_ARRAYS':'0'}),
        'native-reference-render': (c2, {'TJ_COMPILER_TARGET_FAST_RENDER':'0'}),
        'native-all-serial': (c2, all_opts),
        'native-all-parallel': (c2, dict(all_opts,TJ_COMPILER_WORKERS='4',TJ_COMPILER_PARALLEL_LOWER='1',TJ_COMPILER_FUSED_LOWER='1',TJ_COMPILER_WORKER_TRACE='1')),
    }
    modes = a.modes or list(specs)
    if len(set(modes)) != len(modes): p.error('duplicate mode')
    report = {'schema':1,'platform':platform.platform(),'source':str(source),'source_sha256':sha(source),'compilers':{str(c):sha(c) for c in (c0,c2)},'trials':a.trials,'rows':[],'comparisons':[],'pass':False}
    def save(): report_path.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-mode-bench-') as td:
        ll=Path(td)/'module.ll'
        for gc in a.gc:
            rows={}
            for mode in modes:
                compiler, flags=specs[mode]; env=dict(base,TJ_GC_MODE=gc,**flags)
                row={'gc':gc,'mode':mode,'compiler':str(compiler),'settings':{k:v for k,v in env.items() if k.startswith('TJ_')},'runs':[],'pass':False}
                rows[mode]=row; report['rows'].append(row)
            for trial in range(a.trials):
                for mode in (modes if trial%2==0 else modes[::-1]):
                    row=rows[mode]; compiler,flags=specs[mode]; env=dict(base,TJ_GC_MODE=gc,**flags)
                    ll.unlink(missing_ok=True); start=time.monotonic()
                    cmd=['/usr/bin/time','-l' if platform.system()=='Darwin' else '-v',str(compiler),'emit-ir',str(source),'-O3','-o',str(ll)]
                    with subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True) as child:
                        try: output,_=child.communicate(timeout=300); rc=child.returncode
                        except subprocess.TimeoutExpired: os.killpg(child.pid,signal.SIGKILL);output,_=child.communicate();rc=124
                    elapsed=time.monotonic()-start; diagnostic=output.decode(errors='replace')
                    rss=re.search(r'(\d+)\s+maximum resident set size' if platform.system()=='Darwin' else r'Maximum resident set size \(kbytes\):\s*(\d+)',diagnostic)
                    ok=rc==0 and ll.is_file() and ll.stat().st_size>0 and rss is not None and 'text_imports=0 legacy_escape=0' in diagnostic
                    row['runs'].append({'trial':trial+1,'exit':rc,'seconds':elapsed,'rss_bytes':int(rss[1])*(1 if platform.system()=='Darwin' else 1024) if rss else None,'sha256':sha(ll) if ok else None,'pass':ok,'phases_ms':dict((n,int(v)) for n,v in re.findall(r'TJ compiler phase: (.*?) ms=(\d+)',diagnostic)),'finalization_ms':dict((n,int(v)) for n,v in re.findall(r'TJ finalization (index|effects|indexed rendering) ms=(\d+)',diagnostic))})
                    (logs/f'{gc}-{mode}-{trial+1}.log').write_text(diagnostic);save()
                    print(gc,mode,trial+1,'PASS' if ok else 'FAIL',round(elapsed,3),flush=True)
            for row in rows.values():
                runs=row['runs']; row['pass']=len(runs)==a.trials and all(r['pass'] for r in runs) and len({r['sha256'] for r in runs})==1
                if row['pass']:
                    row['median_seconds']=statistics.median(r['seconds'] for r in runs)
                    row['median_rss_bytes']=statistics.median(r['rss_bytes'] for r in runs)
            for lhs,rhs in [('native-default','native-reference-render'),('native-all-serial','native-all-parallel')]:
                if lhs in rows and rhs in rows:
                    ok=rows[lhs]['pass'] and rows[rhs]['pass'] and rows[lhs]['runs'][0]['sha256']==rows[rhs]['runs'][0]['sha256']
                    report['comparisons'].append({'gc':gc,'left':lhs,'right':rhs,'ir_equal':ok});print(gc,lhs,rhs,'IR parity',ok,flush=True)
            save()
    report['pass']=all(r['pass'] for r in report['rows']) and all(c['ir_equal'] for c in report['comparisons']);save()
    return 0 if report['pass'] else 1

if __name__=='__main__': raise SystemExit(main())
