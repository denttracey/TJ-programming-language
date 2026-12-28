#!/usr/bin/env python3
"""Repeat the unmodified TJ blocking-I/O fixture in isolated directories.
No retries overwrite failed results; no tracked source files are modified.
"""
import argparse, json, os, pathlib, signal, subprocess, tempfile, time

P = argparse.ArgumentParser(description=__doc__)
P.add_argument('source_tree', type=pathlib.Path)
P.add_argument('stage0', type=pathlib.Path)
P.add_argument('stage2', type=pathlib.Path)
P.add_argument('--baseline', nargs=3, metavar=('TREE','STAGE0','STAGE2'))
P.add_argument('--trials', type=int, default=10)
P.add_argument('--revision', default='R3', help='Label of tested candidate revision')
P.add_argument('--report-json', type=pathlib.Path, required=True)
A = P.parse_args()
if A.trials < 1: P.error('--trials must be positive')
base_env = {k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
configs = {
    'default': {},
    'fiber1': {'TJ_ENABLE_FIBERS':'1','TJ_POOL_INITIAL_WORKERS':'1','TJ_BLOCKING_WORKERS':'2'},
    'fiber4': {'TJ_ENABLE_FIBERS':'1','TJ_POOL_INITIAL_WORKERS':'4','TJ_BLOCKING_WORKERS':'2'},
    'pthread': {'TJ_ENABLE_FIBERS':'0','TJ_POOL_INITIAL_WORKERS':'4','TJ_BLOCKING_WORKERS':'2'},
    'fiber4-stress': {'TJ_ENABLE_FIBERS':'1','TJ_POOL_INITIAL_WORKERS':'4','TJ_BLOCKING_WORKERS':'2','TJ_GC_STRESS_EVERY':'100','TJ_REQUIRE_GC':'1'},
}
rows=[]; builds=[]
report=A.report_json.resolve(); report.parent.mkdir(parents=True,exist_ok=True)
def save():
    report.write_text(json.dumps({'trials_per_configuration':A.trials,'configurations':configs,'builds':builds,'runs':rows,'pass':bool(rows) and all(x['exit']==0 for x in builds) and all(x['pass'] for x in rows)},indent=2)+'\n')
def run(args, cwd, env, timeout):
    start=time.monotonic()
    try:
        with subprocess.Popen([str(x) for x in args],cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True) as p:
            try: out,err=p.communicate(timeout=timeout); rc=p.returncode
            except subprocess.TimeoutExpired:
                os.killpg(p.pid,signal.SIGKILL); out,err=p.communicate(); rc=124
        return {'exit':rc,'seconds':round(time.monotonic()-start,4),'stdout':out.decode(errors='replace'),'stderr':err.decode(errors='replace')}
    except OSError as e: return {'exit':125,'seconds':round(time.monotonic()-start,4),'stdout':'','stderr':str(e)}
revisions=[(A.revision,A.source_tree,A.stage0,A.stage2)]
if A.baseline: revisions.insert(0,('R2',*map(pathlib.Path,A.baseline)))
with tempfile.TemporaryDirectory(prefix='tj-blocking-diagnostic-') as tmp:
    root=pathlib.Path(tmp)
    for rev,tree,*cs in revisions:
        tree=tree.resolve(strict=True); env=dict(base_env,TJ_PATH=str(tree),TJ_COMPILER_WORKERS='1',TJ_GC_MODE='generational')
        for i,c in enumerate(cs):
            c=c.resolve(strict=True); compiler='stage0' if i==0 else 'stage2'
            out=root/(rev+'-'+compiler)
            b=run([c,'build',tree/'examples/native_blocking_io_test.tj','-O0','-o',out],tree,env,120)
            builds.append(dict(b,revision=rev,compiler=compiler,path=str(c))); save()
            print(rev,compiler,'build',b['exit'],flush=True)
            if b['exit']: continue
            for name,settings in configs.items():
                for trial in range(1,A.trials+1):
                    with tempfile.TemporaryDirectory(dir=root) as td:
                        d=pathlib.Path(td); fixture=d/'fixture'
                        result=run([out,fixture],d,dict(env,**settings),20)
                        markers={suffix:(d/('fixture'+suffix)).exists() for suffix in ('','.started','.release')}
                        ok=result['exit']==0 and 'Offloaded process wait and file operations: PASS' in result['stdout'] and all(markers.values())
                        rows.append(dict(result,revision=rev,compiler=compiler,configuration=name,trial=trial,markers=markers,**{'pass':ok}));save()
                        print(rev,compiler,name,trial,'PASS' if ok else 'FAIL',result['seconds'],flush=True)
                        if not ok: print(result['stderr'],markers,flush=True)
print('SUMMARY',sum(x['pass'] for x in rows),'/',len(rows),'executions passed',flush=True)
raise SystemExit(0 if rows and all(x['exit']==0 for x in builds) and all(x['pass'] for x in rows) else 1)
