#!/usr/bin/env python3
import os,pathlib,re,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parents[1]
compiler=str(pathlib.Path(sys.argv[1]).resolve());env=dict(os.environ,TJ_PATH=str(root),TJ_BUILD_SCRIPTS_ROOT=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_R24_ROOT_GRAPH='0',TJ_COMPILER_R25_GRAPH='0')
with tempfile.TemporaryDirectory() as td:
    p=pathlib.Path(td)/'model'
    subprocess.run([compiler,'build',str(root/'tests/structured_root_cfg_model_test.tj'),'-O0','-o',str(p)],env=env,check=True,timeout=180)
    for mode in ('0','1'):
        for gc in ('full','generational'):
            r=subprocess.run([str(p)],env=dict(env,TJ_COMPILER_R25_GRAPH=mode,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_RUNTIME_PROFILE='1'),check=True,timeout=90,capture_output=True,text=True)
            assert 'CFG root interference: PASS' in r.stdout,r.stdout
            for name in ('graph_scan','graph_roots'):
                m=re.search(r'TJ packed profile '+name+r' calls=(\d+)',r.stderr+r.stdout)
                assert bool(m and int(m[1]))==(mode=='1'),(mode,gc,name,r.stderr)
            print(f'R25 graph={mode} gc={gc}: PASS',flush=True)
